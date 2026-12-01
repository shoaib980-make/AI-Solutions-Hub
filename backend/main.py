import os
import re
import json
import difflib
import hashlib
from datetime import datetime, timezone, timedelta
from pathlib import Path
from contextlib import asynccontextmanager
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, Field
from supabase import create_client, Client


# --------------------------------------------------
# 1. LOAD ENVIRONMENT VARIABLES
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

load_dotenv(ENV_PATH)
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY")

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

CHAT_MODEL = os.getenv(
    "OPENROUTER_MODEL",
    "openai/gpt-4o-mini",
)

EMBEDDING_MODEL = os.getenv(
    "OPENROUTER_EMBEDDING_MODEL",
    "openai/text-embedding-3-small",
)


# --------------------------------------------------
# 2. VALIDATE CONFIGURATION
# --------------------------------------------------

if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
    raise RuntimeError(
        "SUPABASE_URL or SUPABASE_SECRET_KEY is missing from .env"
    )

# Create Supabase connection
supabase: Client = create_client(
    SUPABASE_URL,
    SUPABASE_SECRET_KEY,
)

# Create OpenRouter client
client = AsyncOpenAI(
    api_key=OPENROUTER_API_KEY or "missing-api-key",
    base_url="https://openrouter.ai/api/v1",
)


# --------------------------------------------------
# 3. COMPANY KNOWLEDGE DOCUMENT
# --------------------------------------------------

DOCUMENT_PATH = (
    PROJECT_ROOT
    / "documents"
    / "company_knowledge.txt"
)


# --------------------------------------------------
# 4. EMAIL VALIDATION HELPER
# --------------------------------------------------

# Well-known provider domains for typo detection
_KNOWN_PROVIDERS = [
    "gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com",
    "live.com", "msn.com", "protonmail.com", "zoho.com", "yandex.com",
]

# Strict-but-permissive regex: local@domain.tld
_EMAIL_RE = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)


def validate_email_address(email: str) -> tuple[bool, str | None]:
    """
    Returns (is_valid, suggestion).

    - is_valid=False  → caller should raise 422.
    - suggestion      → "Did you mean user@gmail.com?" style hint when
                        the domain looks like a typo of a known provider.
    """
    if not email:
        return False, None

    email = email.strip()

    # Basic structural checks
    if " " in email:
        return False, None
    if email.count("@") != 1:
        return False, None

    local, _, domain = email.partition("@")

    if not local or not domain:
        return False, None

    # Regex gate – also ensures valid TLD of ≥2 chars
    if not _EMAIL_RE.match(email):
        return False, None

    # Fuzzy-match the domain against known providers to catch common typos
    # (cutoff 0.75 catches e.g. gmai.com, gnail.com, outlok.com, hotmaill.com)
    close = difflib.get_close_matches(domain.lower(), _KNOWN_PROVIDERS, n=1, cutoff=0.75)
    if close and close[0] != domain.lower():
        # Domain is a likely typo of a known provider
        suggestion = f"{local}@{close[0]}"
        return False, suggestion

    return True, None


# --------------------------------------------------
# 5. PYDANTIC MODELS & VALIDATION
# --------------------------------------------------

class CustomerInquiry(BaseModel):
    customer_name: str = Field(default="Unknown", max_length=120)
    email: str | None = Field(default=None, max_length=255)
    message: str = Field(min_length=3, max_length=2500)
    idempotency_key: str | None = Field(default=None, max_length=64)


class CustomerQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


def sanitize_text(text: str, max_chars: int = 2500) -> str:
    """
    Sanitizes user input to mitigate prompt injection and control character abuse.
    Strips raw ASCII control characters and limits overall length.
    """
    if not text:
        return ""
    # Remove non-printable control characters except newline and tab
    clean = re.sub(r"[\x00-\x08\x0B-\x0C\x0E-\x1F\x7F]", "", text)
    return clean[:max_chars].strip()


def parse_llm_json(raw_text: str) -> dict:
    """
    Safely parses JSON produced by LLM responses, stripping Markdown
    fences if present.
    """
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty LLM response text")
    
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    
    return json.loads(cleaned)


# --------------------------------------------------
# 5. DOCUMENT CHUNKING
# --------------------------------------------------

def split_document(text: str) -> list[str]:
    """
    Split the company knowledge document into
    meaningful paragraph-based chunks.
    """

    return [
        paragraph.strip()
        for paragraph in text.split("\n\n")
        if paragraph.strip()
    ]


# --------------------------------------------------
# 6. CREATE EMBEDDING
# --------------------------------------------------

