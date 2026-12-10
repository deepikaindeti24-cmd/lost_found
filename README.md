# DisasterRelief AI — Intelligent Emergency Response Platform

An AI-powered multi-agent emergency response and relief supply chain coordination platform built with **FastAPI**, **LangGraph**, **SQLAlchemy** (SQLite out of the box / PostgreSQL ready), **WebSockets**, **React 18**, and **OpenStreetMap (Leaflet)**.

## Multi-Agent Architecture

1. **Weather Monitoring Agent** — Evaluates flood, cyclone, and storm telemetry, flags affected hospitals and relief camps, and issues emergency alerts.
2. **Inventory Management Agent** — Audits food, water, and medical supplies across warehouses, flags shortages, and creates automated restock requests.
3. **Vehicle Tracking Agent** — Monitors emergency fleet availability, capacity, speed, and live GPS progress along delivery corridors.
4. **Route Optimization Agent** — Computes hazard-aware shortest safe routes (Dijkstra over road network segments), avoiding verified flooded or blocked corridors and recalculating when new hazards appear.
5. **Coordination Agent** — Orchestrates the LangGraph workflow (`StateGraph`), enforces **critical medical priority triage**, pairs supplies + vehicles + safe routes, and queues relief orders for **human operator approval**.
6. **Notification Agent** — Broadcasts updates over WebSockets and automatically switches to **LoRa Mesh / SMS Satellite Fallback** when primary internet connectivity fails.

## Safety & Governance Controls

- **Human-in-the-Loop Dispatch Gate**: AI-proposed relief orders (`pending_approval`) never auto-dispatch until an authorized operator approves them.
- **Verified Hazard Avoidance**: Flooded and blocked road segments are excluded from active routing and trigger automatic rerouting.
- **Critical Medical Priority**: Hospitals and critical medical needs are always triaged ahead of general supply requests.
- **Immutable Audit Logs**: Every AI decision, route block, restock, and human approval/rejection is recorded in `audit_logs`.
- **Offline Backup Comms Mode**: Toggleable failover channel simulation for internet outages.

## Running Locally

```powershell
# 1. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Run automated tests
pytest -v

# 3. Start the server (serves API, WebSocket /ws/live, and React dashboard at /)
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://127.0.0.1:8000** in your browser.

### PostgreSQL Deployment

Set `DATABASE_URL` (for example `postgresql+psycopg2://relief:relief_password@localhost:5432/disaster_relief`) or run `docker compose up` using [docker-compose.yml](docker-compose.yml).
