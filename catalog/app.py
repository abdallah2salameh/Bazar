import os
from flask import Flask, jsonify, request
import sqlite3
import math
from pathlib import Path

app = Flask(__name__)

# Database file location
DB_PATH = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "catalog.db")
    )
)

# Open a connection to SQLite
def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


# Create database and insert the initial books
def init_db():
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity >= 0),
                price REAL NOT NULL CHECK(price >= 0)
            )
        """)

        initial_books = [
           (1, "How to get a good grade in DOS in 40 minutes a day",
             "distributed systems", 10, 40),

            (2, "RPCs for Noobs",
             "distributed systems", 5, 50),

            (3, "Xen and the Art of Surviving Undergraduate School",
             "undergraduate school", 8, 35),

            (4, "Cooking for the Impatient Undergrad",
             "undergraduate school", 6, 25),

            # Lab 2 new books
            (5, "How to finish Project 3 on time",
             "programming", 10, 35),

            (6, "Why theory classes are so hard.",
             "education", 10, 30),

            (7, "Spring in the Pioneer Valley",
             "general", 10, 45)
        ]

        # Existing records will not be reset
        conn.executemany("""
            INSERT OR IGNORE INTO books
            (id, title, topic, quantity, price)
            VALUES (?, ?, ?, ?, ?)
        """, initial_books)

        conn.commit()

    finally:
        conn.close()


# GET /info/2
@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):
    conn = get_db_connection()

    try:
        book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()
    finally:
        conn.close()

    if book is None:
        return jsonify({"error": "Book not found"}), 404

    return jsonify(dict(book)), 200


# GET /search/distributed systems
@app.route("/search/<string:topic>", methods=["GET"])
def search_books(topic):
    conn = get_db_connection()

    try:
        books = conn.execute("""
            SELECT id, title FROM books
            WHERE LOWER(topic) = LOWER(?)
            ORDER BY id
        """, (topic,)).fetchall()
    finally:
        conn.close()

    return jsonify([dict(book) for book in books]), 200


# PATCH /update/2
@app.route("/update/<int:book_id>", methods=["PATCH"])
def update_book(book_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return jsonify({"error": "Invalid JSON"}), 400

    if any(key not in ("price", "quantity_delta") for key in data):
        return jsonify({"error": "Invalid update fields"}), 400

    updates = []
    params = []

    if "price" in data:
        price = data["price"]

        if (isinstance(price, bool)
                or not isinstance(price, (int, float))
                or not math.isfinite(price)
                or price < 0):
            return jsonify({"error": "Invalid price"}), 400

        updates.append("price = ?")
        params.append(price)

    if "quantity_delta" in data:
        delta = data["quantity_delta"]

        if type(delta) is not int:
            return jsonify({"error": "Invalid quantity delta"}), 400

        updates.append("quantity = quantity + ?")
        params.append(delta)

    sql = f"UPDATE books SET {', '.join(updates)} WHERE id = ?"
    params.append(book_id)

    # Prevent stock from becoming negative
    if "quantity_delta" in data:
        sql += " AND quantity + ? >= 0"
        params.append(delta)

    conn = get_db_connection()

    try:
        cursor = conn.execute(sql, params)

        if cursor.rowcount == 0:
            exists = conn.execute(
                "SELECT id FROM books WHERE id = ?",
                (book_id,)
            ).fetchone()

            if exists is None:
                return jsonify({"error": "Book not found"}), 404

            return jsonify({"error": "Insufficient stock"}), 409

        conn.commit()

        book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        return jsonify({
            "message": "Book updated successfully",
            "book": dict(book)
        }), 200

    finally:
        conn.close()


if __name__ == "__main__":
    init_db()
    app.run(
        host="0.0.0.0",
        port=5001,
        debug=False
    )