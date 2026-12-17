import os
import math
import sqlite3
import requests
import time
from uuid import uuid4

from pathlib import Path
from threading import RLock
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

REPLICA_ID = os.getenv("REPLICA_ID", "order1")

IS_PRIMARY = os.getenv(
    "IS_PRIMARY", "true"
).lower() == "true"

PRIMARY_URL = os.getenv("PRIMARY_URL", "")
PEER_URL = os.getenv("PEER_URL", "")

CATALOG_URL = os.getenv(
    "CATALOG_URL",
    "http://127.0.0.1:5001"
)

FRONTEND_URL = os.getenv("FRONTEND_URL", "").rstrip("/")

write_lock = RLock()


# ==========================================
# Database Configuration
# ==========================================

DB_PATH = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "orders.db")
    )
)

REPLICATION_MARKER = DB_PATH.with_suffix(
    ".replication_pending"
)


# ==========================================
# Failure Handling
# ==========================================

def replication_blocked():

    return REPLICATION_MARKER.exists()


def mark_replication_pending():

    with REPLICATION_MARKER.open(
        "w", encoding="utf-8"
    ) as marker:

        marker.write(
            "Purchase or replication state uncertain"
        )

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

        # Preserve the existing Lab 1 orders.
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


# ==========================================
# Replication Status
# ==========================================

@app.route("/internal/status", methods=["GET"])
def replication_status():

    with write_lock:

        blocked = replication_blocked()

        return jsonify({
            "replica": REPLICA_ID,
            "primary": IS_PRIMARY,
            "ready": not blocked,
            "recovery_required": blocked
        }), 503 if blocked else 200


# ==========================================
# Replication Sender
# ==========================================

def cache_notify(action, book_id, operation_id):
    # Both order replicas invalidate before inserting an order.
    if not FRONTEND_URL:
        return False
    try:
        response = timed_cache_post(action, book_id, operation_id,
            f"{FRONTEND_URL}/internal/cache/{action}/{book_id}",
            json={"operation_id": operation_id, "replica": REPLICA_ID},
            timeout=5,
        )
        return response.status_code == 200
    except requests.exceptions.RequestException:
        app.logger.exception("Order cache notification failed")
        return False


def replicate_to_peer(order, operation_id):

    if not PEER_URL:

        app.logger.error(
            "Order peer URL is not configured"
        )

        return False

    try:

        response = requests.put(
            f"{PEER_URL}/internal/replicate/{order['id']}",
            json={**order, "operation_id": operation_id},
            timeout=15
        )

        if response.status_code != 200:

            app.logger.error(
                "Order replication failed: HTTP %s",
                response.status_code
            )

            return False

        app.logger.info(
            "Order %s replicated successfully",
            order["id"]
        )

        return True

    except requests.exceptions.RequestException as exc:

        app.logger.error(
            "Order replication failed: %s",
            exc
        )

        return False


# ==========================================
# Internal Replication Receiver
# ==========================================

