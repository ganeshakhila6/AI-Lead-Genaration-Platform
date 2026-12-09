import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import api


class FastApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        output = Path(self.temporary_directory.name)
        self.paths = {
            "LEADS_PATH": output / "leads.csv",
            "LEADS_EXCEL_PATH": output / "leads.xlsx",
            "DRAFTS_PATH": output / "drafts.csv",
            "SEND_LOG_PATH": output / "send-log.csv",
            "WHATSAPP_DRAFTS_PATH": output / "whatsapp-drafts.csv",
            "WHATSAPP_SEND_LOG_PATH": output / "whatsapp-send-log.csv",
            "REPLY_EVENTS_PATH": output / "reply-events.csv",
            "INBOUND_RECEIPTS_PATH": output / "inbound-receipts.csv",
            "PROVIDER_EVENTS_PATH": output / "provider-events.csv",
            "FRONTEND_DIST": output / "frontend-dist",
        }
        self.paths["FRONTEND_DIST"].mkdir()
        self.path_patches = [
            patch.object(api, name, path)
            for name, path in self.paths.items()
        ]
        for path_patch in self.path_patches:
            path_patch.start()
        self.client = TestClient(api.app)
        with api.job_lock:
            api.jobs.clear()
        with api.whatsapp_bulk_job_lock:
            api.whatsapp_bulk_jobs.clear()

    def tearDown(self):
        for path_patch in reversed(self.path_patches):
            path_patch.stop()
        self.temporary_directory.cleanup()

    def test_health_reports_provider_configuration_without_secrets(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertNotIn("api_key", str(response.json()).lower())

    def test_mongodb_lifecycle_connects_on_startup_and_closes_on_shutdown(self):
        database = object()
        self.assertIn(api.startup_mongodb, api.app.router.on_startup)
        self.assertIn(api.shutdown_mongodb, api.app.router.on_shutdown)

        with (
            patch.object(
                api, "connect_to_mongodb", return_value=database
            ) as connect,
            patch.object(api, "close_mongodb_connection") as close,
        ):
            api.startup_mongodb()
            self.assertIs(api.app.state.mongodb, database)

            api.shutdown_mongodb()

        connect.assert_called_once_with()
        close.assert_called_once_with()
        self.assertIsNone(api.app.state.mongodb)

    def test_lead_reads_use_only_the_active_leads_file(self):
        active_leads = [{"company_name": "Current Campaign Prospect"}]
        with patch.object(Path, "exists", return_value=True), patch.object(
            api.email_agent, "read_csv", return_value=active_leads
        ) as read_csv:
            leads = api._read_rows(api.LEADS_PATH)

        self.assertEqual(leads, active_leads)
        read_csv.assert_called_once_with(api.LEADS_PATH)

    def test_generated_leads_excel_download(self):
        response = self.client.get("/api/leads/export")
        self.assertEqual(response.status_code, 404)

        workbook_content = b"generated workbook"
        api.LEADS_EXCEL_PATH.write_bytes(workbook_content)
        response = self.client.get("/api/leads/export")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["content-type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn('filename="leads.xlsx"', response.headers["content-disposition"])
        self.assertEqual(response.content, workbook_content)

    def test_frontend_lead_qualification_matches_discovery_threshold(self):
        lead = api._to_frontend_lead(
            {
                "company_name": "Qualified Academy",
                "primary_email": "owner@example.com",
                "lead_score": "75",
            }
        )

        self.assertEqual(lead["qualification"], "Qualified")

    def test_phone_only_map_leads_receive_stable_distinct_ids_and_source(self):
        first = {
            "company_name": "Local Academy One",
            "candidate_id": "place:one",
            "primary_email": "shared@example.com",
            "public_phones": "+919876543210",
            "physical_address": "Madhapur, Hyderabad",
            "map_source_url": "https://www.google.com/maps?cid=1",
            "map_place_id": "place-one",
            "lead_source": "Google Maps",
        }
        second = {
            **first,
            "company_name": "Local Academy Two",
            "candidate_id": "place:two",
            "map_source_url": "https://www.google.com/maps?cid=2",
            "map_place_id": "place-two",
        }

        frontend_first = api._to_frontend_lead(first)
        frontend_second = api._to_frontend_lead(second)

        self.assertNotEqual(frontend_first["id"], frontend_second["id"])
        self.assertEqual(frontend_first["physicalAddress"], first["physical_address"])
        self.assertEqual(frontend_first["mapSourceUrl"], first["map_source_url"])
        self.assertEqual(frontend_first["source"], "Google Maps")

    def test_email_draft_rejects_phone_only_map_lead(self):
        lead = {
            "company_name": "Phone Only Academy",
            "candidate_id": "place:phone-only",
            "public_phones": "+919876543210",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)

        response = self.client.post(
            f"/api/leads/{api._lead_row_id(lead)}/draft",
            json={"business_requirement": "Introduce the campaign."},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("no email address", response.json()["detail"])

    def test_whatsapp_draft_requires_channel_specific_opt_in(self):
        lead = {
            "company_name": "Example Academy",
            "primary_email": "owner@example.com",
            "public_phones": "+919876543210",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)

        response = self.client.post(
            f"/api/leads/{api._lead_id(lead['primary_email'])}/whatsapp-draft"
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("WhatsApp opt-in", response.json()["detail"])
        self.assertFalse(self.paths["WHATSAPP_DRAFTS_PATH"].exists())

    def test_whatsapp_template_requires_review_and_prevents_duplicate_send(self):
        lead = {
            "company_name": "Example Academy",
            "primary_email": "owner@example.com",
            "contact_name": "Akhila",
            "whatsapp_phone": "+919876543210",
            "whatsapp_opt_in": "true",
            "whatsapp_consent_evidence": "Signed WhatsApp opt-in form",
            "whatsapp_consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        configuration = {
            "WHATSAPP_ACCESS_TOKEN": "test-token",
            "WHATSAPP_PHONE_NUMBER_ID": "test-phone-id",
            "WHATSAPP_GRAPH_API_VERSION": "v99.0",
            "WHATSAPP_TEMPLATE_NAME": "lead_introduction",
            "WHATSAPP_TEMPLATE_LANGUAGE": "en_US",
            "WHATSAPP_TEMPLATE_BODY": "Hi {{1}}, welcome {{2}}.",
        }
        with patch.dict(os.environ, configuration), patch.object(
            api.whatsapp_agent,
            "send_template_message",
            return_value="wamid.test-message",
        ) as send_message:
            drafted = self.client.post(
                f"/api/leads/{api._lead_id(lead['primary_email'])}/whatsapp-draft"
            )
            self.assertEqual(drafted.status_code, 200)
            self.assertEqual(
                drafted.json()["lead"]["whatsappDraft"]["body"],
                "Hi Akhila, welcome Example Academy.",
            )
            draft_id = drafted.json()["lead"]["whatsappDraft"]["draftId"]

            sent = self.client.post(f"/api/whatsapp-drafts/{draft_id}/send")
            duplicate = self.client.post(f"/api/whatsapp-drafts/{draft_id}/send")
            refreshed = self.client.get("/api/leads")

        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.json()["message_id"], "wamid.test-message")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(refreshed.json()["leads"][0]["whatsappStatus"], "sent")
        send_message.assert_called_once()

    def test_whatsapp_uncertain_delivery_is_not_retried(self):
        lead = {
            "company_name": "Example Academy",
            "primary_email": "owner@example.com",
            "contact_name": "Akhila",
            "whatsapp_phone": "+919876543210",
            "whatsapp_opt_in": "true",
            "whatsapp_consent_evidence": "Signed WhatsApp opt-in form",
            "whatsapp_consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        configuration = {
            "WHATSAPP_ACCESS_TOKEN": "test-token",
            "WHATSAPP_PHONE_NUMBER_ID": "test-phone-id",
            "WHATSAPP_GRAPH_API_VERSION": "v99.0",
            "WHATSAPP_TEMPLATE_NAME": "lead_introduction",
            "WHATSAPP_TEMPLATE_LANGUAGE": "en_US",
            "WHATSAPP_TEMPLATE_BODY": "Hi {{1}}, welcome {{2}}.",
        }
        with patch.dict(os.environ, configuration), patch.object(
            api.whatsapp_agent,
            "send_template_message",
            side_effect=api.whatsapp_agent.WhatsAppAgentError(
                "delivery outcome is uncertain", may_have_been_sent=True
            ),
        ) as send_message:
            drafted = self.client.post(
                f"/api/leads/{api._lead_id(lead['primary_email'])}/whatsapp-draft"
            )
            draft_id = drafted.json()["lead"]["whatsappDraft"]["draftId"]
            failed = self.client.post(f"/api/whatsapp-drafts/{draft_id}/send")
            retry = self.client.post(f"/api/whatsapp-drafts/{draft_id}/send")

        self.assertEqual(failed.status_code, 502)
        self.assertEqual(retry.status_code, 409)
        self.assertEqual(
            api._read_rows(self.paths["WHATSAPP_SEND_LOG_PATH"])[0]["status"],
            "attempted",
        )
        send_message.assert_called_once()

    def test_whatsapp_send_all_runs_in_background_for_only_eligible_leads(self):
        eligible = {
            "company_name": "Eligible Academy",
            "primary_email": "eligible@example.com",
            "contact_name": "Akhila",
            "whatsapp_phone": "+919876543210",
            "whatsapp_opt_in": "true",
            "whatsapp_consent_evidence": "Signed WhatsApp opt-in form",
            "whatsapp_consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        no_opt_in = {
            "company_name": "Unconsented Academy",
            "primary_email": "unconsented@example.com",
            "public_phones": "+919876543211",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api._write_rows(
            self.paths["LEADS_PATH"], [eligible, no_opt_in], api.LEAD_FIELDS
        )
        configuration = {
            "WHATSAPP_ACCESS_TOKEN": "test-token",
            "WHATSAPP_PHONE_NUMBER_ID": "test-phone-id",
            "WHATSAPP_GRAPH_API_VERSION": "v99.0",
            "WHATSAPP_TEMPLATE_NAME": "lead_introduction",
            "WHATSAPP_TEMPLATE_LANGUAGE": "en_US",
            "WHATSAPP_TEMPLATE_BODY": "Hi {{1}}, welcome {{2}}.",
        }
        with patch.dict(os.environ, configuration), patch.object(
            api.whatsapp_agent,
            "send_template_message",
            return_value="wamid.bulk-message",
        ) as send_message:
            response = self.client.post(
                "/api/whatsapp/send-all", json={"confirm": True}
            )
            self.assertEqual(response.status_code, 202)
            job_id = response.json()["job_id"]
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = self.client.get(
                    f"/api/whatsapp/send-jobs/{job_id}"
                ).json()
                if status["status"] != "running":
                    break
                time.sleep(0.01)

        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["eligible"], 1)
        self.assertEqual(status["sent"], 1)
        self.assertEqual(status["skipped"], 1)
        send_message.assert_called_once()

    def test_combined_server_serves_frontend_root_and_spa_routes(self):
        frontend_dist = self.paths["FRONTEND_DIST"]
        (frontend_dist / "index.html").write_text(
            "<html>dashboard</html>", encoding="utf-8"
        )
        (frontend_dist / "assets").mkdir()
        (frontend_dist / "assets" / "app.js").write_text(
            "console.log('dashboard')", encoding="utf-8"
        )

        root = self.client.get("/")
        spa_route = self.client.get("/monitoring")
        asset = self.client.get("/assets/app.js")

        self.assertEqual(root.status_code, 200)
        self.assertIn("dashboard", root.text)
        self.assertEqual(spa_route.status_code, 200)
        self.assertIn("dashboard", spa_route.text)
        self.assertEqual(asset.status_code, 200)
        self.assertIn("console.log", asset.text)

    def test_combined_server_does_not_fallback_for_unknown_api_or_webhook_routes(self):
        self.assertEqual(self.client.get("/api/not-a-route").status_code, 404)
        self.assertEqual(self.client.get("/webhooks/not-a-route").status_code, 404)

    def test_combined_server_compresses_large_static_assets(self):
        frontend_dist = self.paths["FRONTEND_DIST"]
        (frontend_dist / "assets").mkdir()
        content = "const dashboard = 'fast';" * 1000
        (frontend_dist / "assets" / "app.js").write_text(
            content, encoding="utf-8"
        )

        response = self.client.get(
            "/assets/app.js", headers={"Accept-Encoding": "gzip"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("content-encoding"), "gzip")
        self.assertEqual(response.text, content)

    def test_imports_supported_contacts_and_skips_invalid_rows(self):
        response = self.client.post(
            "/api/leads/import",
            params={"filename": "leads.csv"},
            content=(
                "company_name,email,industry,contact_person,phone,mobile number,website,website_status\n"
                "Example Academy,owner@example.com,Music education,Alex Owner,+1 (555) 0100-100,+91 98765-43210,https://academy.example,Accessible\n"
                "Missing Email,,Music education,,,,,\n"
            ),
            headers={"Content-Type": "application/octet-stream"},
        )
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["added"], 1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["leads"][0]["company"], "Example Academy")
        self.assertEqual(result["leads"][0]["consent"], "Consent not verified")
        self.assertEqual(
            result["leads"][0]["phone"],
            "+1 (555) 0100-100, +91 98765-43210",
        )
        self.assertEqual(result["leads"][0]["contact"], "Alex Owner")
        self.assertEqual(result["leads"][0]["websiteStatus"], "Accessible")

    def test_import_rejects_unsupported_file_type(self):
        response = self.client.post(
            "/api/leads/import",
            params={"filename": "contacts.pdf"},
            content=b"not a lead file",
        )
        self.assertEqual(response.status_code, 415)

    def test_discovery_accepts_user_prompt_count_and_pdf_reference(self):
        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper", "OPENAI_API_KEY": "test-openai"},
        ), patch.object(api.job_executor, "submit") as submit:
            response = self.client.post(
                "/api/leads/discover",
                data={
                    "lead_count": "7",
                    "targeting_prompt": "Find music academies in Hyderabad",
                },
                files={
                    "reference_file": (
                        "brief.pdf",
                        b"%PDF-test",
                        "application/pdf",
                    )
                },
            )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["requested_lead_count"], 7)
        self.assertEqual(submit.call_args.args[2:], (
            7,
            "Find music academies in Hyderabad",
            "brief.pdf",
            b"%PDF-test",
        ))

    def test_running_discovery_job_rejects_another_request(self):
        with api.job_lock:
            api.jobs["existing-job"] = {
                "job_id": "existing-job",
                "status": "running",
            }
        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper", "OPENAI_API_KEY": "test-openai"},
        ), patch.object(api.job_executor, "submit") as submit:
            response = self.client.post(
                "/api/leads/discover",
                data={"lead_count": "3", "targeting_prompt": "Different request"},
                files={
                    "reference_file": (
                        "brief.docx",
                        b"document uploaded for this request",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
        self.assertEqual(response.status_code, 409)
        submit.assert_not_called()

    def test_discovery_requires_a_campaign_brief(self):
        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper", "OPENAI_API_KEY": "test-openai"},
        ):
            response = self.client.post(
                "/api/leads/discover",
                data={"lead_count": "3", "targeting_prompt": "Find local firms"},
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("campaign brief", response.json()["detail"])

    def test_discovery_background_failure_sets_failed_job_state(self):
        job_id = "failed-discovery"
        with api.job_lock:
            api.jobs[job_id] = {"job_id": job_id, "status": "running"}
        with patch.object(
            api.agent_workflows,
            "build_lead_discovery_graph",
            side_effect=RuntimeError("provider unavailable"),
        ), patch.object(api.logger, "exception") as log_exception:
            api._run_discovery(job_id, 5, "Music schools in Hyderabad", "", b"")
        self.assertEqual(api.jobs[job_id]["status"], "failed")
        self.assertEqual(api.jobs[job_id]["error"], "provider unavailable")
        log_exception.assert_called_once_with("Lead discovery failed.")

    def test_completed_discovery_reports_new_and_total_lead_counts_separately(self):
        job_id = "completed-discovery"
        new_leads = [
            {
                "id": "new-academy",
                "company": "New Academy",
                "company_name": "New Academy",
                "primary_email": "owner@new-academy.example",
                "lead_score": 90,
            },
            {
                "id": "another-academy",
                "company": "Another Academy",
                "company_name": "Another Academy",
                "primary_email": "owner@another-academy.example",
                "lead_score": 85,
            },
        ]
        saved_leads = [
            *new_leads,
            {
                "id": "existing-contact",
                "company": "Existing Contact",
                "company_name": "Existing Contact",
                "primary_email": "owner@existing-contact.example",
                "lead_score": 80,
            },
        ]

        class Graph:
            @staticmethod
            def stream(*args, **kwargs):
                yield {
                    "qualify_leads": {
                        "final_leads": new_leads,
                        "status": "Qualified 2 leads.",
                    }
                }
                yield {"export_leads": {"status": "Exported 2 leads."}}

        with api.job_lock:
            api.jobs[job_id] = {"job_id": job_id, "status": "running"}
        with (
            patch.object(
                api.agent_workflows,
                "build_lead_discovery_graph",
                return_value=Graph(),
            ),
            patch.object(api, "_get_leads", return_value=saved_leads),
        ):
            api._run_discovery(job_id, 3, "Music schools in Hyderabad", "", b"")

        job = api.jobs[job_id]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["requested_lead_count"], 3)
        self.assertEqual(job["lead_count"], 2)
        self.assertEqual(job["total_lead_count"], 3)
        self.assertEqual(job["new_leads"], new_leads)
        self.assertEqual(
            job["message"], "Found 2 of 3 requested qualified leads."
        )

    def test_discovery_accepts_jpeg_reference(self):
        response_message = type("Message", (), {"content": "Image reference facts"})()
        response_choice = type(
            "Choice", (), {"message": response_message}
        )()
        response = type("Response", (), {"choices": [response_choice]})()
        client = type(
            "Client",
            (),
            {
                "chat": type(
                    "Chat",
                    (),
                    {
                        "completions": type(
                            "Completions",
                            (),
                            {"create": lambda self, **kwargs: response},
                        )()
                    },
                )()
            },
        )()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-openai"}), patch(
            "openai.OpenAI", return_value=client
        ):
            result = api._extract_discovery_reference(
                "product.jpg", b"\xff\xd8\xfftest"
            )
        self.assertEqual(result, "Image reference facts")

    def test_docx_campaign_brief_extraction_reads_paragraphs_and_tables(self):
        from io import BytesIO
        import zipfile

        document_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body>
            <w:p><w:r><w:t>Project management software for architects.</w:t></w:r></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Ideal customers: small studios.</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          </w:body>
        </w:document>"""
        content = BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("word/document.xml", document_xml)

        result = api._extract_discovery_reference("campaign.docx", content.getvalue())

        self.assertEqual(
            result,
            "Project management software for architects.\nIdeal customers: small studios.",
        )

    def test_pdf_reference_extraction_reads_every_page(self):
        class FakePage:
            def __init__(self, content):
                self.content = content

            def extract_text(self):
                return self.content

        class FakePdfReader:
            pages = [FakePage("First page."), FakePage("Second page.")]
            is_encrypted = False

        with patch("pypdf.PdfReader", return_value=FakePdfReader()):
            result = api._extract_discovery_reference("brief.pdf", b"%PDF-test")
        self.assertEqual(result, "First page.\n\nSecond page.")

    def test_pdf_reference_rejects_text_beyond_ai_context_limit(self):
        class FakePage:
            def extract_text(self):
                return "x" * (api.MAX_REFERENCE_TEXT_CHARS + 1)

        class FakePdfReader:
            pages = [FakePage()]
            is_encrypted = False

        with patch("pypdf.PdfReader", return_value=FakePdfReader()):
            with self.assertRaises(HTTPException) as raised:
                api._extract_discovery_reference("brief.pdf", b"%PDF-test")
        self.assertEqual(raised.exception.status_code, 413)

    def test_discovery_rejects_lead_count_above_limit(self):
        with patch.dict(
            os.environ,
            {"SERPER_API_KEY": "test-serper", "OPENAI_API_KEY": "test-openai"},
        ), patch.object(api.job_executor, "submit") as submit:
            response = self.client.post(
                "/api/leads/discover",
                data={"lead_count": "101", "targeting_prompt": ""},
            )
        self.assertEqual(response.status_code, 422)
        submit.assert_not_called()

    def test_initial_draft_is_saved_unapproved_for_human_review(self):
        lead = {
            "company_name": "Example Academy",
            "primary_email": "owner@example.com",
            "campaign_brief": "CRM software for independent retail businesses.",
            "contact_consent": "",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api.email_agent.write_csv(
            self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS
        )
        generated = {
            **lead,
            "draft_id": "draft-review-1",
            "subject": "Would an overview be useful?",
            "text_content": "Would you like an overview? Reply unsubscribe.",
            "outreach_type": "permission_request",
            "reply_to_email": "replies@example.com",
            "approved_to_send": "false",
        }
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "test-key",
                "BREVO_REPLY_TO_EMAIL": "replies@example.com",
            },
        ), patch.object(
            api.email_agent, "prepare_drafts", return_value=([generated], [])
        ):
            response = self.client.post(
                f"/api/leads/{api._lead_id(lead['primary_email'])}/draft",
                json={
                    "business_requirement": (
                        "Ask whether the contact would like a product overview."
                    )
                },
            )
        self.assertEqual(response.status_code, 200)
        saved = api.email_agent.read_csv(self.paths["DRAFTS_PATH"])
        self.assertEqual(
            response.json()["lead"]["id"],
            api._lead_id(lead["primary_email"]),
        )
        self.assertEqual(response.json()["lead"]["company"], "Example Academy")
        self.assertEqual(saved[0]["approved_to_send"], "false")
        self.assertEqual(saved[0]["outreach_type"], "permission_request")
        self.assertEqual(response.json()["lead"]["draft"]["draftId"], "draft-review-1")

    def test_permission_request_draft_requires_configured_reply_address(self):
        lead = {
            "company_name": "Example Academy",
            "primary_email": "owner@example.com",
            "contact_consent": "",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api.email_agent.write_csv(
            self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS
        )
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "test-key",
                "BREVO_REPLY_TO_EMAIL": "",
            },
        ):
            response = self.client.post(
                f"/api/leads/{api._lead_id(lead['primary_email'])}/draft",
                json={
                    "business_requirement": (
                        "Ask whether the contact would like a product overview."
                    )
                },
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["detail"],
            "Set BREVO_REPLY_TO_EMAIL in the backend .env before drafting an initial permission request.",
        )

    def test_send_requires_brevo_configuration(self):
        draft = {
            "primary_email": "owner@example.com",
            "draft_id": "draft-1",
            "subject": "Subject",
            "text_content": "Message",
            "outreach_type": "permission_request",
            "approved_to_send": "false",
        }
        api.email_agent.write_csv(
            self.paths["DRAFTS_PATH"], [draft], api.DRAFT_FIELDS
        )
        with patch.dict(
            os.environ,
            {"BREVO_API_KEY": "", "BREVO_SENDER_EMAIL": ""},
        ):
            response = self.client.post("/api/drafts/draft-1/send")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            api.email_agent.read_csv(self.paths["DRAFTS_PATH"])[0][
                "approved_to_send"
            ],
            "false",
        )

    def test_send_uses_human_approval_and_existing_send_guards(self):
        draft = {
            "primary_email": "owner@example.com",
            "company_name": "Example Academy",
            "draft_id": "draft-2",
            "subject": "Subject",
            "text_content": "Message. Reply unsubscribe.",
            "outreach_type": "permission_request",
            "reply_to_email": "replies@example.com",
            "approved_to_send": "false",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api.email_agent.write_csv(
            self.paths["DRAFTS_PATH"], [draft], api.DRAFT_FIELDS
        )
        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
                "BREVO_REPLY_TO_EMAIL": "replies@example.com",
            },
        ), patch.object(
            api.email_agent, "send_approved_drafts", return_value=1
        ) as send:
            response = self.client.post("/api/drafts/draft-2/send")
        self.assertEqual(response.status_code, 200)
        sent_draft = send.call_args.args[0][0]
        self.assertEqual(sent_draft["approved_to_send"], "true")
        self.assertEqual(send.call_args.kwargs["outreach_mode"], "permission_request")
        self.assertEqual(response.json()["sent"], True)

    def test_bulk_send_requires_confirmation_and_preapproved_drafts(self):
        draft = {
            "primary_email": "owner@example.com",
            "company_name": "Example Academy",
            "draft_id": "draft-bulk",
            "subject": "Subject",
            "text_content": "Message. Reply unsubscribe.",
            "outreach_type": "permission_request",
            "reply_to_email": "replies@example.com",
            "approved_to_send": "true",
            "unsubscribed": "false",
            "do_not_contact": "false",
        }
        api.email_agent.write_csv(
            self.paths["DRAFTS_PATH"], [draft], api.DRAFT_FIELDS
        )
        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
                "BREVO_REPLY_TO_EMAIL": "replies@example.com",
            },
        ), patch.object(
            api.email_agent, "send_approved_drafts", return_value=1
        ) as send:
            unconfirmed = self.client.post(
                "/api/drafts/send-approved",
                json={"confirm": False, "limit": 1},
            )
            response = self.client.post(
                "/api/drafts/send-approved",
                json={"confirm": True, "limit": 1},
            )
        self.assertEqual(unconfirmed.status_code, 400)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sent"], 1)
        send.assert_called_once()

    def test_import_review_and_send_flow_uses_email_agent_without_live_brevo(self):
        imported = self.client.post(
            "/api/leads/import",
            params={"filename": "leads.csv"},
            content=(
                "company_name,email,campaign_brief\n"
                "Example Company,owner@example.com,"
                "CRM software for independent retail businesses.\n"
            ),
            headers={"Content-Type": "application/octet-stream"},
        )
        self.assertEqual(imported.status_code, 200)
        lead_id = imported.json()["leads"][0]["id"]
        lead_row = api.email_agent.read_csv(self.paths["LEADS_PATH"])[0]
        generated = {
            **lead_row,
            "draft_id": "draft-end-to-end",
            "subject": "An introduction to NUERiQ",
            "text_content": "Would you like an overview? Reply unsubscribe.",
            "outreach_type": "permission_request",
            "reply_to_email": "replies@example.com",
            "approved_to_send": "false",
        }
        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "test-key",
                "BREVO_REPLY_TO_EMAIL": "replies@example.com",
            },
        ), patch.object(
            api.email_agent, "prepare_drafts", return_value=([generated], [])
        ):
            drafted = self.client.post(
                f"/api/leads/{lead_id}/draft",
                json={
                    "business_requirement": (
                        "Ask whether the contact would like a product overview."
                    )
                },
            )
        self.assertEqual(drafted.status_code, 200)
        self.assertEqual(
            drafted.json()["lead"]["draft"]["outreachType"],
            "permission_request",
        )

        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
                "BREVO_REPLY_TO_EMAIL": "replies@example.com",
            },
        ), patch.object(
            api.email_agent, "send_to_brevo", return_value="provider-message-id"
        ) as send:
            sent = self.client.post("/api/drafts/draft-end-to-end/send")
            refreshed = self.client.get("/api/leads")
        self.assertEqual(sent.status_code, 200)
        send.assert_called_once()
        self.assertEqual(refreshed.json()["leads"][0]["emailStatus"], "Sent")

    def test_inbound_webhook_rejects_an_invalid_token(self):
        response = self.client.post(
            "/webhooks/brevo/inbound/invalid-token",
            json={"items": []},
        )
        self.assertEqual(response.status_code, 404)

    def test_inbound_receipt_is_saved_before_reply_processing_can_fail(self):
        token = "r" * 40
        with patch.dict(
            os.environ,
            {
                "BREVO_INBOUND_WEBHOOK_TOKEN": token,
                "OPENAI_API_KEY": "",
            },
        ):
            response = self.client.post(
                f"/webhooks/brevo/inbound/{token}",
                json={
                    "items": [
                        {
                            "MessageId": "inbound-1",
                            "InReplyTo": "sent-message-1",
                            "From": {"Address": "owner@example.com"},
                        }
                    ]
                },
            )
        self.assertEqual(response.status_code, 503)
        receipts = api._read_rows(self.paths["INBOUND_RECEIPTS_PATH"])
        self.assertEqual(receipts[0]["email"], "owner@example.com")
        self.assertEqual(receipts[0]["message_id"], "inbound-1")

    def test_inbound_webhook_delegates_to_existing_reply_processor(self):
        token = "t" * 40
        inbound_items = [
            {
                "MessageId": "inbound-1",
                "InReplyTo": "sent-message-1",
                "From": {"Address": "owner@example.com"},
            }
        ]
        graph = type(
            "InboundGraph", (), {"invoke": Mock(return_value={"processed": 2})}
        )()
        with patch.dict(
            os.environ,
            {
                "BREVO_INBOUND_WEBHOOK_TOKEN": token,
                "OPENAI_API_KEY": "test-key",
            },
        ), patch.object(
            api.agent_workflows, "build_inbound_reply_graph", return_value=graph
        ) as build_graph:
            response = self.client.post(
                f"/webhooks/brevo/inbound/{token}",
                json={"items": inbound_items},
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"accepted": True, "processed": 2})
        build_graph.assert_called_once_with(api.email_agent)
        self.assertEqual(graph.invoke.call_args.args[0]["items"], inbound_items)
        self.assertEqual(
            graph.invoke.call_args.args[0]["reply_events_path"],
            self.paths["REPLY_EVENTS_PATH"],
        )

    def test_brevo_event_webhook_records_and_deduplicates_engagement(self):
        token = "e" * 40
        payload = {
            "event": "opened",
            "email": "owner@example.com",
            "message-id": "<provider-message-id>",
            "ts_epoch": 1772798400000,
        }
        with patch.dict(
            os.environ,
            {
                "BREVO_EVENT_WEBHOOK_TOKEN": token,
                "BREVO_WEBHOOK_PUBLIC_URL": "https://crm.example.com",
                "BREVO_INBOUND_WEBHOOK_TOKEN": "i" * 40,
                "BREVO_AUTOMATIC_FOLLOWUPS": "false",
                "OPENAI_API_KEY": "test-key",
            },
        ):
            first = self.client.post(
                f"/webhooks/brevo/events/{token}", json=payload
            )
            duplicate = self.client.post(
                f"/webhooks/brevo/events/{token}", json=payload
            )
            rows = api._read_rows(self.paths["PROVIDER_EVENTS_PATH"])
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.json()["recorded"], 1)
        self.assertEqual(duplicate.status_code, 202)
        self.assertEqual(duplicate.json()["recorded"], 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["event"], "opened")

    def test_brevo_camel_case_hard_bounce_adds_suppression(self):
        token = "e" * 40
        payload = {
            "event": "hardBounce",
            "email": "owner@example.com",
            "message-id": "<provider-message-id>",
            "ts_event": 1772802000,
        }
        with patch.dict(os.environ, {"BREVO_EVENT_WEBHOOK_TOKEN": token}):
            response = self.client.post(
                f"/webhooks/brevo/events/{token}", json=payload
            )
        self.assertEqual(response.status_code, 202)
        rows = api._read_rows(self.paths["SEND_LOG_PATH"])
        self.assertEqual(rows[0]["status"], "hard_bounce")
        self.assertEqual(rows[0]["email"], "owner@example.com")

    def test_monitoring_matches_brevo_events_to_sent_message_id(self):
        sent = {
            "draft_id": "draft-1",
            "email": "owner@example.com",
            "status": "sent",
            "message_id": "<provider-message-id>",
            "attempted_at": "2026-03-10T09:00:00+00:00",
            "subject": "A useful scheduling idea",
            "company_name": "Example Academy",
            "outreach_type": "permission_request",
        }
        api._write_rows(
            self.paths["SEND_LOG_PATH"], [sent], api.email_agent.SEND_LOG_FIELDS
        )
        api.email_agent.record_brevo_events(
            {
                "event": "opened",
                "email": "owner@example.com",
                "message-id": "provider-message-id",
                "ts_epoch": 1772798400000,
            },
            self.paths["PROVIDER_EVENTS_PATH"],
        )
        with patch.dict(
            os.environ,
            {
                "BREVO_WEBHOOK_PUBLIC_URL": "https://crm.example.com",
                "BREVO_EVENT_WEBHOOK_TOKEN": "e" * 40,
                "BREVO_INBOUND_WEBHOOK_TOKEN": "i" * 40,
                "OPENAI_API_KEY": "test-key",
            },
        ):
            result = self.client.get("/api/monitoring").json()
        self.assertTrue(result["metrics_available"])
        self.assertTrue(result["events"][0]["opened"])
        self.assertEqual(result["events"][0]["status"], "Opened")

    def test_due_followup_sends_only_valid_opted_in_contact_once(self):
        sent = {
            "draft_id": "original-draft",
            "email": "owner@example.com",
            "status": "sent",
            "message_id": "original-message",
            "attempted_at": "2026-03-09T04:30:00+00:00",
            "company_name": "Example Academy",
            "subject": "A useful scheduling idea",
            "text_content": (
                "Hello. Unsubscribe: https://example.com/unsubscribe?id=contact-1"
            ),
            "contact_consent": "opted_in",
            "consent_evidence": "Opt-in form submission",
            "consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribe_url": "https://example.com/unsubscribe?id=contact-1",
            "unsubscribed": "false",
            "do_not_contact": "false",
            "outreach_type": "opted_in",
        }
        api._write_rows(
            self.paths["SEND_LOG_PATH"], [sent], api.email_agent.SEND_LOG_FIELDS
        )
        configured = {
            "BREVO_AUTOMATIC_FOLLOWUPS": "true",
            "BREVO_WEBHOOK_PUBLIC_URL": "https://crm.example.com",
            "BREVO_EVENT_WEBHOOK_TOKEN": "e" * 40,
            "BREVO_INBOUND_WEBHOOK_TOKEN": "i" * 40,
            "OPENAI_API_KEY": "test-key",
            "BREVO_API_KEY": "test-brevo",
            "BREVO_SENDER_EMAIL": "sender@example.com",
        }
        now = datetime(2026, 3, 11, 5, 0, tzinfo=timezone.utc)
        with patch.dict(os.environ, configured), patch.object(
            api.email_agent, "send_to_brevo", return_value="followup-message"
        ) as send:
            count = api.run_due_followups(now)
            second_count = api.run_due_followups(now)
        self.assertEqual(count, 1)
        self.assertEqual(second_count, 0)
        send.assert_called_once()
        followup = next(
            row
            for row in api._read_rows(self.paths["SEND_LOG_PATH"])
            if row.get("followup_of")
        )
        self.assertEqual(followup["followup_of"], "original-draft")
        self.assertEqual(followup["outreach_type"], "opted_in")

    def test_due_followup_is_blocked_by_any_recorded_reply(self):
        sent = {
            "draft_id": "original-draft",
            "email": "owner@example.com",
            "status": "sent",
            "attempted_at": "2026-03-09T04:30:00+00:00",
            "contact_consent": "opted_in",
            "consent_evidence": "Opt-in form submission",
            "consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribe_url": "https://example.com/unsubscribe?id=contact-1",
            "unsubscribed": "false",
            "do_not_contact": "false",
            "outreach_type": "opted_in",
        }
        api._write_rows(
            self.paths["SEND_LOG_PATH"], [sent], api.email_agent.SEND_LOG_FIELDS
        )
        api.email_agent.record_inbound_receipts(
            [
                {
                    "MessageId": "inbound-1",
                    "From": {"Address": "OWNER@example.com"},
                }
            ],
            self.paths["INBOUND_RECEIPTS_PATH"],
        )
        with patch.dict(
            os.environ,
            {
                "BREVO_AUTOMATIC_FOLLOWUPS": "true",
                "BREVO_WEBHOOK_PUBLIC_URL": "https://crm.example.com",
                "BREVO_EVENT_WEBHOOK_TOKEN": "e" * 40,
                "BREVO_INBOUND_WEBHOOK_TOKEN": "i" * 40,
                "OPENAI_API_KEY": "test-key",
                "BREVO_API_KEY": "test-brevo",
                "BREVO_SENDER_EMAIL": "sender@example.com",
            },
        ), patch.object(api.email_agent, "send_to_brevo") as send:
            count = api.run_due_followups(
                datetime(2026, 3, 11, 5, 0, tzinfo=timezone.utc)
            )
        self.assertEqual(count, 0)
        send.assert_not_called()

    def test_due_followup_is_blocked_by_current_lead_do_not_contact_flag(self):
        sent = {
            "draft_id": "original-draft",
            "email": "owner@example.com",
            "status": "sent",
            "attempted_at": "2026-03-09T04:30:00+00:00",
            "contact_consent": "opted_in",
            "consent_evidence": "Opt-in form submission",
            "consent_timestamp": "2026-01-01T10:00:00+05:30",
            "unsubscribe_url": "https://example.com/unsubscribe?id=contact-1",
            "unsubscribed": "false",
            "do_not_contact": "false",
            "outreach_type": "opted_in",
        }
        api._write_rows(
            self.paths["SEND_LOG_PATH"], [sent], api.email_agent.SEND_LOG_FIELDS
        )
        api._write_rows(
            self.paths["LEADS_PATH"],
            [
                {
                    "primary_email": "owner@example.com",
                    "contact_consent": "opted_in",
                    "consent_evidence": "Opt-in form submission",
                    "consent_timestamp": "2026-01-01T10:00:00+05:30",
                    "unsubscribe_url": "https://example.com/unsubscribe?id=contact-1",
                    "unsubscribed": "false",
                    "do_not_contact": "true",
                }
            ],
            api.LEAD_FIELDS,
        )
        with patch.dict(
            os.environ,
            {
                "BREVO_AUTOMATIC_FOLLOWUPS": "true",
                "BREVO_WEBHOOK_PUBLIC_URL": "https://crm.example.com",
                "BREVO_EVENT_WEBHOOK_TOKEN": "e" * 40,
                "BREVO_INBOUND_WEBHOOK_TOKEN": "i" * 40,
                "OPENAI_API_KEY": "test-key",
                "BREVO_API_KEY": "test-brevo",
                "BREVO_SENDER_EMAIL": "sender@example.com",
            },
        ), patch.object(api.email_agent, "send_to_brevo") as send:
            count = api.run_due_followups(
                datetime(2026, 3, 11, 5, 0, tzinfo=timezone.utc)
            )
        self.assertEqual(count, 0)
        send.assert_not_called()

    def test_permission_request_sends_are_never_followup_candidates(self):
        candidates = api._followup_candidates(
            [
                {
                    "draft_id": "permission-draft",
                    "email": "owner@example.com",
                    "status": "sent",
                    "outreach_type": "permission_request",
                }
            ],
            [],
            [],
            [],
            [],
            datetime(2026, 3, 11, 5, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(candidates, [])


if __name__ == "__main__":
    unittest.main()
