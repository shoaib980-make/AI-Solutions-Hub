# AI Solutions Hub — Intelligent AI Sales & Customer Support Automation

An enterprise-grade, full-stack AI automation platform for **AI Solutions Hub**, integrating FastAPI, OpenRouter (`openai/gpt-4o-mini`), Supabase PostgreSQL with `pgvector` RAG, n8n workflow orchestration, Monday.com CRM lead & ticket tracking, and automated Gmail notifications.

---

## 🚀 Live Architecture Overview

```mermaid
flowchart TD
    A["Web Client / Browser UI"] -->|POST /inquiry| B["FastAPI Application"]
    B -->|Sanitize & Validate| V["Email & Input Validator"]
    V -->|Idempotency Check| D["Duplicate Detection Engine"]
    B -->|AI Semantic Classification| C["OpenRouter (gpt-4o-mini)"]
    C -->|Structured JSON| B
    B -->|Store Customer Inquiry| S[("Supabase Database")]
    B -->|Async HTTP Dispatch| N["n8n Webhook Workflow"]
    N -->|Sales Route| M1["Monday.com Sales CRM"]
    N -->|Normal Support Route| M2["Monday.com Tickets + Auto Email"]
    N -->|Urgent Outage Route| M3["Internal On-Call Email Escalation"]
    A -.->|POST /ask RAG| B
    B -.->|text-embedding-3-small| E["OpenRouter Embedding"]
    E -.->|Vector Similarity Search| K[("Supabase pgvector (knowledge_chunks)")]
    K -.->|Grounded Answer| B
```

---

## 🛠️ Complete Technology Stack

* **Backend**: Python 3.11, FastAPI, Uvicorn, Pydantic, HTTPX, Python Standard Library (`difflib`, `hashlib`, `unittest`).
* **AI Models**: OpenRouter (`openai/gpt-4o-mini` for intent classification & RAG synthesis; `openai/text-embedding-3-small` for 1536-dim vector embeddings).
* **Vector Database**: Supabase PostgreSQL with `pgvector` extension and cosine distance RPC (`match_knowledge_chunks`).
* **Automation Workflow**: n8n (webhook intake, conditional branching for sales vs. support vs. emergency escalation).
* **CRM Management**: Monday.com board integration (AI Sales CRM).
* **Email Notifications**: Gmail service automated alerts.
* **Frontend Portal**: Modern SaaS Design System (Navy, Slate, Blue), Vanilla ES6 JavaScript (zero build step needed).

---

## 📂 Project Structure

```
AI_Sales_Automation/
├── backend/
│   └── main.py                     # FastAPI application, RAG endpoints, idempotency & security
├── documents/
│   ├── company_knowledge.txt       # Enterprise RAG knowledge base (pricing, SLAs, features)
│   └── test_messages.txt           # Reference test messages for sales and support
├── frontend/                       # Client-facing SaaS Demo Portal
│   ├── index.html                  # Landing page, Solutions, Live Demo, RAG Explorer
│   ├── css/style.css               # Design system styling
│   └── js/
│       ├── config.js               # API base URL configuration
│       ├── api.js                  # Fetch client with structured error handling
│       ├── demo.js                 # Live inquiry controller & validation hints
│       ├── rag.js                  # Live RAG query explorer with similarity badges
│       └── app.js                  # Navigation, health badges, demo request modal
├── migrations/
│   └── 001_initial_schema.sql      # Supabase tables, indexes, and vector RPC function
├── tests/
│   ├── test_unit_core.py           # Unit tests (email typos, sanitization, JSON parsing)
│   └── test_api_mocked.py          # API integration tests with mocked external services
├── .env.example                    # Template environment variables
├── requirements.txt                # Complete Python dependencies
└── README.md                       # Comprehensive system documentation
```

---

## ⚡ Quick Start Instructions

### 1. Environment & Dependencies

```powershell
# Activate local virtual environment
.\.venv\Scripts\Activate.ps1

# Install requirements
pip install -r requirements.txt
```

### 2. Configure Environment (`.env`)

Copy `.env.example` to `.env` and fill in your keys:
```env
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MODEL=openai/gpt-4o-mini
OPENROUTER_EMBEDDING_MODEL=openai/text-embedding-3-small
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SECRET_KEY=your-supabase-secret-key
N8N_WEBHOOK_URL=http://localhost:5678/webhook/customer-inquiry
```

### 3. Database Setup (Supabase)

If setting up on a fresh Supabase database, execute [`migrations/001_initial_schema.sql`](migrations/001_initial_schema.sql) in the Supabase SQL Editor.

