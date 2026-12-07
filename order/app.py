
from flask import Flask, jsonify
import requests
import sqlite3
import os
from pathlib import Path

app = Flask(__name__)

CATALOG_URL = os.getenv(
    "CATALOG_URL", "http://127.0.0.1:5001"
)

DB_PATH = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "orders.db")
    )
)

# Initialize the order database
def init_db():
    conn = sqlite3.connect(DB_PATH)

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                price REAL NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
    finally:
        conn.close()


# Save a successful order
def save_order(book_id, title, price):
    conn = sqlite3.connect(DB_PATH)

    try:
        cursor = conn.execute("""
            INSERT INTO orders (book_id, title, price)
            VALUES (?, ?, ?)
        """, (book_id, title, price))

        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


# POST /purchase/2
@app.route("/purchase/<int:book_id>", methods=["POST"])
def purchase_book(book_id):

    # Step 1: Query catalog for book information
    try:
        response = requests.get(
            f"{CATALOG_URL}/info/{book_id}",
            timeout=5
        )

        if response.status_code == 404:
            return jsonify({"error": "Book not found"}), 404

        if response.status_code != 200:
            return jsonify({"error": "Catalog query failed"}), 502

        book = response.json()

        # Step 2: Check stock
        if book["quantity"] <= 0:
            return jsonify({"error": "Out of stock"}), 409

        # Step 3: Decrease stock by one
        update_response = requests.patch(
            f"{CATALOG_URL}/update/{book_id}",
            json={"quantity_delta": -1},
            timeout=5
        )

        if update_response.status_code == 409:
            return jsonify({"error": "Out of stock"}), 409

        if update_response.status_code == 404:
            return jsonify({"error": "Book not found"}), 404

        if update_response.status_code != 200:
            return jsonify({"error": "Stock update failed"}), 502

        updated_book = update_response.json()["book"]

    except requests.exceptions.RequestException:
        return jsonify({"error": "Catalog unavailable"}), 502

    # Step 4: Save successful order
    try:
        order_id = save_order(
            book_id,
            book["title"],
            book["price"]
        )
    except sqlite3.Error:
        app.logger.exception("Failed to save order")
        return jsonify({"error": "Order storage failed"}), 500

    app.logger.info(
        "Bought book %s (order %s)",
        book["title"],
        order_id
    )

    # Step 5: Return purchase result
    return jsonify({
        "message": f"bought book {book['title']}",
        "order_id": order_id,
        "book_id": book_id,
        "remaining_stock": updated_book["quantity"]
    }), 200


if __name__ == "__main__":
    init_db()
    app.run(
        host="0.0.0.0",
        port=5002,
        debug=False
    )