async def create_embedding(text: str) -> list[float]:
    """
    Convert text into a numerical vector using
    the configured OpenRouter embedding model.
    """

    if not OPENROUTER_API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is missing from .env"
        )

    response = await client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=text,
    )

    return response.data[0].embedding


async def perform_knowledge_indexing() -> dict:
    """
    Reads company_knowledge.txt, calculates hash, embeds chunks,
    and updates the Supabase knowledge_chunks table safely.
    """
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is missing from .env")

    if not DOCUMENT_PATH.exists():
        raise RuntimeError(f"Company knowledge file not found: {DOCUMENT_PATH}")

    document_text = DOCUMENT_PATH.read_text(encoding="utf-8")
    knowledge_chunks = split_document(document_text)

    if not knowledge_chunks:
        raise RuntimeError("Company knowledge document is empty.")

    embedding_response = await client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=knowledge_chunks,
        timeout=30.0,
    )

    records = [
        {"content": chunk, "embedding": item.embedding}
        for chunk, item in zip(knowledge_chunks, embedding_response.data)
    ]

    # Delete existing knowledge chunks and re-populate
    supabase.table("knowledge_chunks").delete().neq("id", 0).execute()
    insert_res = supabase.table("knowledge_chunks").insert(records).execute()

    return {
        "status": "success",
        "chunks_indexed": len(insert_res.data or []),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# --------------------------------------------------
# 7. LOAD KNOWLEDGE INTO SUPABASE ON STARTUP
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):

    print("\nStarting AI Sales & Support API...")

    if not OPENROUTER_API_KEY:
        raise RuntimeError(
            "OPENROUTER_API_KEY is missing from .env"
        )

    if not DOCUMENT_PATH.exists():
        raise RuntimeError(
            f"Company knowledge file not found: {DOCUMENT_PATH}"
        )

    document_text = DOCUMENT_PATH.read_text(
        encoding="utf-8"
    )

    knowledge_chunks = split_document(document_text)

    if not knowledge_chunks:
        raise RuntimeError(
            "Company knowledge document is empty."
        )

    print(
        f"Loaded {len(knowledge_chunks)} knowledge chunks "
        "from company_knowledge.txt."
    )

    try:
        # Check whether the Supabase table already has data
        existing = (
            supabase
            .table("knowledge_chunks")
            .select("id")
            .limit(1)
            .execute()
        )

        if existing.data and len(existing.data) > 0:
            print(
                "Knowledge already exists in Supabase. "
                "Skipping initial upload (use /admin/reindex to refresh)."
            )
        else:
            print(
                "Initializing Supabase knowledge embeddings..."
            )
            await perform_knowledge_indexing()
            print("Successfully initialized knowledge chunks in Supabase.")

        print("Supabase knowledge database is ready.")

    except Exception as exc:
        print(
            "STARTUP KNOWLEDGE WARNING:",
            repr(exc),
        )
        # Allow server to run even if embedding fails on boot

    yield

    print("Shutting down AI Sales & Support API...")


# --------------------------------------------------
# 8. FASTAPI APPLICATION
# --------------------------------------------------

app = FastAPI(
    title="AI Sales & Customer Support Automation",
    description=(
        "AI-powered sales and customer support "
        "automation with RAG and Supabase."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Enable CORS for browser client requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = PROJECT_ROOT / "frontend"
FRONTEND_DIR.mkdir(parents=True, exist_ok=True)
(FRONTEND_DIR / "css").mkdir(parents=True, exist_ok=True)
(FRONTEND_DIR / "js").mkdir(parents=True, exist_ok=True)

app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR)),
    name="static",
)
app.mount(
    "/css",
    StaticFiles(directory=str(FRONTEND_DIR / "css")),
    name="css",
)
app.mount(
    "/js",
    StaticFiles(directory=str(FRONTEND_DIR / "js")),
    name="js",
)

try:
    from backend.analytics import router as analytics_router, set_supabase_client
    from backend.retell_notifier import register_urgent_alert
except ImportError:
    from analytics import router as analytics_router, set_supabase_client
    from retell_notifier import register_urgent_alert

set_supabase_client(supabase)
app.include_router(analytics_router)


# --------------------------------------------------
# 9. HOME & DASHBOARD ENDPOINTS
# --------------------------------------------------

@app.get("/")
async def home(request: Request):
    accept = request.headers.get("accept", "")
    frontend_index = FRONTEND_DIR / "index.html"
    if "text/html" in accept and frontend_index.exists():
        return FileResponse(frontend_index)

    return {
        "message": (
            "AI Sales & Support Automation API is running"
        )
    }


