import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("SUPABASE_URL", "https://mock.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "mock-secret-key")
os.environ.setdefault("OPENROUTER_API_KEY", "mock-openrouter-key")

from fastapi.testclient import TestClient

mock_supabase = MagicMock()
mock_openai = MagicMock()

with patch("supabase.create_client", return_value=mock_supabase), \
     patch("openai.AsyncOpenAI", return_value=mock_openai):
    from backend import analytics
    from backend.main import app


SAMPLE_ROWS = [
    # 1. Sales demo request (PKT: 2026-11-30 10:00)
    {
        "id": 1,
        "email": "alice@acme.com",
        "message": "I want a demo of AI Voice Agent",
        "inquiry_type": "sales",
        "priority": "medium",
        "customer_intent": "wants_product_demo",
        "product": "AI Voice Agent",
        "requires_human": False,
        "status": "received",
        "created_at": "2026-11-30T05:00:00+00:00",
    },
    # 2. Exact duplicate of #1 (should be excluded)
    {
        "id": 2,
        "email": " ALICE@acme.com ",
        "message": "I want a demo   of AI Voice Agent",
        "inquiry_type": "sales",
        "priority": "medium",
        "customer_intent": "wants_product_demo",
        "product": "AI Voice Agent",
        "requires_human": False,
        "status": "received",
        "created_at": "2026-11-30T05:05:00+00:00",
    },
    # 3. Sales pricing inquiry
    {
        "id": 3,
        "email": "bob@beta.io",
        "message": "What is the pricing for AI Chatbot?",
        "inquiry_type": "sales",
        "priority": "medium",
        "customer_intent": "inquires_about_pricing",
        "product": "AI Chatbot",
        "requires_human": False,
        "status": "received",
        "created_at": "2026-11-29T12:00:00+00:00",
    },
    # 4. Urgent support ticket
    {
        "id": 4,
        "email": "ops@gamma.com",
        "message": "Production chatbot completely down!",
        "inquiry_type": "support",
        "priority": "high",
        "customer_intent": "reports_system_outage",
        "product": "AI Chatbot",
        "requires_human": True,
        "status": "received",
        "created_at": "2026-11-30T20:00:00+00:00",  # 2026-12-01 01:00 PKT!
    },
    # 5. Normal support ticket (resolved)
    {
        "id": 5,
        "email": "help@delta.org",
        "message": "Minor UI glitch in widget",
        "inquiry_type": "support",
        "priority": "medium",
        "customer_intent": "needs_technical_support",
        "product": None,
        "requires_human": False,
        "status": "resolved",
        "created_at": "2026-11-28T09:00:00+00:00",
    },
    # 6. Row with missing/null fields
    {
        "id": 6,
        "email": None,
        "message": "General hello message",
        "inquiry_type": None,
        "priority": None,
        "customer_intent": None,
        "product": None,
        "requires_human": None,
        "status": None,
        "created_at": "2026-11-27T10:00:00+00:00",
    },
]


class TestAnalyticsEndpoints(unittest.TestCase):
    def setUp(self):
        analytics.set_supabase_client(mock_supabase)
        self.admin_headers = {"X-Admin-Key": "test-admin-secret"}

    def _mock_rows(self, current_rows, previous_rows=None):
        """Helper to mock sequential Supabase execute() calls."""
        if previous_rows is None:
            resp = MagicMock()
            resp.data = current_rows
            (
                mock_supabase.table.return_value
                .select.return_value
                .gte.return_value
                .lte.return_value
                .order.return_value
                .execute.return_value
            ) = resp
        else:
            r1 = MagicMock(data=current_rows)
            r2 = MagicMock(data=previous_rows)
            (
                mock_supabase.table.return_value
                .select.return_value
                .gte.return_value
                .lte.return_value
                .order.return_value
                .execute.side_effect
            ) = [r1, r2]

    def tearDown(self):
        # Reset side_effect between tests
        (
            mock_supabase.table.return_value
            .select.return_value
            .gte.return_value
            .lte.return_value
            .order.return_value
            .execute.side_effect
        ) = None

    def test_unauthorized_when_admin_key_missing_or_wrong(self):
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            self.assertEqual(client.get("/analytics/overview").status_code, 401)
            self.assertEqual(
                client.get("/analytics/overview", headers={"X-Admin-Key": "wrong"}).status_code,
                401,
            )

    def test_fail_closed_when_admin_key_unconfigured(self):
        with patch.dict(os.environ, {"ADMIN_API_KEY": ""}):
            client = TestClient(app)
            resp = client.get("/analytics/overview", headers=self.admin_headers)
            self.assertEqual(resp.status_code, 503)

    def test_overview_metrics_and_duplicate_exclusion(self):
        self._mock_rows(SAMPLE_ROWS, previous_rows=[SAMPLE_ROWS[0], SAMPLE_ROWS[2]])
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            resp = client.get("/analytics/overview?range=7d", headers=self.admin_headers)

        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        # 6 raw rows, 1 duplicate (#2 duplicates #1) -> 5 unique
        self.assertEqual(data["total_inquiries"]["raw_total"], 6)
        self.assertEqual(data["total_inquiries"]["duplicates_excluded"], 1)
        self.assertEqual(data["total_inquiries"]["total_unique"], 5)
        self.assertEqual(data["total_inquiries"]["previous_unique"], 2)
        self.assertEqual(data["total_inquiries"]["change_pct"], 150.0)

        # Sales leads (#1, #3)
        self.assertEqual(data["sales_leads"]["total"], 2)
        self.assertFalse(data["sales_leads"]["scoring_available"])
        self.assertIsNone(data["sales_leads"]["qualified"])

        # Support tickets (#4 high received, #5 medium resolved)
        self.assertEqual(data["support_tickets"]["total"], 2)
        self.assertEqual(data["support_tickets"]["open"], 1)
        self.assertEqual(data["support_tickets"]["pending"], 1)
        self.assertEqual(data["support_tickets"]["resolved"], 1)
        self.assertEqual(data["support_priority"]["urgent_high"], 1)
        self.assertEqual(data["support_priority"]["normal"], 1)

        # Demo requests (#1)
        self.assertEqual(data["demo_requests"]["total"], 1)
        self.assertEqual(data["demo_requests"]["pending"], 1)
        self.assertFalse(data["demo_requests"]["booking_integration_configured"])

        # Conversion rate honestly unavailable when no converted rows exist
        self.assertFalse(data["conversion_rate"]["available"])
        self.assertIsNone(data["conversion_rate"]["rate"])

    def test_conversion_rate_when_converted_exists(self):
        rows = [
            {**SAMPLE_ROWS[0], "status": "converted"},
            SAMPLE_ROWS[2],
        ]
        self._mock_rows(rows, previous_rows=[])
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            resp = client.get("/analytics/overview?range=7d", headers=self.admin_headers)

        self.assertEqual(resp.status_code, 200)
        conv = resp.json()["conversion_rate"]
        self.assertTrue(conv["available"])
        self.assertEqual(conv["converted_leads"], 1)
        self.assertEqual(conv["eligible_leads"], 2)
        self.assertEqual(conv["rate"], 50.0)

    def test_daily_weekly_monthly_trends_and_pkt_timezone(self):
        self._mock_rows(SAMPLE_ROWS)
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            # Custom range covering 2026-11-27 to 2026-12-01 PKT
            r_daily = client.get(
                "/analytics/trends?granularity=daily&range=custom&start_date=2026-11-27&end_date=2026-12-01",
                headers=self.admin_headers,
            )
            self.assertEqual(r_daily.status_code, 200)
            series = {item["period"]: item for item in r_daily.json()["series"]}
            # Row #4 is 2026-11-30T20:00:00Z = 2026-12-01 01:00 PKT!
            self.assertEqual(series["2026-12-01"]["support"], 1)
            self.assertEqual(series["2026-11-30"]["sales"], 1)

            r_weekly = client.get(
                "/analytics/trends?granularity=weekly&range=custom&start_date=2026-11-27&end_date=2026-12-01",
                headers=self.admin_headers,
            )
            self.assertEqual(r_weekly.status_code, 200)
            self.assertGreaterEqual(len(r_weekly.json()["series"]), 1)

            r_monthly = client.get(
                "/analytics/trends?granularity=monthly&range=custom&start_date=2026-11-27&end_date=2026-12-01",
                headers=self.admin_headers,
            )
            self.assertEqual(r_monthly.status_code, 200)
            months = {item["period"]: item for item in r_monthly.json()["series"]}
            self.assertIn("2026-11", months)
            self.assertIn("2026-12", months)

    def test_distribution_and_demo_requests_endpoints(self):
        self._mock_rows(SAMPLE_ROWS)
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            r_dist = client.get("/analytics/distribution?range=30d", headers=self.admin_headers)
            self.assertEqual(r_dist.status_code, 200)
            dist = r_dist.json()
            self.assertEqual(dist["inquiry_type_distribution"], {"sales": 2, "support": 2, "general": 1})
            self.assertEqual(dist["support_priority_distribution"]["urgent_high"], 1)
            self.assertEqual(dist["support_priority_distribution"]["normal_medium"], 1)

            r_demo = client.get("/analytics/demo-requests?range=30d", headers=self.admin_headers)
            self.assertEqual(r_demo.status_code, 200)
            demo = r_demo.json()
            self.assertEqual(demo["total"], 1)
            self.assertEqual(demo["by_product"]["AI Voice Agent"], 1)

    def test_empty_database(self):
        self._mock_rows([], previous_rows=[])
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            resp = client.get("/analytics/overview?range=today", headers=self.admin_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total_inquiries"]["total_unique"], 0)
        self.assertEqual(data["total_inquiries"]["change_pct"], 0.0)
        self.assertEqual(data["support_tickets"]["total"], 0)
        self.assertEqual(data["demo_requests"]["total"], 0)

    def test_invalid_date_ranges(self):
        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            self.assertEqual(
                client.get(
                    "/analytics/overview?range=custom&start_date=2026-12-10&end_date=2026-12-01",
                    headers=self.admin_headers,
                ).status_code,
                400,
            )
            self.assertEqual(
                client.get(
                    "/analytics/overview?range=custom&start_date=bad-date&end_date=2026-12-01",
                    headers=self.admin_headers,
                ).status_code,
                400,
            )

    def test_database_failure_returns_503(self):
        (
            mock_supabase.table.return_value
            .select.return_value
            .gte.return_value
            .lte.return_value
            .order.return_value
            .execute.side_effect
        ) = RuntimeError("Supabase connection lost")

        with patch.dict(os.environ, {"ADMIN_API_KEY": "test-admin-secret"}):
            client = TestClient(app)
            resp = client.get("/analytics/overview?range=7d", headers=self.admin_headers)
        self.assertEqual(resp.status_code, 503)


if __name__ == "__main__":
    unittest.main()
