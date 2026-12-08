# Bazar.com — Distributed Online Book Store

## Project Overview

Bazar.com is a distributed online bookstore developed for the Distributed and Operating Systems Lab 1.

The system uses a two-tier microservices architecture consisting of three independent services communicating through HTTP REST APIs.

## Architecture

- **Frontend Service (Port 5000):** Receives client requests and forwards them to the appropriate backend service.
- **Catalog Service (Port 5001):** Manages book information, topics, prices, and inventory.
- **Order Service (Port 5002):** Processes purchases, updates inventory through the Catalog Service, and records successful orders.

The system uses Python, Flask, SQLite, and Docker Compose.

## REST API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/search/<topic>` | Search for books by topic |
| GET | `/info/<book_id>` | Retrieve book details |
| POST | `/purchase/<book_id>` | Purchase one copy of a book |
| PATCH | `/update/<book_id>` | Update book price or stock (Catalog API) |

## How to Run

### Prerequisites

- Docker Desktop with Linux containers
- Docker Compose
- Python 3 with the `requests` package (for local test scripts)

### Start the System

Clone the repository:

```bash
git clone https://github.com/abdallah2salameh/Bazar.git
cd Bazar
```

Start all three services:

```bash
docker compose up --build -d
```

Verify the containers:

```bash
docker compose ps
```

### Test the Application

Run the following commands in Windows PowerShell:

```powershell
Invoke-RestMethod "http://127.0.0.1:5000/search/distributed%20systems"
Invoke-RestMethod "http://127.0.0.1:5000/info/2"
Invoke-RestMethod "http://127.0.0.1:5000/purchase/2" -Method Post
```

### Run Concurrency Test

Make sure the inventory of book 4 is set to one copy before running the test.

```bash
python tests/test_concurrency.py
```

The expected result is one successful purchase, one rejected purchase, and zero remaining stock.

### View Logs

```bash
docker compose logs --tail=50
```

### Stop the System

```bash
docker compose down
```

Docker named volumes preserve the SQLite databases when containers are removed. Do not use `docker compose down -v` unless you want to delete the database volumes.

## Persistence and Concurrency

Catalog and Order services use separate SQLite databases stored in Docker named volumes.

Catalog uses conditional SQL updates to prevent inventory quantities from becoming negative when multiple purchase requests arrive concurrently.

## Known Limitations

Stock deduction and order logging occur in separate services without a distributed transaction. If the order service fails after inventory is decremented but before the order is stored, the inventory and order log may become inconsistent.

The application uses Flask's development server and is intended for laboratory demonstration rather than production deployment.

## Documentation

Execution logs and sample outputs are available in `docs/sample-output.txt`. A design document describing the system architecture, design decisions, limitations, and possible improvements is included in the `docs` directory.