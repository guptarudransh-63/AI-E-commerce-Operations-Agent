# 🛰️ AI E-commerce Operations Agent — Autonomous Operations Control Tower

An enterprise-grade e-commerce operations platform combining **deterministic supply-chain math**, **statistical time-series forecasting**, **NLP customer review intelligence**, **supplier reliability scoring**, **human-in-the-loop approval workflows**, and a **grounded multi-agent AI orchestrator** (with full deterministic offline fallback).

---

## ✨ Architecture Overview

```text
Streamlit Control Tower UI (Plotly + Custom Enterprise Dark/Light CSS)
        │  HTTP / JSON  (RBAC headers: X-User-Role, X-Operator-Name, optional X-API-Key)
        ▼
FastAPI Backend (Pydantic v2 Validation + Structured Logging + OpenAPI Docs)
        ├── Services Layer (Deterministic Math, Statsmodels, Scikit-learn, Pandas)
        │     ├── Inventory Intelligence     (Available Stock = max(0, Current - Reserved))
        │     ├── Demand Forecasting         (SMA, WMA, SES, Holt's Linear Trend + Cold-Start)
        │     ├── AI Replenishment Engine    (ROP, Safety Stock, Net Order Qty, MOQ, Pack Mult.)
        │     ├── Order Monitoring           (6 automated fulfillment exception rules)
        │     ├── Customer Review NLP        (Sentiment polarity + 5 complaint topics + TF-IDF)
        │     ├── Supplier Intelligence      (Reliability scoring 0-100 & lead-time variance)
        │     ├── Supplier Email Drafts      (DRAFT-only until explicit manager approval)
        │     └── Human-in-the-Loop & Audit  (Immutable AuditLog for every state change)
        ├── Multi-Agent AI Orchestrator      (6 Specialists + Main Orchestrator + Safe Tools)
        │     ├── OpenAI tool-calling loop when OPENAI_API_KEY is configured
        │     └── Automatic deterministic offline fallback when key is absent
        ▼
SQLAlchemy 2.0 + Alembic Migrations  (SQLite for Dev · PostgreSQL for Production)
```

---

## 🧩 Core Modules (All 10 UI Pages)

1. **Executive Overview** — Revenue, orders, AOV, period comparisons, inventory valuation, stockout risk, pending POs, fulfillment exceptions, customer sentiment, grounded AI insights, and actionable alerts.
2. **Inventory Intelligence** — `Available Stock = max(0, Current Stock - Reserved Stock)`, low-stock & stockout risk prediction, fast/medium/slow SKU velocity classification, valuation, auditable adjustments, and movement ledger.
3. **Demand Forecasting** — Compares **SMA**, **WMA**, **Single Exponential Smoothing**, and **Holt's Linear Trend (Damped)** across **7 / 14 / 30-day** horizons with **MAE**, **RMSE**, **zero-demand-protected MAPE**, **sMAPE**, **95% confidence intervals**, and **cold-start fallback** for new SKUs.
4. **Replenishment Planning** — Computes `ROP = Avg Daily Demand × Lead Time + Safety Stock` and `Net Order Qty = max(0, Target − Available − Incoming PO)`, enforcing **MOQ** and **packaging multiples**. Syncs prioritized recommendations to a human approval queue — **never auto-places POs**.
5. **Order Monitoring** — Detects failed payments, paid orders unfulfilled >48h, delayed shipments, missing tracking IDs, delivery exceptions, and orders exceeding expected delivery dates.
6. **Customer Reviews** — Deterministic NLP sentiment scoring + complaint topic detection (**Packaging Damage**, **Battery Issues**, **Product Durability**, **Delivery Delays**, **Sizing & Fitting**), weekly trends, product patterns, and TF-IDF negative phrases.
7. **Supplier Management** — Reliability scoring (0–100), quoted vs actual lead times, delayed vendor watchlist, PO history, and **DRAFT-only** AI supplier emails (`replenishment`, `delayed_po`, `quality_complaint`, `delivery_inquiry`).
8. **AI Operations Assistant** — Coordinates 6 specialized agents + Main Operations Orchestrator with grounded read-only/draft-only tools and audit traces.
9. **Audit Logs** — Immutable trail of inventory changes, approvals, PO updates, email drafts, alerts, and AI tool calls.
10. **Settings** — Live health/readiness, RBAC session role selector, Dark/Light theme switcher, API configuration, and repeatable demo seed trigger.

