# Bazar - Lab 2 Design Report

Distributed Operating Systems | Fall 2026

## 1. Architecture and interfaces

Bazar extends the Lab 1 bookstore with two Catalog replicas and two Order replicas, while retaining a single Frontend. All communication uses HTTP REST and JSON. Python/Flask implements the services; SQLite stores inventory and orders in four separate persistent Docker volumes. The catalog contains seven books, including the three titles specified in Lab 2. Prices, topics and initial quantities for the new books are locally chosen seed values.

The Frontend listens on host 127.0.0.1:5000. Catalog replicas use port 5001 and Order replicas port 5002 inside the Compose network. Per-request round robin selects a backend for uncached requests. A cache hit avoids backend routing. Both replicas accept routed requests, but secondary writes are forwarded to their primary. Thus reads are distributed while writes are serialized at the primary.

Public endpoints: GET /info/{id} returns book details; GET /search/{topic} returns matching books; PATCH /update/{id} accepts price and/or quantity_delta; POST /purchase/{id} purchases one copy. GET /cache/stats and GET /stats/load-balancing expose diagnostic counters. POST /cache/config toggles caching for experiments.

## 2. Replication and cache consistency

Each primary serializes writes with a lock. Catalog computes the new absolute stock and price, rejects negative stock, and sends the resulting state to its secondary. Order replicates the exact order record, including its ID and timestamp. A successful write is reported only after peer acknowledgement and local commit. Secondary reads check the primary generation before and after reading, retrying or rejecting reads if a stable generation cannot be obtained.

The Frontend stores recent /info responses in memory, keyed by book ID. A miss queries Catalog; search and writes bypass the cache. Before database writes, backend replicas push invalidation messages to the Frontend. Operation IDs track pending updates; completion messages release the pending state. Generation counters prevent an older in-flight miss from repopulating an invalidated cache entry. Reads bypass the cache while an update is pending.

A purchase invalidates the cache, requests a stock decrement from Catalog, records the order, replicates it, and completes its cache operation. A rejected stock decrement returns an error rather than creating an order. Persistent recovery markers block further affected operations after uncertain replication outcomes. They are not an automatic recovery protocol.

## 3. Tradeoffs, evidence and improvements

Primary-secondary synchronous replication simplifies ordering and avoids concurrent conflicting writes, but adds network latency and limits write throughput. Round robin is simple but not health-aware. In the tested secondary outage, two of four queries succeeded and two returned 502; after restart all four succeeded. A full restart preserved seven identical catalog rows and 108 identical order rows per replica. The in-memory cache restarted empty.

Measured mean lookup latency fell from 14.367 to 10.329 ms (28.11%). Purchase latency changed from 103.653 to 104.097 ms. All 60 consistency trials and 20 overhead trials passed. The separate performance report provides tables and plots. These tests do not establish correctness under every concurrent or failure scenario.

There is no atomic transaction spanning inventory and order storage. A crash or timeout between steps may leave stock and order records inconsistent; a peer may commit before a primary fails. Recovery requires inspection and reconciliation. No automatic failover, authentication, bounded cache replacement or production WSGI server is provided. Potential extensions include health-aware routing, a durable purchase state machine with idempotency keys and reconciliation, replica bootstrap/snapshot synchronization, readiness checks, and a bounded LRU cache. Test failures during writes before claiming stronger guarantees.

## 4. Running and demonstrating the system

Install Docker Desktop with Linux containers and Docker Compose. For host test scripts, install Python and the requirements. Clone the repository and explicitly select lab2. Run commands from the repository root. Fresh deployments initialize matching catalog seeds and empty order databases; when migrating existing Lab 1 data, stop writers and initialize the secondary databases from consistent primary snapshots before accepting traffic. Do not attach an empty secondary to a populated primary without synchronization. Existing local volumes in the tested deployment already contain synchronized data.

Use the commands below to start the system and inspect cache behavior. Benchmarks change test-book stock temporarily and retain successful test orders; run them only on a dedicated test deployment with no other writers. Do not rerun benchmarks on the preserved submission data just to view results. Stop with docker compose down (never add -v when preserving data).

```powershell
git clone -b lab2 https://github.com/abdallah2salameh/Bazar.git
cd Bazar
docker compose up --build -d
docker compose ps
Invoke-RestMethod "http://127.0.0.1:5000/info/5"
Invoke-RestMethod "http://127.0.0.1:5000/info/5"
Invoke-RestMethod "http://127.0.0.1:5000/cache/stats"
docker compose down
```
