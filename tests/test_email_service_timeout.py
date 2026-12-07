import ssl
import unittest
from unittest.mock import patch

from app.services import email_service as email


class EmailServiceTests(unittest.TestCase):
    def setUp(self):
        credentials = patch.multiple(email, EMAIL_ADDRESS="fixture@example.com", EMAIL_APP_PASSWORD="fixture-password")
        credentials.start()
        self.addCleanup(credentials.stop)

    @patch.object(email.smtplib, "SMTP")
    def test_timeout_tls_and_message(self, smtp):
        server = smtp.return_value.__enter__.return_value
        email.send_briefing_email("테스트", "본문")
        smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=15)
        context = server.starttls.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual([call[0] for call in server.method_calls], ["starttls", "login", "send_message"])
        server.login.assert_called_once_with("fixture@example.com", "fixture-password")
        message = server.send_message.call_args.args[0]
        self.assertEqual(message["Subject"], "테스트")
        self.assertEqual(message["To"], "fixture@example.com")
        self.assertEqual(message.get_payload()[0].get_payload(decode=True).decode("utf-8"), "본문")
        smtp.return_value.__exit__.assert_called_once()

    @patch.object(email.smtplib, "SMTP")
    def test_missing_credentials_no_connection(self, smtp):
        for field in ("EMAIL_ADDRESS", "EMAIL_APP_PASSWORD"):
            with self.subTest(field=field), patch.object(email, field, None), self.assertRaises(ValueError):
                email.send_briefing_email("subject", "body")
        smtp.assert_not_called()

    @patch.object(email.smtplib, "SMTP", side_effect=TimeoutError("offline"))
    def test_connection_timeout_propagated(self, smtp):
        with self.assertRaises(TimeoutError):
            email.send_briefing_email("subject", "body")
        smtp.assert_called_once()

    @patch.object(email.smtplib, "SMTP")
    def test_tls_failure_blocks_login_and_send(self, smtp):
        server = smtp.return_value.__enter__.return_value
        server.starttls.side_effect = ssl.SSLError("certificate failure")
        with self.assertRaises(ssl.SSLError):
            email.send_briefing_email("subject", "body")
        server.login.assert_not_called()
        server.send_message.assert_not_called()
        smtp.return_value.__exit__.assert_called_once()

    @patch.object(email.smtplib, "SMTP")
    def test_send_timeout_no_retry(self, smtp):
        server = smtp.return_value.__enter__.return_value
        server.send_message.side_effect = TimeoutError("uncertain delivery")
        with self.assertRaises(TimeoutError):
            email.send_briefing_email("subject", "body")
        server.send_message.assert_called_once()
        smtp.return_value.__exit__.assert_called_once()
