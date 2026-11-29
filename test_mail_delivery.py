from smtplib import SMTPException
import ssl
import unittest
from unittest.mock import patch

from mail_delivery import smtp_sender
from review import MailUnavailable


class MailTests(unittest.TestCase):
    def setUp(self):
        self.settings = {
            "EC_SMTP_HOST": "smtp.example.com", "EC_SMTP_FROM": "portal@example.com",
            "EC_SMTP_USER": "mailer", "EC_SMTP_PASSWORD": "credencial fictícia",
        }

    def test_tls_delivery_contains_only_the_code_and_only_one_recipient(self):
        with patch("mail_delivery.SMTP_SSL") as smtp:
            client = smtp.return_value.__enter__.return_value
            client.send_message.return_value = {}
            smtp_sender(self.settings)("cliente@example.com", "12345678")
            self.assertEqual(smtp.call_args.args, ("smtp.example.com", 465))
            context = smtp.call_args.kwargs["context"]
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            client.login.assert_called_once_with("mailer", "credencial fictícia")
            message = client.send_message.call_args.args[0]
            self.assertEqual(client.send_message.call_args.kwargs["to_addrs"], ["cliente@example.com"])
            self.assertIn("12345678", message.get_content())
            self.assertNotIn("https://", message.get_content())

    def test_failed_or_refused_delivery_returns_safe_error(self):
        for failure in ("connection", "recipient"):
            with self.subTest(failure=failure), patch("mail_delivery.SMTP_SSL") as smtp:
                if failure == "connection":
                    smtp.side_effect = SMTPException("detalhe do servidor não deve aparecer na tela")
                else:
                    smtp.return_value.__enter__.return_value.send_message.return_value = {"recipient": (550, b"refused")}
                with self.assertRaises(MailUnavailable):
                    smtp_sender(self.settings)("cliente@example.com", "12345678")

    def test_invalid_configuration_fails_before_connecting(self):
        with patch("mail_delivery.SMTP_SSL") as smtp:
            with self.assertRaises(ValueError):
                smtp_sender({"EC_SMTP_HOST": "smtp.example.com"})
            smtp.assert_not_called()
