
import os
import logging
import requests

from itertools import cycle
from threading import RLock
from urllib.parse import quote
from flask import Flask, jsonify, request


app = Flask(__name__)
app.logger.setLevel(logging.INFO)


# ==========================================
# Lab 2 - Backend Configuration
# ==========================================

CATALOG_URLS = [
    url.strip().rstrip("/")
    for url in os.getenv(
        "CATALOG_URLS",
        os.getenv(
            "CATALOG_URL",
            "http://127.0.0.1:5001"
        )
    ).split(",")
    if url.strip()
]

ORDER_URLS = [
    url.strip().rstrip("/")
    for url in os.getenv(
        "ORDER_URLS",
        os.getenv(
            "ORDER_URL",
            "http://127.0.0.1:5002"
        )
    ).split(",")
    if url.strip()
]

CACHE_ENABLED = os.getenv(
    "CACHE_ENABLED", "true"
).lower() == "true"


# ==========================================
# Round Robin Load Balancing
# ==========================================

catalog_cycle = cycle(CATALOG_URLS)
order_cycle = cycle(ORDER_URLS)

balancer_lock = RLock()

routing_stats = {
    "catalog": {},
    "order": {}
}


def select_backend(service):

    with balancer_lock:

        if service == "catalog":

            backend = next(catalog_cycle)

        elif service == "order":

            backend = next(order_cycle)

        else:

            raise ValueError("Unknown backend service")

        routing_stats[service][backend] = (
            routing_stats[service].get(backend, 0) + 1
        )

        return backend


# ==========================================
# In-Memory Cache
# ==========================================

book_cache = {}

# Generation counters prevent old responses
# from being cached after invalidation.
cache_generations = {}

# Books currently undergoing database updates.
pending_updates = {}

cache_lock = RLock()

cache_stats = {
    "hits": 0,
    "misses": 0,
    "bypasses": 0,
    "invalidations": 0,
    "evictions": 0,
    "stores": 0,
    "completions": 0
}


# ==========================================
# Backend Communication
# ==========================================

def backend_request(
    service,
    endpoint,
    method="GET",
    payload=None
):

    backend = select_backend(service)

    timeout = 120 if service == "order" else 60

    try:

        response = requests.request(
            method,
            f"{backend}/{endpoint}",
            json=payload,
            timeout=timeout
        )

        data = response.json()

        app.logger.info(
            "%s /%s -> %s -> HTTP %s",
            method,
            endpoint,
            backend,
            response.status_code
        )

        return data, response.status_code, backend

    except requests.exceptions.RequestException:

        app.logger.exception(
            "Backend service unavailable: %s",
            backend
        )

        return {
            "error": "Backend service unavailable",
            "outcome_uncertain": method != "GET"
        }, 502, backend

    except ValueError:

        app.logger.error(
            "Invalid JSON from backend: %s",
            backend
        )

        return {
            "error": "Invalid backend response",
            "outcome_uncertain": method != "GET"
        }, 502, backend


def make_response(
    data,
    status,
    backend=None,
    cache_status=None
):

    response = jsonify(data)

    response.status_code = status

    if backend is not None:

        response.headers["X-Backend"] = backend

    if cache_status is not None:

        response.headers["X-Cache"] = cache_status

    return response


# ==========================================
# GET /info/<book_id>
# ==========================================

@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):

    # ======================================
    # Check cache before contacting Catalog
    # ======================================

    with cache_lock:

        generation = cache_generations.get(
            book_id, 0
        )

        updating = book_id in pending_updates

        if not CACHE_ENABLED:

            cache_stats["bypasses"] += 1

            cache_status = "DISABLED"

        elif updating:

            cache_stats["bypasses"] += 1

            cache_status = "BYPASS"

        elif book_id in book_cache:

            cache_stats["hits"] += 1

            app.logger.info(
                "CACHE HIT: book %s",
                book_id
            )

            return make_response(
                dict(book_cache[book_id]),
                200,
                cache_status="HIT"
            )

        else:

            cache_stats["misses"] += 1

            cache_status = "MISS"

            app.logger.info(
                "CACHE MISS: book %s",
                book_id
            )

    # Never hold cache_lock during a network request.
    data, status, backend = backend_request(
        "catalog",
        f"info/{book_id}"
    )

    # ======================================
    # Store successful lookup responses
    # ======================================

    if status == 200 and isinstance(data, dict):

        with cache_lock:

            current_generation = cache_generations.get(
                book_id, 0
            )

            if (
                CACHE_ENABLED
                and cache_status == "MISS"
                and book_id not in pending_updates
                and generation == current_generation
            ):

                book_cache[book_id] = dict(data)

                cache_stats["stores"] += 1

                app.logger.info(
                    "CACHE STORE: book %s",
                    book_id
                )

    return make_response(
        data,
        status,
        backend,
        cache_status
    )


# ==========================================
# GET /search/<topic>
# ==========================================

@app.route("/search/<path:topic>", methods=["GET"])
def search_books(topic):

    encoded_topic = quote(topic, safe="")

    data, status, backend = backend_request(
        "catalog",
        f"search/{encoded_topic}"
    )

    return make_response(
        data,
        status,
        backend,
        cache_status="BYPASS"
    )


# ==========================================
# POST /purchase/<book_id>
# ==========================================

@app.route(
    "/purchase/<int:book_id>",
    methods=["POST"]
)
def purchase_book(book_id):

    # Purchases always go to Order Server.
    # Catalog handles stock invalidation.

    data, status, backend = backend_request(
        "order",
        f"purchase/{book_id}",
        method="POST"
    )

    return make_response(
        data,
        status,
        backend,
        cache_status="BYPASS"
    )


# ==========================================
# PATCH /update/<book_id>
# ==========================================

