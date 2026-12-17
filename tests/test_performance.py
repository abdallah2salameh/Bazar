
import csv
import json
import math
import statistics
import time
from pathlib import Path

import requests


BASE_URL = "http://127.0.0.1:5000"

QUERY_COUNT = 100
PURCHASE_COUNT = 30
CONSISTENCY_COUNT = 30

DOCS = Path(__file__).resolve().parent.parent / "docs"

session = requests.Session()

results = []
samples = []


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def api(method, path, payload=None):
    start = time.perf_counter()

    response = session.request(
        method,
        BASE_URL + path,
        json=payload,
        timeout=150
    )

    elapsed = (time.perf_counter() - start) * 1000

    if response.status_code != 200:
        raise RuntimeError(
            f"{method} {path}: HTTP "
            f"{response.status_code} {response.text}"
        )

    return response.json(), elapsed, response.headers


def info(book_id):
    return api("GET", f"/info/{book_id}")


def update(book_id, **values):
    return api("PATCH", f"/update/{book_id}", values)


def purchase(book_id):
    return api("POST", f"/purchase/{book_id}")


def stats():
    return api("GET", "/cache/stats")[0]


# Set absolute inventory using the supported delta API.
def set_book(book_id, quantity, price=None):
    require(book_id in (5, 6, 7), "Protected Lab 1 book")

    current = info(book_id)[0]

    payload = {
        "quantity_delta": quantity - current["quantity"]
    }

    if price is not None:
        payload["price"] = price

    data, _, _ = update(book_id, **payload)

    require(
        data["book"]["quantity"] == quantity,
        "Stock update failed"
    )

    if price is not None:
        require(
            data["book"]["price"] == price,
            "Price update failed"
        )


def configure_cache(enabled):
    api("POST", "/cache/config", {"enabled": enabled})
    api("POST", "/cache/clear")

    require(
        stats()["enabled"] == enabled,
        "Cache configuration failed"
    )


def check_cache(headers, expected):
    actual = headers.get("X-Cache")

    require(
        actual == expected,
        f"Expected cache {expected}, got {actual}"
    )


def record(name, times):
    ordered = sorted(times)

    row = {
        "experiment": name,
        "requests": len(times),
        "average_ms": round(statistics.mean(times), 4),
        "median_ms": round(statistics.median(times), 4),
        "min_ms": round(min(times), 4),
        "max_ms": round(max(times), 4),
        "p95_ms": round(
            ordered[math.ceil(0.95 * len(ordered)) - 1],
            4
        )
    }

    results.append(row)

    for index, value in enumerate(times, 1):
        samples.append({
            "experiment": name,
            "request": index,
            "latency_ms": round(value, 4)
        })

    print(
        f"{name}: {row['average_ms']:.3f} ms average "
        f"({len(times)} requests)",
        flush=True
    )

    return statistics.mean(times)


# ==========================================
# Query Performance
# ==========================================

def query_test(enabled):
    configure_cache(enabled)

    expected = "HIT" if enabled else "DISABLED"

    # Warm up the three Lab 2 books.
    for book_id in (5, 6, 7):
        info(book_id)

    times = []

    for i in range(QUERY_COUNT):
        book_id = 5 + i % 3

        _, elapsed, headers = info(book_id)

        check_cache(headers, expected)

        times.append(elapsed)

    return record(
        "Query with cache" if enabled
        else "Query without cache",
        times
    )


# ==========================================
# Purchase Performance
# ==========================================

def purchase_test(enabled):
    configure_cache(enabled)

    book_id = 6
    starting_stock = PURCHASE_COUNT + 10

    set_book(book_id, starting_stock)

    times = []

    for i in range(PURCHASE_COUNT):
        info(book_id)

        data, elapsed, _ = purchase(book_id)

        expected_stock = starting_stock - i - 1

        require(
            data["remaining_stock"] == expected_stock,
            "Incorrect purchase stock"
        )

        times.append(elapsed)

    require(
        not stats()["pending_books"],
        "Unfinished cache operations"
    )

    return record(
        "Purchase with cache" if enabled
        else "Purchase without cache",
        times
    )


# ==========================================
# Cache Consistency Tests
# ==========================================