### 4. Run the Server

```powershell
python -m uvicorn backend.main:app --reload
```
Open **[http://localhost:8000](http://localhost:8000)** in your browser.

---

## 🧪 Running Automated Tests

All tests run fully offline using mocks (no real emails, CRM records, or paid API credits consumed):

```powershell
# Run the entire test suite:
python -m unittest discover tests
```

---

## 📡 API Endpoints Reference

### 1. `POST /inquiry`
Receives customer inquiries, checks duplicate submissions (idempotency), validates email formatting and domain typos, classifies intent/priority/urgency via OpenRouter, saves to Supabase, and dispatches to n8n.
* **Payload**:
  ```json
  {
    "customer_name": "Sarah Connor",
    "email": "sarah@skynet-defense.com",
    "message": "I am interested in purchasing your AI Voice Agent. Can I book a demo?"
  }
  ```
* **Status Codes**:
  * `200 OK`: Classified, stored in Supabase, and forwarded to n8n.
  * `422 Unprocessable Entity`: Invalid email syntax or detected domain typo with suggestion.

### 2. `POST /ask`
Grounded Retrieval-Augmented Generation (RAG) query endpoint.
* **Payload**:
  ```json
  {
    "question": "What are the pricing tiers for the AI Voice Agent?"
  }
  ```
* **Response**: Includes grounded `answer`, `confidence` level, and `source_details` with similarity percentage matching.

### 3. `POST /admin/reindex`
Administrative endpoint to safely re-embed and reload the `documents/company_knowledge.txt` document into Supabase vector chunks.

### 4. Health Checks
* `GET /health` &rarr; `{"status": "healthy"}`
* `GET /supabase-health` &rarr; Verifies Supabase vector database connectivity.

---

## 📊 Admin Analytics Dashboard

Access the authenticated Admin Analytics Dashboard at **[http://localhost:8000/dashboard](http://localhost:8000/dashboard)** (or `/admin`).

### Setup
Add `ADMIN_API_KEY=<your-secret-token>` to your `.env` file. All `/analytics/*` endpoints fail closed (`503` if unconfigured, `401` if invalid) and require `X-Admin-Key` or `Authorization: Bearer <token>`.

### Analytics Endpoints
All analytics endpoints accept `range` (`today`, `7d`, `30d`, `90d`, `this_month`, `this_year`, `custom`), `start_date`, and `end_date` (`YYYY-MM-DD`), evaluated in **Asia/Karachi (PKT, UTC+5)** time, and exclude duplicate `(email, message)` submissions without exposing customer PII:
* `GET /analytics/overview` — Unique inquiry totals, period-over-period % change, sales leads, support ticket statuses/priorities, demo requests, and honest availability flags for untracked metrics (e.g., conversion rate, lead scoring).
* `GET /analytics/trends?granularity=daily|weekly|monthly` — Time-series inquiry volume by type.
* `GET /analytics/distribution` — Inquiry type, support priority, and product breakdowns.
* `GET /analytics/demo-requests` — Demo request status and product demand breakdown.

---

## 📞 Retell AI Browser-Based Urgent Support Alerts

When a **new** customer support inquiry is classified as **HIGH** or **CRITICAL** priority, the backend registers an urgent admin alert and surfaces it in the **URGENT SUPPORT ALERTS** panel on the Admin Dashboard (`/dashboard`). Clicking **LISTEN TO AI ALERT** creates a secure, authenticated Retell Web Call session (`POST https://api.retellai.com/v2/create-web-call`) and streams the AI briefing directly in the browser via `retell-client-js-sdk` — **no phone number or PSTN carrier required**.

* **Protected Flows**: Never triggers for `low`, `medium`, `sales`, `general`, or duplicate inquiries. Failures or missing Retell credentials never block Supabase, n8n, Monday.com, or Gmail, and a readable fallback briefing is always available on the dashboard.
* **Environment Variables**:
  ```env
  RETELL_API_KEY=your_retell_api_key
  RETELL_AGENT_ID=agent_7615e6ae93ff886ba44559c012
  ```
* **Database Tracking (Optional Non-Destructive Migration)**: Run [`migrations/002_retell_call_logs.sql`](migrations/002_retell_call_logs.sql) in Supabase SQL Editor to persist `call_status`, `retell_call_id`, and `issue_summary` with a `UNIQUE (inquiry_id)` guard.
* **Retell Agent Dynamic Variables**: Configure `agent_7615e6ae93ff886ba44559c012` to reference `{{priority}}`, `{{customer_name}}`, `{{issue_summary}}`, and `{{ticket_id}}`.
