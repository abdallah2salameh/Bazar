# Bazar – Lab 1 Design Document

## 1. Project Overview

Bazar is a distributed bookstore application implemented using a microservices architecture. The system allows users to retrieve book information and purchase books through a frontend service.

The application consists of three independent Flask services:

- **Catalog Service:** Stores book information, provides search and information APIs, and manages book stock.
- **Order Service:** Handles purchase requests and records successful orders in an SQLite database.
- **Frontend Service:** Provides the client-facing API and communicates with the Catalog and Order services.

## 2. System Architecture

The application uses three independent services communicating through HTTP REST APIs.

The frontend acts as the entry point for client requests:

1. The client sends a request to the frontend.
2. The frontend forwards book information requests to the Catalog service.
3. Purchase requests are forwarded to the Order service.
4. The Order service communicates with the Catalog service to verify and update stock.
5. Successful purchases are recorded in SQLite.

Docker Compose is used to run and manage the services together.

## 3. Implementation Details

### Catalog Service

The Catalog service manages the bookstore inventory. It supports searching for books, retrieving book information, and updating stock quantities.

### Order Service

The Order service processes purchase requests and stores successful orders in SQLite. It uses transaction-based stock handling to prevent multiple concurrent requests from purchasing the same final copy.

### Frontend Service

The Frontend service exposes the client-facing endpoints and forwards requests to the appropriate backend service. It also handles backend communication failures.

### Database Persistence

SQLite stores completed orders in `/data/orders.db`. Docker volumes preserve the database data across container restarts and recreation.

## 4. Concurrency and Failure Handling

A concurrency test was implemented to verify that two clients cannot purchase the same final copy simultaneously.

The test produced:
- First client: HTTP 200 – purchase successful.
- Second client: HTTP 409 – out of stock.

This confirms that the system prevents overselling under the tested concurrent purchase scenario.

Backend failure handling was also tested. When the Catalog or Order service was stopped, the frontend returned HTTP 502 instead of silently succeeding.

## 5. Design Trade-offs and Limitations

The microservices architecture separates responsibilities and makes individual services easier to maintain.

SQLite provides simple persistent storage without requiring a separate database server.

Docker Compose simplifies deployment and service management.

However, the current implementation does not yet provide replication, distributed caching, or advanced load balancing. These capabilities are addressed in Lab 2.

## 6. Possible Improvements

Future improvements include:
- Replicating Catalog and Order services.
- Introducing load balancing between replicas.
- Adding an in-memory cache for frequently requested book information.
- Implementing cache invalidation to maintain consistency.
- Measuring performance under different workloads.

## 7. How to Run the Application

Requirements:
- Python
- Docker Desktop
- Docker Compose

From the project root directory, run:

```powershell
docker compose up --build -d
```

Check the running services:

```powershell
docker compose ps
```

The frontend is available at:

`http://127.0.0.1:5000`

To stop the application:

```powershell
docker compose down
```

To stop the application while preserving Docker volumes:

```powershell
docker compose down
```

The persistent database volume is retained unless explicitly removed with the `-v` option.
