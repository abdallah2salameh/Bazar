import os
import sqlite3
import math
import requests
import time

from pathlib import Path
from threading import RLock
from uuid import uuid4
from flask import Flask, jsonify, request


app = Flask(__name__)
app.logger.setLevel("INFO")

def timed_cache_post(action, book_id, operation_id, url, **kwargs):
    """Measure actual backend-to-frontend HTTP round trips."""
    start = time.perf_counter()
    response = requests.post(url, **kwargs)
    elapsed_ms = (time.perf_counter() - start) * 1000
    app.logger.info(
        "CACHE_RTT replica=%s action=%s book=%s operation=%s status=%s ms=%.6f",
        REPLICA_ID, action, book_id, operation_id,
        response.status_code, elapsed_ms
    )
    return response



# ==========================================
# Lab 2 - Replication Configuration
# ==========================================

REPLICA_ID = os.getenv("REPLICA_ID", "catalog1")

IS_PRIMARY = os.getenv(
    "IS_PRIMARY", "true"
).lower() == "true"

PRIMARY_URL = os.getenv("PRIMARY_URL", "")
PEER_URL = os.getenv("PEER_URL", "")
FRONTEND_URL = os.getenv("FRONTEND_URL", "")

write_lock = RLock()

# Changes whenever a replicated write begins
replication_generation = uuid4().hex


# ==========================================
# Database Configuration
# ==========================================

DB_PATH = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "catalog.db")
    )
)

REPLICATION_MARKER = DB_PATH.with_suffix(
    ".replication_pending"
)


# ==========================================
# Replication Failure Handling
# ==========================================

def replication_blocked():
    return REPLICATION_MARKER.exists()


def mark_replication_pending():
    with REPLICATION_MARKER.open(
        "w", encoding="utf-8"
    ) as marker:
        marker.write("Replication pending or uncertain")
        marker.flush()
        os.fsync(marker.fileno())


def clear_replication_pending():
    REPLICATION_MARKER.unlink(missing_ok=True)


# ==========================================
# Database Connection
# ==========================================

def get_db_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


# ==========================================
# Database Initialization
# ==========================================

