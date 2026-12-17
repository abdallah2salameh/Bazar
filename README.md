# Bazar.com - Distributed Online Book Store (Lab 2)

Distributed Operating Systems, Fall 2026. Python, Flask, SQLite and Docker Compose.

## Architecture

One Frontend with in-memory lookup cache and per-request round robin; two Catalog and two Order replicas. Primary-secondary synchronous REST replication and server-push invalidation before writes. Four persistent database volumes. Secondary writes forward to the primary; automatic failover is not implemented.

## Run

Requires Docker Desktop (Linux containers) and Compose. For host tests, install Python and `pip install -r requirements.txt` in a virtual environment.

```powershell
git clone -b lab2 https://github.com/abdallah2salameh/Bazar.git
cd Bazar
docker compose up --build -d
docker compose ps
Invoke-RestMethod "http://127.0.0.1:5000/info/5"
Invoke-RestMethod "http://127.0.0.1:5000/info/5"
Invoke-RestMethod "http://127.0.0.1:5000/cache/stats"
```

The frontend is available at http://127.0.0.1:5000. Only the frontend port is published. Fresh deployments seed both catalogs; existing Lab 1 databases require consistent snapshot initialization of the secondaries before accepting traffic. Do not overwrite existing synchronized volumes.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/info/<id>` | Book details (cached) |
| GET | `/search/<topic>` | Topic search |
| PATCH | `/update/<id>` | Price and/or quantity_delta |
| POST | `/purchase/<id>` | Buy one copy |
| GET | `/cache/stats` | Cache counters |
| GET | `/stats/load-balancing` | Backend routing counts |
| POST | `/cache/config` | Toggle cache with JSON enabled boolean |

Example write commands (change persistent state; use a test deployment):

```powershell
Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:5000/update/5" -ContentType "application/json" -Body '{"quantity_delta":1}'
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:5000/purchase/5"
```

## Tests and results

On a dedicated test deployment with no other writers, run `python tests/test_performance.py` and `python tests/test_overhead.py` from the root. These tests temporarily modify inventory and retain test orders. If a recovery-state file exists, inspect it and restore the recorded state before repeating a failed test. The legacy `tests/test_concurrency.py` requires book 4 to have exactly one copy; do not run it against preserved Lab 1 inventory. The Lab 2 last-copy scenario was tested using book 7.

Mean query latency: 14.367 ms without cache, 10.329 ms with cache. 60/60 consistency trials and 20/20 overhead trials passed. See committed CSV/JSON results and reports in docs.

## Persistence and limitations

`docker compose logs --tail=50` displays logs. `docker compose down` stops the system while preserving named volumes. Never use `docker compose down -v` to preserve data. GitHub stores source and results, not local database volumes.

No atomic cross-service transaction, automatic failover or automatic replica recovery. Uncertain writes may require manual reconciliation. Flask development server is for laboratory use. The tested read outage and restart do not establish safety under every write failure.

## Documentation

- [Lab 2 design](docs/lab2-design.pdf)
- [Lab 2 performance](docs/lab2-performance.pdf)
- [Lab 2 sample output](docs/lab2-sample-output.txt)
- Lab 1 documentation remains in docs/design.md, docs/design.pdf and docs/sample-output.txt; the lab1-final tag preserves its source.