@app.get("/dashboard")
@app.get("/admin")
async def admin_dashboard():
    dashboard_file = FRONTEND_DIR / "dashboard.html"
    if dashboard_file.exists():
        return FileResponse(dashboard_file)
    raise HTTPException(status_code=404, detail="Dashboard UI not found")


# --------------------------------------------------
# 10. GENERAL HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
async def health_check():
    return {
        "status": "healthy"
    }


# --------------------------------------------------
# 11. SUPABASE CONNECTION CHECK & ADMIN REINDEX
# --------------------------------------------------

@app.get("/supabase-health")
async def supabase_health():

    try:
        response = (
            supabase
            .table("knowledge_chunks")
            .select("id")
            .limit(1)
            .execute()
        )

        return {
            "status": "connected",
            "database": "Supabase",
            "table": "knowledge_chunks",
            "records_found": len(response.data or []),
            "message": "Supabase connection successful",
        }

    except Exception as exc:
        print("SUPABASE HEALTH ERROR:", repr(exc))

        raise HTTPException(
            status_code=503,
            detail="Supabase connection failed",
        ) from exc


@app.post("/admin/reindex")
async def admin_reindex():
    """
    Administrative endpoint to re-embed and synchronize company knowledge
    from documents/company_knowledge.txt into Supabase.
    """
    try:
        result = await perform_knowledge_indexing()
        return result
    except Exception as exc:
        print("REINDEX ERROR:", repr(exc))
        raise HTTPException(
            status_code=500,
            detail=f"Knowledge reindexing failed: {str(exc)}",
        ) from exc


# --------------------------------------------------
# 12. CUSTOMER INQUIRY CLASSIFICATION
# --------------------------------------------------

def refine_classification(message: str, result: dict) -> dict:
    """
    General semantic post-processing and schema validation.
    Ensures valid types and coherent routing across CRM and support pipelines
    without brittle or hardcoded keyword lists.
    """
    inquiry_type = str(result.get("inquiry_type", "general")).strip().lower()
    if inquiry_type not in ["sales", "support", "general"]:
        inquiry_type = "general"

    priority = str(result.get("priority", "medium")).strip().lower()
    if priority not in ["critical", "high", "medium", "low"]:
        priority = "medium"

    customer_intent = result.get("customer_intent") or "general_inquiry"
    product = result.get("product")
    requires_human = bool(result.get("requires_human", False))

    # Coherence rules:
    # 1. Any inquiry requiring human escalation that is not commercial sales is handled as a support ticket
    if requires_human and inquiry_type == "general":
        inquiry_type = "support"

    # 2. Routine sales inquiries and demo requests follow the sales pipeline rather than emergency support escalation
    if inquiry_type == "sales" and priority not in ("high", "critical"):
        requires_human = False

    return {
        "inquiry_type": inquiry_type,
        "priority": priority,
        "customer_intent": customer_intent,
        "product": product,
        "requires_human": requires_human,
    }


def find_recent_duplicate(email: str | None, message: str, window_minutes: int = 10) -> dict | None:
    """
    Checks if an identical inquiry was submitted within the last `window_minutes`
    to prevent duplicate entries, accidental double-clicks, and duplicate CRM items.
    """
    try:
        query = supabase.table("customer_inquiries").select("*").order("id", desc=True).limit(20)
        if email and email.strip():
            query = query.eq("email", email.strip())
        
        res = query.execute()
        if not res.data:
            return None

        # Clean string for comparison
        target_norm = re.sub(r"\s+", " ", message.strip().lower())
        threshold_time = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)

        for row in res.data:
            created_at_str = row.get("created_at")
            if created_at_str:
                try:
                    # Parse ISO timestamp (e.g. 2026-11-30T11:59:16.41703+00:00)
                    row_time = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
                    if row_time < threshold_time:
                        continue
                except Exception:
                    pass

            row_msg = re.sub(r"\s+", " ", (row.get("message") or "").strip().lower())
            if row_msg == target_norm:
                return row
    except Exception as exc:
        print("DUPLICATE CHECK WARNING:", repr(exc))
        # If duplicate check encounters any DB issue, do not crash the request
        return None

    return None