def init_db():

    conn = get_db_connection()

    try:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                quantity INTEGER NOT NULL
                    CHECK(quantity >= 0),
                price REAL NOT NULL
                    CHECK(price >= 0)
            )
        """)

        initial_books = [

            (
                1,
                "How to get a good grade in DOS in 40 minutes a day",
                "distributed systems",
                10,
                40
            ),

            (
                2,
                "RPCs for Noobs",
                "distributed systems",
                5,
                50
            ),

            (
                3,
                "Xen and the Art of Surviving Undergraduate School",
                "undergraduate school",
                8,
                35
            ),

            (
                4,
                "Cooking for the Impatient Undergrad",
                "undergraduate school",
                6,
                25
            ),

            # Lab 2 books

            (
                5,
                "How to finish Project 3 on time",
                "programming",
                10,
                35
            ),

            (
                6,
                "Why theory classes are so hard.",
                "education",
                10,
                30
            ),

            (
                7,
                "Spring in the Pioneer Valley",
                "general",
                10,
                45
            )

        ]

        # Preserve existing database records
        conn.executemany("""
            INSERT OR IGNORE INTO books
            (id, title, topic, quantity, price)
            VALUES (?, ?, ?, ?, ?)
        """, initial_books)

        conn.commit()

    finally:
        conn.close()


# ==========================================
# Internal Replication Status
# ==========================================

@app.route("/internal/status", methods=["GET"])
def replication_status():

    if not IS_PRIMARY:
        return jsonify({
            "error": "Primary endpoint only"
        }), 403

    with write_lock:

        if replication_blocked():
            return jsonify({
                "replica": REPLICA_ID,
                "ready": False,
                "recovery_required": True
            }), 503

        return jsonify({
            "replica": REPLICA_ID,
            "ready": True,
            "generation": replication_generation
        }), 200


def get_primary_generation():

    if not PRIMARY_URL:
        return None

    try:

        response = requests.get(
            f"{PRIMARY_URL}/internal/status",
            timeout=10
        )

        if response.status_code != 200:
            return None

        data = response.json()

        if not data.get("ready"):
            return None

        return data.get("generation")

    except (requests.exceptions.RequestException, ValueError):
        return None


# ==========================================
# Local Database Queries
# ==========================================

def read_book(book_id):

    conn = get_db_connection()

    try:

        book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (book_id,)
        ).fetchone()

        if book is None:
            return None

        return dict(book)

    finally:
        conn.close()


def read_topic(topic):

    conn = get_db_connection()

    try:

        books = conn.execute("""
            SELECT id, title
            FROM books
            WHERE LOWER(topic) = LOWER(?)
            ORDER BY id
        """, (topic,)).fetchall()

        return [dict(book) for book in books]

    finally:
        conn.close()


# ==========================================
# Consistent Replica Reads
# ==========================================

def consistent_read(reader, *args):

    if IS_PRIMARY:

        with write_lock:

            if replication_blocked():
                return False, None

            return True, reader(*args)

    # Verify that no primary write overlaps
    # the secondary database read.
    for _ in range(3):

        before = get_primary_generation()

        if before is None:
            return False, None

        result = reader(*args)

        after = get_primary_generation()

        if after is None:
            return False, None

        if before == after:
            return True, result

    return False, None


# ==========================================
# GET /info/<book_id>
# ==========================================

@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):

    ready, book = consistent_read(
        read_book, book_id
    )

    if not ready:
        return jsonify({
            "error": "Catalog consistency unavailable"
        }), 503

    if book is None:
        return jsonify({
            "error": "Book not found"
        }), 404

    return jsonify(book), 200


# ==========================================
# GET /search/<topic>
# ==========================================

@app.route("/search/<string:topic>", methods=["GET"])
def search_books(topic):

    ready, books = consistent_read(
        read_topic, topic
    )

    if not ready:
        return jsonify({
            "error": "Catalog consistency unavailable"
        }), 503

    return jsonify(books), 200


# ==========================================
# Cache Invalidation
# ==========================================

def invalidate_cache(book_id, operation_id):

    # Allows development without a cache.
    if not FRONTEND_URL:
        return True

    try:

        response = timed_cache_post("invalidate", book_id, operation_id,
            f"{FRONTEND_URL}/internal/cache/invalidate/{book_id}",
            json={
                "operation_id": operation_id,
                "replica": REPLICA_ID
            },
            timeout=5
        )

        if response.status_code != 200:

            app.logger.error(
                "Cache invalidation failed: HTTP %s",
                response.status_code
            )

            return False

        app.logger.info(
            "Cache invalidated for book %s",
            book_id
        )

        return True

    except requests.exceptions.RequestException as exc:

        app.logger.error(
            "Cache invalidation failed: %s", exc
        )

        return False


def finish_cache_update(book_id, operation_id):

    if not FRONTEND_URL:
        return True

    try:

        response = timed_cache_post("complete", book_id, operation_id,
            f"{FRONTEND_URL}/internal/cache/complete/{book_id}",
            json={
                "operation_id": operation_id,
                "replica": REPLICA_ID
            },
            timeout=5
        )

        return response.status_code == 200

    except requests.exceptions.RequestException as exc:

        app.logger.error(
            "Cache completion failed: %s", exc
        )

        return False


# ==========================================
# Replication Sender
# ==========================================

def replicate_to_peer(book, operation_id):

    if not PEER_URL:

        app.logger.error(
            "Catalog peer URL is not configured"
        )

        return False

    try:

        response = requests.put(
            f"{PEER_URL}/internal/replicate/{book['id']}",
            json={
                "quantity": book["quantity"],
                "price": book["price"],
                "operation_id": operation_id
            },
            timeout=15
        )

        if response.status_code != 200:

            app.logger.error(
                "Replication failed: HTTP %s",
                response.status_code
            )

            return False

        app.logger.info(
            "Book %s replicated successfully",
            book["id"]
        )

        return True

    except requests.exceptions.RequestException as exc:

        app.logger.error(
            "Replication failed: %s", exc
        )

        return False


# ==========================================
# Internal Replication Receiver
# ==========================================

@app.route(
    "/internal/replicate/<int:book_id>",
    methods=["PUT"]
)
def replicate_book(book_id):

    if IS_PRIMARY:

        return jsonify({
            "error": "Replication endpoint is secondary only"
        }), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid replication data"
        }), 400

    quantity = data.get("quantity")
    price = data.get("price")
    operation_id = data.get("operation_id")

    if not isinstance(operation_id, str) or not operation_id:

        return jsonify({
            "error": "Invalid operation ID"
        }), 400

    if type(quantity) is not int or quantity < 0:

        return jsonify({
            "error": "Invalid quantity"
        }), 400

    if (
        isinstance(price, bool)
        or not isinstance(price, (int, float))
        or not math.isfinite(price)
        or price < 0
    ):

        return jsonify({
            "error": "Invalid price"
        }), 400

    with write_lock:

        conn = get_db_connection()

        try:

            exists = conn.execute(
                "SELECT id FROM books WHERE id = ?",
                (book_id,)
            ).fetchone()

            if exists is None:

                return jsonify({
                    "error": "Book not found"
                }), 404

            # Invalidate cache before database update.
            if not invalidate_cache(book_id, operation_id):

                return jsonify({
                    "error": "Cache invalidation failed"
                }), 503

            # Apply absolute values rather than deltas.
            conn.execute("""
                UPDATE books
                SET quantity = ?, price = ?
                WHERE id = ?
            """, (
                quantity,
                price,
                book_id
            ))

            conn.commit()

            app.logger.info(
                "Replica %s synchronized book %s",
                REPLICA_ID,
                book_id
            )

            return jsonify({
                "message": "Replication successful",
                "replica": REPLICA_ID,
                "book_id": book_id
            }), 200

        except sqlite3.Error:

            conn.rollback()

            app.logger.exception(
                "Secondary database update failed"
            )

            return jsonify({
                "error": "Secondary database update failed"
            }), 500

        finally:
            conn.close()


# ==========================================
# PATCH /update/<book_id>
# ==========================================

@app.route("/update/<int:book_id>", methods=["PATCH"])
def update_book(book_id):

    global replication_generation

    data = request.get_json(silent=True)

    # ======================================
    # Secondary forwards writes to Primary
    # ======================================

    if not IS_PRIMARY:

        try:

            response = requests.patch(
                f"{PRIMARY_URL}/update/{book_id}",
                json=data,
                timeout=40
            )

            return jsonify(
                response.json()
            ), response.status_code

        except (requests.exceptions.RequestException, ValueError):

            return jsonify({
                "error": "Primary catalog unavailable"
            }), 502

    # ======================================
    # Validate request
    # ======================================

    if not isinstance(data, dict) or not data:

        return jsonify({
            "error": "Invalid JSON"
        }), 400

    if any(
        key not in ("price", "quantity_delta")
        for key in data
    ):

        return jsonify({
            "error": "Invalid update fields"
        }), 400

    if "price" in data:

        price = data["price"]

        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price < 0
        ):

            return jsonify({
                "error": "Invalid price"
            }), 400

    if "quantity_delta" in data:

        if type(data["quantity_delta"]) is not int:

            return jsonify({
                "error": "Invalid quantity delta"
            }), 400

    # ======================================
    # Serialize write operations
    # ======================================

    with write_lock:

        if replication_blocked():

            return jsonify({
                "error": "Catalog replication recovery required",
                "recovery_required": True
            }), 503

        conn = get_db_connection()

        try:

            conn.execute("BEGIN IMMEDIATE")

            book = conn.execute(
                "SELECT * FROM books WHERE id = ?",
                (book_id,)
            ).fetchone()

            if book is None:

                return jsonify({
                    "error": "Book not found"
                }), 404

            updated_book = dict(book)

            # Calculate final values
            if "price" in data:

                updated_book["price"] = data["price"]

            if "quantity_delta" in data:

                updated_book["quantity"] += (
                    data["quantity_delta"]
                )

            # Prevent overselling
            if updated_book["quantity"] < 0:

                return jsonify({
                    "error": "Insufficient stock"
                }), 409

            operation_id = uuid4().hex

            replication_generation = operation_id

            # Persist uncertain operation state.
            if PEER_URL or FRONTEND_URL:

                mark_replication_pending()

            # Invalidate cache BEFORE database writes.
            if not invalidate_cache(book_id, operation_id):

                conn.rollback()

                return jsonify({
                    "error": "Cache invalidation failed",
                    "recovery_required": True
                }), 503

            # Update local database without committing yet.
            conn.execute("""
                UPDATE books
                SET quantity = ?, price = ?
                WHERE id = ?
            """, (
                updated_book["quantity"],
                updated_book["price"],
                book_id
            ))

            # Synchronous replication
            if PEER_URL:

                if not replicate_to_peer(
                    updated_book,
                    operation_id
                ):

                    conn.rollback()

                    return jsonify({
                        "error": "Catalog replication failed",
                        "recovery_required": True
                    }), 503

            # Commit only after peer confirmation.
            conn.commit()

            # Both database updates are complete.
            if PEER_URL or FRONTEND_URL:

                clear_replication_pending()

            # Allow cache population again.
            if not finish_cache_update(
                book_id,
                operation_id
            ):

                app.logger.error(
                    "Database committed but cache completion "
                    "failed for book %s",
                    book_id
                )

            app.logger.info(
                "Book %s updated by replica %s",
                book_id,
                REPLICA_ID
            )

            return jsonify({
                "message": "Book updated successfully",
                "book": updated_book
            }), 200

        except (sqlite3.Error, OSError):

            conn.rollback()

            app.logger.exception(
                "Catalog update failed"
            )

            return jsonify({
                "error": "Catalog update failed",
                "recovery_required": replication_blocked()
            }), 500

        finally:
            conn.close()


# ==========================================
# Service Startup
# ==========================================

if __name__ == "__main__":

    init_db()

    app.logger.info(
        "Starting catalog replica %s | Primary: %s",
        REPLICA_ID,
        IS_PRIMARY
    )

    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=5001,
        debug=False,
        threaded=True
    )