def consistency_test(use_purchase):
    configure_cache(True)

    book_id = 7

    set_book(
        book_id,
        CONSISTENCY_COUNT + 10
    )

    write_times = []
    miss_times = []
    hit_times = []

    for i in range(CONSISTENCY_COUNT):

        before, _, _ = info(book_id)
        _, _, headers = info(book_id)

        check_cache(headers, "HIT")

        old_stats = stats()

        if use_purchase:
            data, write_ms, _ = purchase(book_id)

            expected_quantity = before["quantity"] - 1
            expected_price = before["price"]

            require(
                data["remaining_stock"] == expected_quantity,
                "Incorrect purchase stock"
            )

            expected_invalidations = 4
            expected_completions = 2

        else:
            expected_quantity = before["quantity"]

            # Ensure every update actually changes the price.
            expected_price = (
                46.0 if before["price"] == 45.0
                else 45.0
            )

            _, write_ms, _ = update(
                book_id,
                price=expected_price
            )

            expected_invalidations = 2
            expected_completions = 1

        new_stats = stats()

        require(
            new_stats["invalidations"]
            - old_stats["invalidations"]
            == expected_invalidations,
            "Incorrect invalidation count"
        )

        require(
            new_stats["completions"]
            - old_stats["completions"]
            == expected_completions,
            "Incorrect completion count"
        )

        require(
            book_id not in new_stats["cached_books"],
            "Stale cache entry was not removed"
        )

        require(
            not new_stats["pending_books"],
            "Pending cache operation detected"
        )

        # First request after invalidation.
        fresh, miss_ms, headers = info(book_id)

        check_cache(headers, "MISS")

        require(
            fresh["quantity"] == expected_quantity,
            "Stale stock returned"
        )

        require(
            fresh["price"] == expected_price,
            "Stale price returned"
        )

        # Second request must hit the refreshed cache.
        cached, hit_ms, headers = info(book_id)

        check_cache(headers, "HIT")

        require(
            cached == fresh,
            "Cached data differs from fresh data"
        )

        write_times.append(write_ms)
        miss_times.append(miss_ms)
        hit_times.append(hit_ms)

    name = "Purchase" if use_purchase else "Update"

    record(f"{name} consistency write", write_times)
    record(f"Cache miss after {name.lower()}", miss_times)
    record(f"Cache hit after {name.lower()}", hit_times)

    print(
        f"{name} consistency: "
        f"{CONSISTENCY_COUNT}/{CONSISTENCY_COUNT} PASS",
        flush=True
    )


# ==========================================
# Save Experimental Results
# ==========================================

def save_results(summary):
    DOCS.mkdir(parents=True, exist_ok=True)

    for filename, rows in (
        ("performance-results.csv", results),
        ("performance-raw.csv", samples)
    ):
        with (DOCS / filename).open(
            "w",
            newline="",
            encoding="utf-8"
        ) as file:

            writer = csv.DictWriter(
                file,
                fieldnames=list(rows[0].keys())
            )

            writer.writeheader()
            writer.writerows(rows)

    with (DOCS / "performance-summary.json").open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            {
                "summary": summary,
                "results": results
            },
            file,
            indent=4
        )


# ==========================================
# Main Experiment
# ==========================================

def main():
    print("=== BAZAR LAB 2 PERFORMANCE TEST ===")

    api("GET", "/health")

    require(
        not stats()["pending_books"],
        "Resolve pending cache operations first"
    )

    original_books = {}

    configure_cache(False)

    for book_id in (5, 6, 7):
        original_books[book_id] = info(book_id)[0]

    print("\nOriginal book data:")

    for book in original_books.values():
        print(book)

    DOCS.mkdir(parents=True, exist_ok=True)

    # Preserve initial inventory for manual recovery.
    with (DOCS / "performance-original-state.json").open(
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(original_books, file, indent=4)

    success = False

    try:
        print("\n=== QUERY PERFORMANCE ===")

        query_without = query_test(False)
        query_with = query_test(True)

        print("\n=== PURCHASE PERFORMANCE ===")

        buy_without = purchase_test(False)
        buy_with = purchase_test(True)

        print("\n=== UPDATE CONSISTENCY ===")

        consistency_test(False)

        print("\n=== PURCHASE CONSISTENCY ===")

        consistency_test(True)

        summary = {
            "query_improvement_percent": round(
                (query_without - query_with)
                / query_without * 100,
                4
            ),
            "query_speedup": round(
                query_without / query_with,
                4
            ),
            "purchase_improvement_percent": round(
                (buy_without - buy_with)
                / buy_without * 100,
                4
            ),
            "update_consistency_passed": CONSISTENCY_COUNT,
            "purchase_consistency_passed": CONSISTENCY_COUNT,
            "test_orders_created": (
                PURCHASE_COUNT * 2 + CONSISTENCY_COUNT
            ),
            "measurement_note": (
                "Client-observed end-to-end latency. "
                "Cache-disabled mode retains invalidation "
                "protocol. Consistency write latency includes "
                "database writes and replication."
            )
        }

        print("\n=== RESTORING ORIGINAL DATA ===")

        require(
            not stats()["pending_books"],
            "Cannot restore while operations are pending"
        )

        configure_cache(False)

        for book_id, book in original_books.items():
            set_book(
                book_id,
                quantity=book["quantity"],
                price=book["price"]
            )

        # Verify restored values directly through backend.
        for book_id, original in original_books.items():
            restored, _, _ = info(book_id)

            require(
                restored == original,
                f"Book {book_id} restoration failed"
            )

            print(f"Book {book_id}: restored")

        # Return the application to normal cached operation.
        configure_cache(True)

        require(
            not stats()["pending_books"],
            "Unfinished operations after restoration"
        )

        save_results(summary)

        print("\n=== SUMMARY ===")
        print(json.dumps(summary, indent=4))

        success = True

        print("\nALL PERFORMANCE TESTS PASSED")

    finally:
        if not success:
            print("\n=== TEST INTERRUPTED ===")

            print(
                "Automatic recovery skipped to avoid "
                "writing over uncertain state."
            )

            print(
                "Inspect services and "
                "docs/performance-original-state.json "
                "before attempting recovery."
            )


if __name__ == "__main__":
    main()
