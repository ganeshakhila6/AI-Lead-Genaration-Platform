import json
import unittest
from unittest.mock import patch

from backend import whatsapp_agent


class WhatsAppAgentTests(unittest.TestCase):
    def setUp(self):
        self.lead = {
            "whatsapp_phone": "+919876543210",
            "whatsapp_opt_in": "true",
            "whatsapp_consent_evidence": "Opt-in form submission",
            "whatsapp_consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }

    def test_public_phone_number_is_not_a_whatsapp_recipient(self):
        lead = {
            **self.lead,
            "whatsapp_phone": "",
            "public_phones": "+919876543210",
        }

        with self.assertRaisesRegex(
            whatsapp_agent.WhatsAppAgentError, "E.164 format"
        ):
            whatsapp_agent.validate_recipient(lead)

    def test_requires_timezone_aware_channel_specific_consent_timestamp(self):
        self.lead["whatsapp_consent_timestamp"] = "2026-01-01T10:00:00"

        with self.assertRaisesRegex(
            whatsapp_agent.WhatsAppAgentError, "must include a timezone"
        ):
            whatsapp_agent.validate_recipient(self.lead)

    def test_rejects_unsubscribed_contact(self):
        self.lead["do_not_contact"] = "true"

        with self.assertRaisesRegex(
            whatsapp_agent.WhatsAppAgentError, "suppressed"
        ):
            whatsapp_agent.validate_recipient(self.lead)

    def test_sends_template_with_expected_body_parameters(self):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"messages":[{"id":"wamid.test"}]}'

        with patch.object(whatsapp_agent, "urlopen", return_value=FakeResponse()) as open_url:
            message_id = whatsapp_agent.send_template_message(
                "secret",
                "phone-id",
                "v99.0",
                "+919876543210",
                "lead_introduction",
                "en_US",
                "Akhila",
                "Example Academy",
            )

        request = open_url.call_args.args[0]
        self.assertEqual(message_id, "wamid.test")
        self.assertIn("/v99.0/phone-id/messages", request.full_url)
        self.assertEqual(
            request.headers["Authorization"],
            "Bearer secret",
        )
        self.assertEqual(
            json.loads(request.data)["template"]["components"][0]["parameters"],
            [
                {"type": "text", "text": "Akhila"},
                {"type": "text", "text": "Example Academy"},
            ],
        )
        self.assertEqual(
            json.loads(request.data)["to"],
            "919876543210",
        )


if __name__ == "__main__":
    unittest.main()
