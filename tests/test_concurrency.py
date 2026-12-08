
import requests
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

BASE_URL = "http://127.0.0.1:5000"
BOOK_ID = 4

# Make both clients send requests simultaneously
barrier = Barrier(2)


def purchase_book(client_id):
    barrier.wait(timeout=10)

    response = requests.post(
        f"{BASE_URL}/purchase/{BOOK_ID}",
        timeout=15
    )

    return {
        "client": client_id,
        "status": response.status_code,
        "result": response.json()
    }


def main():
    print("Starting concurrent purchase test...")
    print("Two clients attempting to buy the last copy.\n")

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            purchase_book, [1, 2]
        ))

    for result in results:
        print(f"Client {result['client']}:")
        print(f"HTTP Status: {result['status']}")
        print(f"Response: {result['result']}\n")

    response = requests.get(
        f"{BASE_URL}/info/{BOOK_ID}",
        timeout=10
    )
    response.raise_for_status()

    final_stock = response.json()["quantity"]
    statuses = sorted(r["status"] for r in results)

    print("Final stock:", final_stock)

    if statuses == [200, 409] and final_stock == 0:
        print("\nTEST PASSED: No overselling!")
    else:
        raise SystemExit(
            "\nTEST FAILED: Unexpected purchase results."
        )


if __name__ == "__main__":
    main()