@app.route(
    "/internal/replicate/<int:order_id>",
    methods=["PUT"]
)
def replicate_order(order_id):

    if IS_PRIMARY:

        return jsonify({
            "error": "Replication endpoint is secondary only"
        }), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid replication data"
        }), 400

    operation_id = data.get("operation_id")
    if not isinstance(operation_id, str) or not operation_id:
        return jsonify({"error": "Invalid operation ID"}), 400

    book_id = data.get("book_id")
    title = data.get("title")
    price = data.get("price")
    created_at = data.get("created_at")

    if type(book_id) is not int or book_id <= 0:

        return jsonify({
            "error": "Invalid book ID"
        }), 400

    if not isinstance(title, str) or not title:

        return jsonify({
            "error": "Invalid book title"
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

    if not isinstance(created_at, str) or not created_at:

        return jsonify({
            "error": "Invalid creation timestamp"
        }), 400

    expected_order = {
        "id": order_id,
        "book_id": book_id,
        "title": title,
        "price": price,
        "created_at": created_at
    }

    with write_lock:

        conn = get_db_connection()

        try:

            conn.execute("BEGIN IMMEDIATE")

            existing_order = conn.execute("""
                SELECT *
                FROM orders
                WHERE id = ?
            """, (order_id,)).fetchone()

            # Make repeated replication requests safe.
            if existing_order is not None:

                if dict(existing_order) == expected_order:

                    return jsonify({
                        "message": "Order already replicated",
                        "order_id": order_id,
                        "replica": REPLICA_ID
                    }), 200

                return jsonify({
                    "error": "Order ID conflict"
                }), 409

            if not cache_notify("invalidate", book_id, operation_id):
                conn.rollback()
                return jsonify({"error": "Cache invalidation failed"}), 503

            # Preserve the exact ID and timestamp
            # generated by the primary replica.
            conn.execute("""
                INSERT INTO orders (
                    id,
                    book_id,
                    title,
                    price,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                order_id,
                book_id,
                title,
                price,
                created_at
            ))

            conn.commit()

            app.logger.info(
                "Replica %s synchronized order %s",
                REPLICA_ID,
                order_id
            )

            return jsonify({
                "message": "Order replication successful",
                "order_id": order_id,
                "replica": REPLICA_ID
            }), 200

        except sqlite3.Error:

            conn.rollback()

            app.logger.exception(
                "Secondary order storage failed"
            )

            return jsonify({
                "error": "Secondary order storage failed"
            }), 500

        finally:

            conn.close()


# ==========================================
# POST /purchase/<book_id>
# ==========================================

@app.route(
    "/purchase/<int:book_id>",
    methods=["POST"]
)
def purchase_book(book_id):

    # ======================================
    # Secondary forwards purchases
    # ======================================

    if not IS_PRIMARY:

        if not PRIMARY_URL:

            return jsonify({
                "error": "Primary order URL not configured"
            }), 503

        try:

            response = requests.post(
                f"{PRIMARY_URL}/purchase/{book_id}",
                timeout=90
            )

            return jsonify(
                response.json()
            ), response.status_code

        except (requests.exceptions.RequestException, ValueError):

            return jsonify({
                "error": "Primary order unavailable",
                "outcome_uncertain": True
            }), 502

    # ======================================
    # Primary processes the purchase
    # ======================================

    with write_lock:

        if replication_blocked():

            return jsonify({
                "error": "Order recovery required",
                "recovery_required": True
            }), 503

        conn = None

        try:

            operation_id = "order-" + uuid4().hex
            # Invalidate before changing stock or writing the order.
            if not cache_notify("invalidate", book_id, operation_id):
                return jsonify({"error": "Cache invalidation failed"}), 503

            # Mark the operation before changing stock.
            mark_replication_pending()

            # Catalog performs the stock validation
            # and decrement as one serialized operation.
            response = requests.patch(
                f"{CATALOG_URL}/update/{book_id}",
                json={
                    "quantity_delta": -1
                },
                timeout=45
            )

            # These responses indicate a rejected purchase.
            if response.status_code == 404:

                clear_replication_pending()
                cache_notify("complete", book_id, operation_id)

                return jsonify({
                    "error": "Book not found"
                }), 404

            if response.status_code == 409:

                clear_replication_pending()
                cache_notify("complete", book_id, operation_id)

                return jsonify({
                    "error": "Out of stock"
                }), 409

            if response.status_code != 200:

                return jsonify({
                    "error": "Catalog stock update failed",
                    "recovery_required": True
                }), 503

            # Use the values returned by the actual update.
            book = response.json()["book"]

            conn = get_db_connection()

            conn.execute("BEGIN IMMEDIATE")

            cursor = conn.execute("""
                INSERT INTO orders (
                    book_id,
                    title,
                    price
                )
                VALUES (?, ?, ?)
            """, (
                book_id,
                book["title"],
                book["price"]
            ))

            order_id = cursor.lastrowid

            order = dict(
                conn.execute("""
                    SELECT *
                    FROM orders
                    WHERE id = ?
                """, (order_id,)).fetchone()
            )

            # Replicate before committing locally.
            if PEER_URL:

                if not replicate_to_peer(order, operation_id):

                    conn.rollback()

                    return jsonify({
                        "error": "Order replication failed",
                        "recovery_required": True
                    }), 503

            conn.commit()

            clear_replication_pending()
            if not cache_notify("complete", book_id, operation_id):
                app.logger.warning("Order committed; cache completion not confirmed")

            app.logger.info(
                "Bought book %s (order %s) via %s",
                book["title"],
                order_id,
                REPLICA_ID
            )

            return jsonify({
                "message": f"bought book {book['title']}",
                "order_id": order_id,
                "book_id": book_id,
                "remaining_stock": book["quantity"]
            }), 200

        except requests.exceptions.RequestException as exc:

            app.logger.error(
                "Catalog communication failed: %s",
                exc
            )

            return jsonify({
                "error": "Catalog unavailable",
                "recovery_required": replication_blocked()
            }), 502

        except (sqlite3.Error, OSError, ValueError, KeyError):

            if conn is not None:

                conn.rollback()

            app.logger.exception(
                "Purchase processing failed"
            )

            return jsonify({
                "error": "Purchase processing failed",
                "recovery_required": replication_blocked()
            }), 500

        finally:

            if conn is not None:

                conn.close()


# ==========================================
# Service Startup
# ==========================================

if __name__ == "__main__":

    init_db()

    app.logger.info(
        "Starting order replica %s | Primary: %s",
        REPLICA_ID,
        IS_PRIMARY
    )

    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=5002,
        debug=False,
        threaded=True
    )
