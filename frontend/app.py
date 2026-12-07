
from flask import Flask, jsonify
import requests
import os
import logging
from urllib.parse import quote

app = Flask(__name__)
app.logger.setLevel(logging.INFO)

# Backend service addresses
CATALOG_URL = os.getenv(
    "CATALOG_URL", "http://127.0.0.1:5001"
)

ORDER_URL = os.getenv(
    "ORDER_URL", "http://127.0.0.1:5002"
)


# Forward client requests to backend services
def forward_request(service_url, endpoint, method="GET"):
    try:
        response = requests.request(
            method,
            f"{service_url}/{endpoint}",
            timeout=5
        )

        data = response.json()

        app.logger.info(
            "%s /%s -> HTTP %s",
            method,
            endpoint,
            response.status_code
        )

        return jsonify(data), response.status_code

    except requests.exceptions.RequestException:
        app.logger.exception("Backend service unavailable")
        return jsonify({
            "error": "Backend service unavailable"
        }), 502

    except ValueError:
        app.logger.error("Invalid JSON from backend")
        return jsonify({
            "error": "Invalid backend response"
        }), 502


# Search books by topic
@app.route("/search/<path:topic>", methods=["GET"])
def search_books(topic):
    encoded_topic = quote(topic, safe="")
    return forward_request(
        CATALOG_URL,
        f"search/{encoded_topic}"
    )


# Get information about a book
@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):
    return forward_request(
        CATALOG_URL,
        f"info/{book_id}"
    )


# Purchase a book
@app.route("/purchase/<int:book_id>", methods=["POST"])
def purchase_book(book_id):
    return forward_request(
        ORDER_URL,
        f"purchase/{book_id}",
        method="POST"
    )


if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=5000,
        debug=False,
        threaded=True
    )
