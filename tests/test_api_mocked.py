import unittest
import sys
import os
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

os.environ.setdefault("SUPABASE_URL", "https://mock.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "mock-secret-key")
os.environ.setdefault("OPENROUTER_API_KEY", "mock-openrouter-key")
os.environ.setdefault("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/test")

from fastapi.testclient import TestClient

# Mock external services before importing app
mock_supabase = MagicMock()
mock_openai = MagicMock()

with patch("supabase.create_client", return_value=mock_supabase), \
     patch("openai.AsyncOpenAI", return_value=mock_openai):
    import main
    from main import app

client = TestClient(app)


class TestApiEndpoints(unittest.TestCase):
    def test_health_endpoint(self):
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "healthy"})

    def test_supabase_health_endpoint_success(self):
        mock_resp = MagicMock()
        mock_resp.data = [{"id": 1}]
        mock_supabase.table().select().limit().execute.return_value = mock_resp

        resp = client.get("/supabase-health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "connected")

    def test_inquiry_rejects_typo_email(self):
        payload = {
            "customer_name": "Test User",
            "email": "sscn@gmai.com",
            "message": "I would like to test the voice agent."
        }
        resp = client.post("/inquiry", json=payload)
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body["detail"]["error"], "invalid_email")
        self.assertEqual(body["detail"]["suggestion"], "sscn@gmail.com")

    def test_inquiry_rejects_too_short_message(self):
        payload = {
            "customer_name": "Test User",
            "email": "user@gmail.com",
            "message": "hi"
        }
        resp = client.post("/inquiry", json=payload)
        self.assertEqual(resp.status_code, 422)  # Pydantic validation error

    def test_inquiry_idempotency_duplicate_prevention(self):
        # Setup mock to return an existing record on duplicate check
        with patch("main.find_recent_duplicate") as mock_find_dup:
            mock_find_dup.return_value = {
                "id": 999,
                "customer_name": "Sarah Connor",
                "email": "sarah@skynet.com",
                "message": "I am interested in purchasing your AI Voice Agent.",
                "inquiry_type": "sales",
                "priority": "medium",
                "customer_intent": "wants_product_demo",
                "product": "AI Voice Agent",
                "requires_human": False,
                "status": "received"
            }

            payload = {
                "customer_name": "Sarah Connor",
                "email": "sarah@skynet.com",
                "message": "I am interested in purchasing your AI Voice Agent."
            }
            resp = client.post("/inquiry", json=payload)
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertTrue(data["duplicate_detected"])
            self.assertEqual(data["webhook_status"], "already_processed")
            self.assertEqual(data["customer_inquiry"]["id"], 999)

    @patch("main.find_recent_duplicate", return_value=None)
    def test_inquiry_full_sales_success_mocked(self, mock_dup):
        # Mock OpenRouter chat completion
        mock_choice = MagicMock()
        mock_choice.message.content = (
            '{"inquiry_type": "sales", "priority": "medium", '
            '"customer_intent": "wants_product_demo", "product": "AI Voice Agent", '
            '"requires_human": false}'
        )
        mock_completion = MagicMock()
        mock_completion.choices = [mock_choice]
        main.client.chat.completions.create = AsyncMock(return_value=mock_completion)

        # Mock Supabase insert
        mock_insert = MagicMock()
        mock_insert.data = [{
            "id": 101,
            "customer_name": "Sarah Connor",
            "email": "sarah@skynet.com",
            "message": "I want to buy your voice agent",
            "inquiry_type": "sales",
            "priority": "medium",
            "customer_intent": "wants_product_demo",
            "product": "AI Voice Agent",
            "requires_human": False,
            "status": "received"
        }]
        main.supabase.table().insert().execute.return_value = mock_insert

        # Mock n8n webhook HTTP call
        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post_resp = MagicMock()
            mock_post_resp.raise_for_status = MagicMock()
            mock_post.return_value = mock_post_resp

            payload = {
                "customer_name": "Sarah Connor",
                "email": "sarah@skynet.com",
                "message": "I want to buy your voice agent"
            }
            resp = client.post("/inquiry", json=payload)
            self.assertEqual(resp.status_code, 200)
            res_data = resp.json()
            self.assertEqual(res_data["status"], "success")
            self.assertEqual(res_data["webhook_status"], "sent")
            self.assertEqual(res_data["customer_inquiry"]["inquiry_type"], "sales")
            self.assertEqual(res_data["customer_inquiry"]["requires_human"], False)

    def test_ask_rag_unknown_answer_fallback(self):
        # When embedding is returned but no matching chunks meet threshold
        main.client.embeddings.create = AsyncMock(return_value=MagicMock(data=[MagicMock(embedding=[0.1]*1536)]))
        main.supabase.rpc().execute.return_value = MagicMock(data=[])

        payload = {"question": "What is the capital of Mars?"}
        resp = client.post("/ask", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["confidence"], "low")
        self.assertIn("I don't have enough verified information", data["answer"])


if __name__ == "__main__":
    unittest.main()