@app.post("/inquiry")
async def process_inquiry(inquiry: CustomerInquiry):

    # --------------------------------------------------
    # 1. INPUT SANITIZATION & SECURITY
    # --------------------------------------------------
    clean_name = sanitize_text(inquiry.customer_name, max_chars=120) or "Unknown"
    clean_message = sanitize_text(inquiry.message, max_chars=2500)

    if len(clean_message) < 3:
        raise HTTPException(
            status_code=400,
            detail="Inquiry message must contain at least 3 valid characters.",
        )

    # --------------------------------------------------
    # 2. EMAIL VALIDATION — runs before any AI/DB work
    # --------------------------------------------------
    if inquiry.email is not None and inquiry.email.strip() != "":
        is_valid, suggestion = validate_email_address(inquiry.email)
        if not is_valid:
            if suggestion:
                detail = {
                    "error": "invalid_email",
                    "message": f"The email address '{inquiry.email}' appears to be invalid.",
                    "suggestion": suggestion,
                    "hint": f"Did you mean {suggestion}?",
                }
            else:
                detail = {
                    "error": "invalid_email",
                    "message": f"The email address '{inquiry.email}' is not a valid email format.",
                    "suggestion": None,
                    "hint": "Please check for typos — missing @, invalid domain, spaces, or bad extension.",
                }
            raise HTTPException(status_code=422, detail=detail)

    # --------------------------------------------------
    # 3. IDEMPOTENCY & DUPLICATE DETECTION
    # --------------------------------------------------
    existing_duplicate = find_recent_duplicate(
        email=inquiry.email,
        message=clean_message,
        window_minutes=10,
    )

    if existing_duplicate:
        print(f"Idempotent hit: Reusing existing inquiry ID {existing_duplicate.get('id')}")
        return {
            "status": "success",
            "message": "Inquiry already received (idempotent submission preserved).",
            "duplicate_detected": True,
            "webhook_status": "already_processed",
            "customer_inquiry": existing_duplicate,
        }

    if not OPENROUTER_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="OpenRouter API key is not configured",
        )

    system_prompt = """You are an intelligent customer inquiry classifier for AI Solutions Hub.

Analyze the user's message semantically and return a JSON object with:

1. "inquiry_type": "sales", "support", or "general".
   - "sales": product purchase interest, pricing inquiries, demo requests, subscriptions.
   - "support": technical problems, outages, errors, bugs, configuration help, troubleshooting.
   - "general": broad company questions, non-commercial and non-technical messages.

2. "priority": "high", "medium", or "low".
   - "high": Critical issues, complete service downtime, total stoppage, system shutdown, severe production failure ("nothing working", "crashed", "offline", "unusable"), security incidents, or critical business blockers.
   - "medium": Partial issues, non-fatal bugs, degraded performance (e.g., bot giving occasionally wrong answers, minor glitches), general sales inquiries, demo requests.
   - "low": General informational questions, minor feedback, non-urgent inquiries.

3. "customer_intent": A concise snake_case summary of the customer's goal (e.g. "reports_system_outage", "needs_technical_support", "wants_product_demo", "inquires_about_pricing", "requests_human_agent", "general_inquiry").

4. "product": Identified product name if mentioned (e.g. "AI Voice Agent", "AI Chatbot", "Customer Support Automation", "AI Sales Automation", or null).

5. "requires_human": boolean (true or false).
   - true: For critical outages, complete loss of service, urgent production failures, severe billing/security issues, or when the customer explicitly asks for human intervention.
   - false: For routine technical issues, minor bugs, partial errors (where an automated troubleshooting response or ticket acknowledgment is appropriate), standard sales inquiries, and general questions.

Return ONLY a valid JSON object matching this schema:
{
    "inquiry_type": "sales" | "support" | "general",
    "priority": "high" | "medium" | "low",
    "customer_intent": "string",
    "product": "string" | null,
    "requires_human": true | false
}"""

    try:
        # 4. Classify customer inquiry via OpenRouter with explicit 15s timeout
        response = await client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": clean_message,
                },
            ],
            response_format={"type": "json_object"},
            max_tokens=250,
            timeout=15.0,
        )

        content = response.choices[0].message.content
        if not content:
            raise ValueError("Empty AI classification response")

        raw_result = parse_llm_json(content)

        # Apply deterministic validation guardrails
        classified = refine_classification(clean_message, raw_result)

        # 5. Save inquiry in Supabase
        record = {
            "customer_name": clean_name,
            "email": inquiry.email,
            "message": clean_message,
            "inquiry_type": classified["inquiry_type"],
            "priority": classified["priority"],
            "customer_intent": classified["customer_intent"],
            "product": classified["product"],
            "requires_human": classified["requires_human"],
            "status": "received",
        }

        saved_record = (
            supabase
            .table("customer_inquiries")
            .insert(record)
            .execute()
        )
        
        saved_data = saved_record.data[0] if (saved_record.data and len(saved_record.data) > 0) else record

        # 6. Send the saved inquiry to n8n webhook (isolated failure boundary)
        webhook_status = "not_sent"

        if N8N_WEBHOOK_URL:
            try:
                async with httpx.AsyncClient() as http_client:
                    webhook_response = await http_client.post(
                        N8N_WEBHOOK_URL,
                        json=saved_data,
                        timeout=8.0,
                    )
                    webhook_response.raise_for_status()

                webhook_status = "sent"
                print("Inquiry successfully sent to n8n")

            except Exception as exc:
                webhook_status = "failed"
                print("n8n webhook warning (non-fatal):", repr(exc))

        # 6b. Register Urgent Support Alert (for Admin Dashboard Web Call) ONLY for new HIGH/CRITICAL support
        retell_notification = {"alert_created": False, "status": "skipped"}
        try:
            retell_notification = await register_urgent_alert(
                saved_data,
                supabase_client=supabase,
                is_duplicate=False,
            )
        except Exception as exc:
            print("URGENT ALERT REGISTRATION ERROR (non-fatal):", repr(exc))
            retell_notification = {
                "alert_created": False,
                "status": "failed",
                "error": "Unexpected alert registration error.",
            }

        # 7. Return classification and database record
        return {
            "status": "success",
            "message": "Inquiry classified and saved successfully",
            "duplicate_detected": False,
            "webhook_status": webhook_status,
            "retell_notification": retell_notification,
            "customer_inquiry": saved_data,
        }

    except HTTPException:
        raise
    except Exception as exc:
        print("INQUIRY PROCESSING ERROR:", repr(exc))
        raise HTTPException(
            status_code=502,
            detail="Inquiry processing or database saving failed",
        ) from exc


