import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("SUPABASE_URL", "https://mock.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "mock-secret-key")
os.environ.setdefault("OPENROUTER_API_KEY", "mock-openrouter-key")
os.environ.setdefault("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/test")

from fastapi.testclient import TestClient

mock_supabase = MagicMock()
mock_openai = MagicMock()

with patch("supabase.create_client", return_value=mock_supabase), \
     patch("openai.AsyncOpenAI", return_value=mock_openai):
    from backend import analytics, main, retell_notifier
    from backend.main import app


ADMIN_ENV = {
    "ADMIN_API_KEY": "test-admin-secret",
    "RETELL_API_KEY": "key_mock_retell_secret",
    "RETELL_AGENT_ID": "agent_7615e6ae93ff886ba44559c012",
}


class TestRetellWebCallAlerts(unittest.TestCase):
    def setUp(self):
        retell_notifier.reset_in_memory_guard()
        analytics.set_supabase_client(mock_supabase)
        main.supabase = mock_supabase
        self.admin_headers = {"X-Admin-Key": "test-admin-secret"}
        mock_supabase.table.return_value.upsert.return_value.execute.return_value = MagicMock(data=[])
        mock_supabase.table.return_value.select.return_value.in_.return_value.execute.return_value = MagicMock(data=[])

    def _mock_inquiry_pipeline(self, inquiry_id: int, inquiry_type: str, priority: str, intent: str, message: str, requires_human: bool):
        mock_choice = MagicMock()
        mock_choice.message.content = (
            f'{{"inquiry_type": "{inquiry_type}", "priority": "{priority}", '
            f'"customer_intent": "{intent}", "product": "AI Voice Agent", '
            f'"requires_human": {"true" if requires_human else "false"}}}'
        )
        main.client.chat.completions.create = AsyncMock(return_value=MagicMock(choices=[mock_choice]))

        saved_row = {
            "id": inquiry_id,
            "customer_name": "John",
            "email": "john@company.com",
            "message": message,
            "inquiry_type": inquiry_type,
            "priority": priority,
            "customer_intent": intent,
            "product": "AI Voice Agent",
            "requires_human": requires_human,
            "status": "received",
            "created_at": "2026-12-01T10:00:00+00:00",
        }
        main.supabase.table.return_value.insert.return_value.execute.return_value = MagicMock(data=[saved_row])
        return saved_row

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_A_high_priority_support_creates_alert_and_web_call(self, _mock_dup):
        saved = self._mock_inquiry_pipeline(
            125, "support", "high", "reports_system_outage",
            "The production AI voice agent is completely down!", True,
        )

        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            client = TestClient(app)
            r = client.post("/inquiry", json={
                "customer_name": "John",
                "email": "john@company.com",
                "message": "The production AI voice agent is completely down!",
            })

        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["retell_notification"]["alert_created"])
        self.assertEqual(body["retell_notification"]["status"], "pending")
        # Ensure NO Retell API call was placed automatically on /inquiry
        retell_auto_calls = [c for c in mock_post.call_args_list if "retellai.com" in c.args[0]]
        self.assertEqual(len(retell_auto_calls), 0)

        # Verify GET /analytics/urgent-alerts returns this alert
        (
            mock_supabase.table.return_value
            .select.return_value
            .gte.return_value
            .lte.return_value
            .order.return_value
            .execute.return_value
        ) = MagicMock(data=[saved])

        with patch.dict(os.environ, ADMIN_ENV):
            r_alerts = client.get("/analytics/urgent-alerts?range=7d", headers=self.admin_headers)
        self.assertEqual(r_alerts.status_code, 200)
        alerts = r_alerts.json()["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["ticket_id"], 125)
        self.assertEqual(alerts[0]["priority"], "HIGH")

        # Verify POST /analytics/urgent-alerts/125/web-call creates Web Call session
        (
            mock_supabase.table.return_value
            .select.return_value
            .eq.return_value
            .limit.return_value
            .execute.return_value
        ) = MagicMock(data=[saved])

        async def fake_web_call(url, json=None, headers=None, timeout=None):
            self.assertEqual(url, "https://api.retellai.com/v2/create-web-call")
            self.assertEqual(json["agent_id"], "agent_7615e6ae93ff886ba44559c012")
            self.assertEqual(json["retell_llm_dynamic_variables"]["ticket_id"], "125")
            self.assertEqual(json["retell_llm_dynamic_variables"]["customer_name"], "John")
            resp = MagicMock(status_code=201, content=b'{"access_token":"tok_123","call_id":"wc_125"}')
            resp.json.return_value = {"access_token": "tok_123", "call_id": "wc_125"}
            return resp

        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", side_effect=fake_web_call):
            r_wc = client.post("/analytics/urgent-alerts/125/web-call", headers=self.admin_headers)
        self.assertEqual(r_wc.status_code, 200)
        wc_data = r_wc.json()
        self.assertEqual(wc_data["access_token"], "tok_123")
        self.assertEqual(wc_data["call_id"], "wc_125")
        self.assertNotIn("key_mock_retell_secret", str(wc_data))

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_B_critical_priority_support_creates_alert(self, _mock_dup):
        self._mock_inquiry_pipeline(
            126, "support", "critical", "reports_system_outage",
            "CRITICAL production failure!", True,
        )
        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            client = TestClient(app)
            r = client.post("/inquiry", json={
                "customer_name": "John",
                "email": "john@company.com",
                "message": "CRITICAL production failure!",
            })
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["retell_notification"]["alert_created"])

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_C_low_priority_no_retell_alert(self, _mock_dup):
        self._mock_inquiry_pipeline(127, "support", "low", "general_inquiry", "Font question", False)
        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            r = TestClient(app).post("/inquiry", json={
                "customer_name": "Ali", "email": "ali@corp.com", "message": "Font question",
            })
        self.assertFalse(r.json()["retell_notification"]["alert_created"])

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_D_medium_priority_no_retell_alert(self, _mock_dup):
        self._mock_inquiry_pipeline(128, "support", "medium", "needs_technical_support", "Bot is slow", False)
        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            r = TestClient(app).post("/inquiry", json={
                "customer_name": "Sara", "email": "sara@corp.com", "message": "Bot is slow",
            })
        self.assertFalse(r.json()["retell_notification"]["alert_created"])

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_E_sales_inquiry_unchanged_no_alert(self, _mock_dup):
        self._mock_inquiry_pipeline(129, "sales", "high", "wants_product_demo", "Buy 50 licenses", False)
        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            r = TestClient(app).post("/inquiry", json={
                "customer_name": "Buyer", "email": "buyer@corp.com", "message": "Buy 50 licenses",
            })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["customer_inquiry"]["inquiry_type"], "sales")
        self.assertFalse(r.json()["retell_notification"]["alert_created"])

    def test_F_duplicate_inquiry_no_duplicate_alert_or_active_session(self):
        with patch("backend.main.find_recent_duplicate", return_value={"id": 125, "inquiry_type": "support", "priority": "high"}), \
             patch.dict(os.environ, ADMIN_ENV):
            r = TestClient(app).post("/inquiry", json={
                "customer_name": "John",
                "email": "john@company.com",
                "message": "The production AI voice agent is completely down!",
            })
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["duplicate_detected"])

        # Also test duplicate registration directly
        import asyncio
        rec = {"id": 500, "inquiry_type": "support", "priority": "high", "message": "Outage"}
        first = asyncio.run(retell_notifier.register_urgent_alert(rec))
        second = asyncio.run(retell_notifier.register_urgent_alert(rec))
        self.assertTrue(first["alert_created"])
        self.assertFalse(second["alert_created"])
        self.assertEqual(second["status"], "already_exists")

    @patch("backend.main.find_recent_duplicate", return_value=None)
    def test_G_retell_api_failure_keeps_support_workflow_working(self, _mock_dup):
        saved = self._mock_inquiry_pipeline(130, "support", "high", "reports_system_outage", "Server down!", True)
        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = MagicMock(status_code=200)
            client = TestClient(app)
            r = client.post("/inquiry", json={
                "customer_name": "John", "email": "john@company.com", "message": "Server down!",
            })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["webhook_status"], "sent")

        # Now simulate Retell /v2/create-web-call failure (500)
        (
            mock_supabase.table.return_value
            .select.return_value
            .eq.return_value
            .limit.return_value
            .execute.return_value
        ) = MagicMock(data=[saved])

        with patch.dict(os.environ, ADMIN_ENV), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_wc:
            mock_wc.return_value = MagicMock(status_code=500, content=b"error")
            r_wc = client.post("/analytics/urgent-alerts/130/web-call", headers=self.admin_headers)
        self.assertEqual(r_wc.status_code, 502)

    def test_H_unauthorized_admin_endpoint_rejected(self):
        with patch.dict(os.environ, ADMIN_ENV):
            client = TestClient(app)
            self.assertEqual(client.get("/analytics/urgent-alerts").status_code, 401)
            self.assertEqual(client.post("/analytics/urgent-alerts/125/web-call").status_code, 401)
            self.assertEqual(
                client.post("/analytics/urgent-alerts/125/web-call", headers={"X-Admin-Key": "wrong"}).status_code,
                401,
            )

    def test_I_missing_dynamic_variables_skipped_gracefully(self):
        record = {
            "id": None,
            "customer_name": "Unknown",
            "message": "Production outage",
            "priority": "critical",
        }
        vars_dict = retell_notifier.build_web_call_dynamic_variables(record)
        self.assertEqual(vars_dict["priority"], "CRITICAL")
        self.assertEqual(vars_dict["issue_summary"], "Production outage")
        self.assertNotIn("customer_name", vars_dict)
        self.assertNotIn("ticket_id", vars_dict)
        fallback = retell_notifier.build_fallback_alert_text(record)
        self.assertIn("CRITICAL", fallback)
        self.assertNotIn("Unknown", fallback)


if __name__ == "__main__":
    unittest.main()
