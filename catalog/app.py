
from flask import Flask, jsonify , request

app = Flask(__name__)

# Temporary book catalog
books = {
    1: {
        "title": "How to get a good grade in DOS in 40 minutes a day",
        "topic": "distributed systems",
        "quantity": 10,
        "price": 40
    },
    2: {
        "title": "RPCs for Noobs",
        "topic": "distributed systems",
        "quantity": 5,
        "price": 50
    },
    3: {
        "title": "Xen and the Art of Surviving Undergraduate School",
        "topic": "undergraduate school",
        "quantity": 8,
        "price": 35
    },
    4: {
        "title": "Cooking for the Impatient Undergrad",
        "topic": "undergraduate school",
        "quantity": 6,
        "price": 25
    }
}


@app.route("/info/<int:book_id>", methods=["GET"])
def get_book_info(book_id):
    book = books.get(book_id)

    if book is None:
        return jsonify({"error": "Book not found"}), 404

    return jsonify(book), 200


@app.route("/search/<string:topic>", methods=["GET"])
def search_books(topic):
    results = []

    for book_id, book in books.items():
        if book["topic"].lower() == topic.lower():
            results.append({
                "id": book_id,
                "title": book["title"]
            })

    return jsonify(results), 200


@app.route("/update/<int:book_id>", methods=["PATCH"])
def update_book(book_id):
    book = books.get(book_id)

    if book is None:
        return jsonify({"error": "Book not found"}), 404

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    if not data or any(
        key not in ("price", "quantity_delta") for key in data
    ):
        return jsonify({"error": "Invalid update fields"}), 400

    new_price = book["price"]
    new_quantity = book["quantity"]

    if "price" in data:
        price = data["price"]

        if (isinstance(price, bool)
                or not isinstance(price, (int, float))
                or not 0 <= price < float("inf")):
            return jsonify({"error": "Invalid price"}), 400

        new_price = price

    if "quantity_delta" in data:
        delta = data["quantity_delta"]

        if type(delta) is not int:
            return jsonify({"error": "Invalid quantity delta"}), 400

        new_quantity += delta

        if new_quantity < 0:
            return jsonify({"error": "Insufficient stock"}), 409

    book["price"] = new_price
    book["quantity"] = new_quantity

    return jsonify({
        "message": "Book updated successfully",
        "book": book
    }), 200

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=True)