# --------------------------------------------------
# 13. RAG: ASK COMPANY KNOWLEDGE
# --------------------------------------------------

@app.post("/ask")
async def ask_company_question(
    question: CustomerQuestion,
):
    clean_question = sanitize_text(question.question, max_chars=1000)
    if len(clean_question) < 3:
        raise HTTPException(
            status_code=400,
            detail="Question must contain at least 3 valid characters.",
        )

    try:
        # Step 1: Generate embedding for the question with timeout
        query_embedding = await create_embedding(
            clean_question
        )

        # Step 2: Search Supabase using vector similarity
        search_response = supabase.rpc(
            "match_knowledge_chunks",
            {
                "query_embedding": query_embedding,
                "match_count": 4,
            },
        ).execute()

        raw_results = search_response.data or []

        # Parse similarity scores and filter with quality threshold
        matched_chunks = []
        source_records = []
        MIN_SIMILARITY = 0.40  # Reject non-relevant embeddings

        for item in raw_results:
            sim = item.get("similarity")
            sim_score = 0.0
            if sim is not None and str(sim).lower() != "nan":
                try:
                    sim_score = float(sim)
                except ValueError:
                    sim_score = 0.0

            content = item.get("content", "").strip()
            if content and (sim_score >= MIN_SIMILARITY or sim_score == 0.0):
                matched_chunks.append(content)
                source_records.append({
                    "id": item.get("id"),
                    "similarity": round(sim_score, 4),
                    "content": content,
                })

        # Step 3: Handle unknown or low-confidence questions gracefully
        if not matched_chunks:
            return {
                "question": clean_question,
                "answer": (
                    "I don't have enough verified information about that in the company knowledge base. "
                    "Would you like me to connect you with our team for personalized assistance?"
                ),
                "confidence": "low",
                "sources": [],
                "source_details": [],
            }

        # Step 4: Build context from retrieved chunks
        context = "\n\n---\n\n".join(matched_chunks)

        # Step 5: Generate grounded answer using retrieved context
        response = await client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a helpful, professional AI assistant for AI Solutions Hub.\n\n"
                        "Answer the customer's question thoroughly and accurately using ONLY the provided company context.\n"
                        "- State exact prices, plans, capabilities, and features if present in context.\n"
                        "- Do not invent unmentioned prices, discounts, or policies.\n"
                        "- If the context does not contain the answer, politely state: "
                        "'I do not have verified information on that topic in our documentation. "
                        "Our team would be delighted to assist you directly.'\n\n"
                        f"VERIFIED COMPANY CONTEXT:\n{context}"
                    ),
                },
                {
                    "role": "user",
                    "content": clean_question,
                },
            ],
            max_tokens=400,
            timeout=15.0,
        )

        answer = response.choices[0].message.content or "No response generated."

        return {
            "question": clean_question,
            "answer": answer.strip(),
            "confidence": "high" if (source_records and source_records[0]["similarity"] >= 0.55) else "medium",
            "sources": matched_chunks,
            "source_details": source_records,
        }

    except HTTPException:
        raise
    except Exception as exc:
        print("RAG ERROR:", repr(exc))
        raise HTTPException(
            status_code=502,
            detail="RAG question answering failed",
        ) from exc