---

## 🛡️ Security & Operational Safety

- **Zero hardcoded secrets** — configured via `.env` (see `.env.example`).
- **Human-in-the-loop guardrails** — AI agents can **only** read verified data and create `DRAFT` supplier emails. They cannot modify inventory, issue refunds, place/approve POs, or send outbound emails.
- **Role-Based Access Control (RBAC)**:
  - `viewer`: read-only dashboards, analytics, AI queries.
  - `operator`: inventory adjustments, recommendation sync, email draft creation/editing, alert updates.
  - `manager`: approve/reject replenishment recommendations (creates POs), advance PO status, approve/reject supplier email drafts.
  - `admin`: full control including idempotent demo re-seeding.
- **Optional API Key Protection** — set `API_ACCESS_TOKEN` in `.env` to enforce `X-API-Key` validation.
- **No hallucinated figures** — every numerical figure returned by the assistant comes directly from verified backend tool executions.

---

## 🚀 Quick Start (Local Development)

### 1. Clone & Set Up Environment
```bash
git clone https://github.com/guptarudransh-63/AI-E-commerce-Operations-Agent.git
cd AI-E-commerce-Operations-Agent

python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
```

### 2. Initialize Database & Seed Realistic Demo Data
```bash
alembic upgrade head
python -m backend.seed
```
> Demo seeding is **100% idempotent** and marks all generated records with `is_demo=True`. It creates 36 SKUs (including 2 cold-start launches), 6 suppliers (including delayed vendors), 95+ days of historical orders, fulfillment exception showcase orders, 180+ reviews covering all 5 complaint categories, purchase orders, inventory movements, and sample `DRAFT` emails.

### 3. Run FastAPI Backend
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```
- Interactive Swagger Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`

### 4. Run Streamlit Control Tower Frontend (new terminal)
```bash
source .venv/bin/activate
streamlit run frontend/app.py --server.port 8501
```
- Control Tower UI: `http://localhost:8501`

---

## 🐳 Docker Compose Deployment (PostgreSQL + Backend + Frontend)

```bash
docker compose up --build
```
Services started:
- `postgres` (PostgreSQL 16) on port `5432`
- `backend` (FastAPI + Alembic migrations + idempotent seed) on port `8000`
- `frontend` (Streamlit Control Tower) on port `8501`

---

## 🧪 Running Tests

```bash
pytest
```
Runs automated unit & integration tests covering:
- Health & database connectivity + idempotent seeding
- Inventory formulas (`Available Stock = max(0, Current - Reserved)`), risk classification, auditable adjustments, RBAC
- All 4 forecasting algorithms (`SMA`, `WMA`, `SES`, `Holt`), MAE/RMSE/zero-demand-safe MAPE, CIs, cold-start fallback
- Replenishment math (ROP, safety stock, Net Order Qty, MOQ, pack multiples) & human approval workflow
- All 6 order fulfillment exception rules
- NLP review sentiment & complaint topic detection
- Supplier reliability scoring & delayed vendor ranking
- Multi-agent AI orchestrator (offline deterministic mode), safe tool guardrails, DRAFT-only emails
- API input validation & dashboard overview

---

## 📁 Project Structure

```text
├── backend/
│   ├── main.py              # FastAPI entry point & lifespan
│   ├── config.py            # Pydantic v2 BaseSettings
│   ├── database.py          # SQLAlchemy 2.0 (SQLite / PostgreSQL)
│   ├── security.py          # RBAC & API key verification
│   ├── logging_config.py    # Structured logging
│   ├── seed.py              # Idempotent demo data generator
│   ├── models/entities.py   # 12 relational ORM entities
│   ├── schemas/             # Pydantic v2 request/response schemas
│   ├── services/            # Deterministic business, ML & analytics engines
│   ├── agents/              # 6 specialists, orchestrator & safe tool registry
│   └── api/routes/          # Modular FastAPI routers
├── frontend/
│   ├── app.py               # Streamlit entry point & sidebar navigation
│   ├── api_client.py        # Typed FastAPI HTTP client
│   ├── theme.py             # Dark/light enterprise CSS, KPI cards & Plotly helpers
│   └── views/               # 10 Control Tower pages
├── migrations/              # Alembic migrations
├── tests/                   # Comprehensive pytest suite
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── pytest.ini
├── requirements.txt
└── .env.example
```

---

## License
MIT