@app.route(
    "/update/<int:book_id>",
    methods=["PATCH"]
)
def update_book(book_id):

    payload = request.get_json(silent=True)

    if not isinstance(payload, dict) or not payload:

        return jsonify({
            "error": "Invalid JSON"
        }), 400

    # Updates always go to Catalog Server.

    data, status, backend = backend_request(
        "catalog",
        f"update/{book_id}",
        method="PATCH",
        payload=payload
    )

    return make_response(
        data,
        status,
        backend,
        cache_status="BYPASS"
    )


# ==========================================
# Server-Push Cache Invalidation
# ==========================================

@app.route(
    "/internal/cache/invalidate/<int:book_id>",
    methods=["POST"]
)
def invalidate_cache(book_id):

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid invalidation request"
        }), 400

    operation_id = data.get("operation_id")
    replica = data.get("replica", "unknown")

    if not isinstance(operation_id, str) or not operation_id:

        return jsonify({
            "error": "Invalid operation ID"
        }), 400

    with cache_lock:

        cache_stats["invalidations"] += 1

        # Track active operations for each book.
        operations = pending_updates.setdefault(
            book_id, set()
        )

        if operation_id not in operations:

            operations.add(operation_id)

            cache_generations[book_id] = (
                cache_generations.get(book_id, 0) + 1
            )

        existed = book_id in book_cache

        book_cache.pop(book_id, None)

        if existed:

            cache_stats["evictions"] += 1

        app.logger.info(
            "CACHE INVALIDATE: book %s | replica %s | "
            "operation %s | removed %s",
            book_id,
            replica,
            operation_id,
            existed
        )

        return jsonify({
            "message": "Cache invalidated",
            "book_id": book_id,
            "operation_id": operation_id,
            "removed": existed
        }), 200


# ==========================================
# Complete Database Update
# ==========================================

@app.route(
    "/internal/cache/complete/<int:book_id>",
    methods=["POST"]
)
def complete_cache_update(book_id):

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid completion request"
        }), 400

    operation_id = data.get("operation_id")

    if not isinstance(operation_id, str) or not operation_id:

        return jsonify({
            "error": "Invalid operation ID"
        }), 400

    with cache_lock:

        operations = pending_updates.get(book_id)

        if operations and operation_id in operations:

            operations.discard(operation_id)

            cache_generations[book_id] = (
                cache_generations.get(book_id, 0) + 1
            )

            cache_stats["completions"] += 1

            if not operations:

                pending_updates.pop(book_id, None)

        app.logger.info(
            "CACHE UPDATE COMPLETE: book %s | operation %s",
            book_id,
            operation_id
        )

        return jsonify({
            "message": "Cache update completed",
            "book_id": book_id,
            "pending": book_id in pending_updates
        }), 200


# ==========================================
# Cache Statistics
# ==========================================

@app.route("/cache/stats", methods=["GET"])
def get_cache_stats():

    with cache_lock:

        total = (
            cache_stats["hits"]
            + cache_stats["misses"]
        )

        hit_rate = (
            cache_stats["hits"] / total * 100
            if total > 0
            else 0
        )

        return jsonify({
            "enabled": CACHE_ENABLED,
            "size": len(book_cache),
            "cached_books": sorted(book_cache.keys()),
            "pending_books": sorted(pending_updates.keys()),
            "hit_rate_percent": round(hit_rate, 2),
            **cache_stats
        }), 200


# ==========================================
# Enable / Disable Cache
# Used for performance experiments.
# ==========================================

@app.route("/cache/config", methods=["POST"])
def configure_cache():

    global CACHE_ENABLED

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid configuration"
        }), 400

    enabled = data.get("enabled")

    if type(enabled) is not bool:

        return jsonify({
            "error": "enabled must be true or false"
        }), 400

    with cache_lock:

        CACHE_ENABLED = enabled

        book_cache.clear()

        # Prevent in-flight requests from restoring
        # data cached before the configuration change.
        for book_id in list(cache_generations):

            cache_generations[book_id] += 1

        return jsonify({
            "message": "Cache configuration updated",
            "enabled": CACHE_ENABLED
        }), 200


# ==========================================
# Clear Cache and Reset Statistics
# ==========================================

@app.route("/cache/clear", methods=["POST"])
def clear_cache():

    with cache_lock:

        book_cache.clear()

        for book_id in list(cache_generations):

            cache_generations[book_id] += 1

        for key in cache_stats:

            cache_stats[key] = 0

        # Do not remove pending updates.
        # They may still be modifying databases.

        return jsonify({
            "message": "Cache cleared",
            "enabled": CACHE_ENABLED,
            "pending_books": sorted(
                pending_updates.keys()
            )
        }), 200


# ==========================================
# Load Balancing Statistics
# ==========================================

@app.route("/stats/load-balancing", methods=["GET"])
def get_load_balancing_stats():

    with balancer_lock:

        return jsonify({
            "algorithm": "round-robin",
            "catalog": dict(routing_stats["catalog"]),
            "order": dict(routing_stats["order"])
        }), 200


# ==========================================
# Service Health
# ==========================================

@app.route("/health", methods=["GET"])
def health():

    return jsonify({
        "service": "frontend",
        "status": "running",
        "cache_enabled": CACHE_ENABLED,
        "catalog_replicas": CATALOG_URLS,
        "order_replicas": ORDER_URLS
    }), 200


# ==========================================
# Service Startup
# ==========================================

if __name__ == "__main__":

    app.logger.info(
        "Starting Frontend | Cache enabled: %s",
        CACHE_ENABLED
    )

    app.logger.info(
        "Catalog replicas: %s",
        CATALOG_URLS
    )

    app.logger.info(
        "Order replicas: %s",
        ORDER_URLS
    )

    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=5000,
        debug=False,
        threaded=True
    )
