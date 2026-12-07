import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from app.api import briefing as api
from app.services import email_service as email


class EmailDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(api.router)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.result = dict(market_data=[], news_data=[], macro_analysis="macro", sector_analysis="sector", interest_analysis="interest", final_summary="summary")
        self.saved = SimpleNamespace(id=7, created_at=datetime(2026, 12, 8))

    def test_no_body_keeps_existing_response(self):
        with patch.object(api, "generate_briefing_result", return_value=self.result), patch.object(api, "save_briefing", return_value=self.saved), patch.object(api, "send_briefing_email") as send:
            response = self.client.post("/briefings/run")
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("email_delivery", response.json())
        send.assert_not_called()

    def test_recipient_sent_after_save(self):
        events = []
        def save(result):
            events.append("save")
            self.assertNotIn("recipient_email", result)
            return self.saved
        def send(**kwargs):
            events.append("send")
            self.assertEqual(kwargs["recipient_email"], "user@example.com")
            self.assertIn("summary", kwargs["body"])
            self.assertIn("7", kwargs["body"])
        with patch.object(api, "generate_briefing_result", return_value=self.result), patch.object(api, "save_briefing", side_effect=save), patch.object(api, "send_briefing_email", side_effect=send):
            response = self.client.post("/briefings/run", json={"recipient_email": "user@example.com"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(events, ["save", "send"])
        self.assertEqual(response.json()["email_delivery"], "submitted")
        self.assertNotIn("user@example.com", response.text)

    def test_invalid_recipients_block_generation(self):
        with patch.object(api, "generate_briefing_result") as generate, patch.object(api, "send_briefing_email") as send:
            for address in ("", "a@b", "a..b@example.com", "a@example.com,b@example.com", "a@example.com\r\nBcc: x@example.com", "a@-example.com", "한글@example.com"):
                with self.subTest(address=address):
                    self.assertEqual(self.client.post("/briefings/run", json={"recipient_email": address}).status_code, 400)
            self.assertEqual(self.client.post("/briefings/run", json={"recipient_email": 123}).status_code, 422)
        generate.assert_not_called()
        send.assert_not_called()

    def test_save_failure_blocks_email(self):
        with patch.object(api, "generate_briefing_result", return_value=self.result), patch.object(api, "save_briefing", side_effect=HTTPException(500)), patch.object(api, "send_briefing_email") as send:
            response = self.client.post("/briefings/run", json={"recipient_email": "user@example.com"})
        self.assertEqual(response.status_code, 500)
        send.assert_not_called()

    def test_mail_failure_keeps_saved_response_without_retry(self):
        with patch.object(api, "generate_briefing_result", return_value=self.result), patch.object(api, "save_briefing", return_value=self.saved) as save, patch.object(api, "send_briefing_email", side_effect=TimeoutError("private-token")) as send:
            response = self.client.post("/briefings/run", json={"recipient_email": "user@example.com"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], 7)
        self.assertEqual(response.json()["email_delivery"], "unconfirmed")
        self.assertNotIn("private-token", response.text)
        send.assert_called_once()
        save.assert_called_once()

    def test_explicit_recipient_differs_from_sender(self):
        with patch.multiple(email, EMAIL_ADDRESS="sender@example.com", EMAIL_APP_PASSWORD="fixture-password"), patch.object(email.smtplib, "SMTP") as smtp:
            email.send_briefing_email("subject", "body", recipient_email="user@example.com")
        server = smtp.return_value.__enter__.return_value
        message = server.send_message.call_args.args[0]
        self.assertEqual(message["From"], "sender@example.com")
        self.assertEqual(message["To"], "user@example.com")
        server.login.assert_called_once_with("sender@example.com", "fixture-password")

    def test_invalid_recipient_no_smtp_connection(self):
        with patch.multiple(email, EMAIL_ADDRESS="sender@example.com", EMAIL_APP_PASSWORD="fixture-password"), patch.object(email.smtplib, "SMTP") as smtp:
            with self.assertRaises(ValueError):
                email.send_briefing_email("subject", "body", recipient_email="x@example.com\nBcc:y@example.com")
        smtp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
