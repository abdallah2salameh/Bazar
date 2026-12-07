
from flask import Flask, jsonify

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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=True)
