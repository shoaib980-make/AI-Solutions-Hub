import unittest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

# Mock environment variables before importing main
import os
os.environ.setdefault("SUPABASE_URL", "https://mock.supabase.co")
os.environ.setdefault("SUPABASE_SECRET_KEY", "mock-secret-key")
os.environ.setdefault("OPENROUTER_API_KEY", "mock-openrouter-key")

from unittest.mock import patch, MagicMock
with patch("supabase.create_client", return_value=MagicMock()), patch("openai.AsyncOpenAI", return_value=MagicMock()):
    from main import validate_email_address, sanitize_text, parse_llm_json, refine_classification


class TestEmailValidation(unittest.TestCase):
    def test_valid_emails(self):
        valid_cases = [
            "sarah@skynet-defense.com",
            "alex@techstartup.io",
            "david@enterprise-corp.com",
            "user@gmail.com",
            "support@ai-solutions.org",
            "partner@company.co.uk",
        ]
        for email in valid_cases:
            valid, suggestion = validate_email_address(email)
            self.assertTrue(valid, f"Expected {email} to be valid")
            self.assertIsNone(suggestion)

    def test_typo_domain_detection(self):
        typo_cases = [
            ("sscn@gmai.com", "sscn@gmail.com"),
            ("kokoi@gmai.com", "kokoi@gmail.com"),
            ("test@outlok.com", "test@outlook.com"),
            ("lead@hotmaill.com", "lead@hotmail.com"),
            ("buyer@yaho.com", "buyer@yahoo.com"),
            ("customer@iclod.com", "customer@icloud.com"),
        ]
        for email, expected_suggestion in typo_cases:
            valid, suggestion = validate_email_address(email)
            self.assertFalse(valid, f"Expected {email} to be flagged as invalid")
            self.assertEqual(suggestion, expected_suggestion)

    def test_malformed_syntax_rejection(self):
        malformed = [
            "missing-at.com",
            "two@@domain.com",
            "space in@email.com",
            "user@",
            "@domain.com",
            "user@domain",
            "user@domain.c",  # TLD < 2 chars
        ]
        for email in malformed:
            valid, suggestion = validate_email_address(email)
            self.assertFalse(valid, f"Expected {email} to be invalid")
            self.assertIsNone(suggestion)


class TestInputSanitization(unittest.TestCase):
    def test_strips_control_characters(self):
        dirty = "Hello\x00World\x07!\x1b[31mRed"
        clean = sanitize_text(dirty)
        self.assertNotIn("\x00", clean)
        self.assertNotIn("\x07", clean)
        self.assertNotIn("\x1b", clean)
        self.assertIn("HelloWorld", clean)

    def test_length_capping(self):
        long_text = "a" * 3000
        clean = sanitize_text(long_text, max_chars=2500)
        self.assertEqual(len(clean), 2500)


class TestLLMJsonParser(unittest.TestCase):
    def test_parse_plain_json(self):
        raw = '{"inquiry_type": "sales", "priority": "medium"}'
        parsed = parse_llm_json(raw)
        self.assertEqual(parsed["inquiry_type"], "sales")

    def test_parse_markdown_fenced_json(self):
        raw = "```json\n{\"inquiry_type\": \"support\", \"priority\": \"high\"}\n```"
        parsed = parse_llm_json(raw)
        self.assertEqual(parsed["inquiry_type"], "support")
        self.assertEqual(parsed["priority"], "high")


class TestClassificationRefinement(unittest.TestCase):
    def test_normal_support_demotes_human_escalation(self):
        raw = {
            "inquiry_type": "support",
            "priority": "medium",
            "customer_intent": "needs_technical_support",
            "product": "AI Chatbot",
            "requires_human": False
        }
        res = refine_classification("My bot is slow", raw)
        self.assertEqual(res["requires_human"], False)
        self.assertEqual(res["priority"], "medium")

    def test_sales_inquiry_avoids_emergency_human_escalation(self):
        raw = {
            "inquiry_type": "sales",
            "priority": "medium",
            "customer_intent": "wants_product_demo",
            "product": "AI Voice Agent",
            "requires_human": True  # mistakenly set
        }
        res = refine_classification("I want to buy your voice agent", raw)
        self.assertEqual(res["requires_human"], False)
        self.assertEqual(res["inquiry_type"], "sales")


if __name__ == "__main__":
    unittest.main()
