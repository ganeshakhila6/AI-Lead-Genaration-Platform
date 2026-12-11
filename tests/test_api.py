import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from backend import api


class FastApiTests(unittest.TestCase):
    def setUp(self):
        self.auth_environment = patch.dict(
            os.environ,
            {
                "DEMO_LOGIN_USERNAME": "marketing@demo.local",
                "DEMO_LOGIN_PASSWORD": "WelcomeDemo2026!",
                "HR_DEMO_LOGIN_USERNAME": "hr@demo.local",
                "HR_DEMO_LOGIN_PASSWORD": "HireDemo2026!",
            },
        )
        self.auth_environment.start()
        self.temporary_directory = tempfile.TemporaryDirectory()
        output = Path(self.temporary_directory.name)
        self.paths = {
            "LEADS_PATH": output / "leads.csv",
            "LEAD_GROUPS_PATH": output / "lead_groups.csv",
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
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "marketing@demo.local",
                "password": "WelcomeDemo2026!",
            },
        )
        self.assertEqual(login.status_code, 200)
        with api.job_lock:
            api.jobs.clear()
        with api.whatsapp_bulk_job_lock:
            api.whatsapp_bulk_jobs.clear()
        with api.group_email_job_lock:
            api.group_email_jobs.clear()

    def tearDown(self):
        for path_patch in reversed(self.path_patches):
            path_patch.stop()
        self.temporary_directory.cleanup()
        self.auth_environment.stop()

    def test_api_requires_login_and_session_endpoint_is_public(self):
        client = TestClient(api.app)
        self.assertEqual(client.get("/api/leads").status_code, 401)
        self.assertEqual(
            client.get("/api/auth/session").json(),
            {"authenticated": False, "username": None, "role": None},
        )

    def test_login_rejects_bad_credentials_and_sets_httponly_cookie(self):
        client = TestClient(api.app)
        rejected = client.post(
            "/api/auth/login",
            json={
                "username": "marketing@demo.local",
                "password": "incorrect",
            },
        )
        self.assertEqual(rejected.status_code, 401)

        accepted = client.post(
            "/api/auth/login",
            json={
                "username": "marketing@demo.local",
                "password": "WelcomeDemo2026!",
            },
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["role"], "sales")
        self.assertIn("httponly", accepted.headers["set-cookie"].lower())
        self.assertEqual(client.get("/api/leads").status_code, 200)

    def test_hr_demo_credentials_create_an_hr_session(self):
        client = TestClient(api.app)
        accepted = client.post(
            "/api/auth/login",
            json={
                "username": "hr@demo.local",
                "password": "HireDemo2026!",
            },
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(
            accepted.json(),
            {
                "authenticated": True,
                "username": "hr@demo.local",
                "role": "hr",
            },
        )
        self.assertEqual(
            client.get("/api/auth/session").json(),
            {
                "authenticated": True,
                "username": "hr@demo.local",
                "role": "hr",
            },
        )

    def test_candidate_search_is_hr_only_and_receives_the_job_description(self):
        payload = {
            "job_title": "Backend Engineer",
            "description": "Build Python services and maintain distributed systems.",
            "location": "Bengaluru",
        }
        with patch.object(
            api,
            "search_candidates",
            return_value={"linkedin": {"all_candidates": []}},
        ) as search:
            denied = self.client.post("/api/hr/candidate-search", json=payload)
            self.assertEqual(denied.status_code, 403)
            search.assert_not_called()

            hr_client = TestClient(api.app)
            login = hr_client.post(
                "/api/auth/login",
                json={
                    "username": "hr@demo.local",
                    "password": "HireDemo2026!",
                },
            )
            self.assertEqual(login.status_code, 200)
            result = hr_client.post("/api/hr/candidate-search", json=payload)

        self.assertEqual(result.status_code, 200)
        search.assert_called_once_with(
            "Job title: Backend Engineer\n\n"
            "Build Python services and maintain distributed systems.",
            location="Bengaluru",
        )

    def test_candidate_search_reports_missing_provider_configuration(self):
        hr_client = TestClient(api.app)
        hr_client.post(
            "/api/auth/login",
            json={
                "username": "hr@demo.local",
                "password": "HireDemo2026!",
            },
        )
        with patch.object(
            api,
            "search_candidates",
            side_effect=api.CandidateSearchConfigurationError(
                "Set SERPER_API_KEY."
            ),
        ):
            response = hr_client.post(
                "/api/hr/candidate-search",
                json={
                    "job_title": "Designer",
                    "description": "Design accessible web experiences.",
                },
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Set SERPER_API_KEY.")

    def test_logout_clears_session_and_protected_api_access(self):
        response = self.client.post("/api/auth/logout")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/leads").status_code, 401)

    def test_lead_phone_and_call_feedback_updates_are_persisted(self):
        lead = {
            "candidate_id": "domain:editable.example",
            "company_name": "Editable Company",
            "public_phones": "+1 555 0100",
            "website": "https://editable.example/",
            "domain": "editable.example",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        lead_id = api._lead_row_id(lead)

        response = self.client.patch(
            f"/api/leads/{lead_id}/contact-details",
            json={
                "phone": "+1 555 0199",
                "phone_call_feedback": "Reached reception; call again Friday.",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["phone"], "+1 555 0199")
        self.assertTrue(response.json()["phoneUpdated"])
        self.assertEqual(
            response.json()["phoneCallFeedback"],
            "Reached reception; call again Friday.",
        )
        saved_lead = api._read_rows(self.paths["LEADS_PATH"])[0]
        self.assertEqual(saved_lead["public_phones"], "+1 555 0199")
        self.assertEqual(saved_lead["phone_updated"], "true")
        self.assertEqual(
            saved_lead["phone_call_feedback"],
            "Reached reception; call again Friday.",
        )

    def test_unchanged_phone_does_not_get_an_updated_phone_tag(self):
        lead = {
            "candidate_id": "domain:unchanged.example",
            "company_name": "Unchanged Company",
            "public_phones": "+1 555 0100",
            "website": "https://unchanged.example/",
            "domain": "unchanged.example",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)

        response = self.client.patch(
            f"/api/leads/{api._lead_row_id(lead)}/contact-details",
            json={
                "phone": "+1 555 0100",
                "phone_call_feedback": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["phoneUpdated"])

    def test_phone_update_rejects_alphabetic_characters(self):
        lead = {
            "candidate_id": "domain:numeric-phone.example",
            "company_name": "Numeric Phone Company",
            "public_phones": "+1 555 0100",
            "website": "https://numeric-phone.example/",
            "domain": "numeric-phone.example",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)

        response = self.client.patch(
            f"/api/leads/{api._lead_row_id(lead)}/contact-details",
            json={
                "phone": "+1 555 ABCD",
                "phone_call_feedback": "",
            },
        )

        self.assertEqual(response.status_code, 422)
        saved_lead = api._read_rows(self.paths["LEADS_PATH"])[0]
        self.assertEqual(saved_lead["public_phones"], "+1 555 0100")

    def test_lead_groups_persist_and_accept_lead_memberships(self):
        lead = {
            "candidate_id": "domain:grouped.example",
            "company_name": "Grouped Company",
            "primary_email": "contact@grouped.example",
            "website": "https://grouped.example/",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        lead_id = api._lead_row_id(lead)

        created = self.client.post(
            "/api/lead-groups",
            json={"name": "Priority Prospects"},
        )

        self.assertEqual(created.status_code, 201)
        group = created.json()
        self.assertEqual(group["name"], "Priority Prospects")
        self.assertEqual(group["leadIds"], [])

        assigned = self.client.post(
            f"/api/lead-groups/{group['id']}/leads/{lead_id}"
        )
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.json()["leadIds"], [lead_id])

        duplicate_assignment = self.client.post(
            f"/api/lead-groups/{group['id']}/leads/{lead_id}"
        )
        self.assertEqual(duplicate_assignment.status_code, 200)
        self.assertEqual(duplicate_assignment.json()["leadIds"], [lead_id])

        listed = self.client.get("/api/lead-groups")
        self.assertEqual(
            listed.json()["groups"],
            [{"id": group["id"], "name": "Priority Prospects", "leadIds": [lead_id]}],
        )
        details = self.client.get(f"/api/lead-groups/{group['id']}")
        self.assertEqual(details.status_code, 200)
        self.assertEqual(details.json()["group"]["id"], group["id"])
        self.assertEqual(
            details.json()["group"]["leadIds"],
            [lead_id],
        )
        self.assertEqual(
            [lead["id"] for lead in details.json()["leads"]],
            [lead_id],
        )

        removed = self.client.delete(
            f"/api/lead-groups/{group['id']}/leads/{lead_id}"
        )
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json()["leadIds"], [])
        self.assertEqual(
            self.client.get(f"/api/lead-groups/{group['id']}").json()["leads"],
            [],
        )
        self.assertIn(
            lead_id,
            [lead["id"] for lead in self.client.get("/api/leads").json()["leads"]],
        )
        repeated_removal = self.client.delete(
            f"/api/lead-groups/{group['id']}/leads/{lead_id}"
        )
        self.assertEqual(repeated_removal.status_code, 200)
        self.assertEqual(repeated_removal.json()["leadIds"], [])

    def test_lead_groups_reject_blank_and_duplicate_names(self):
        blank = self.client.post("/api/lead-groups", json={"name": "  "})
        self.assertEqual(blank.status_code, 422)

        created = self.client.post(
            "/api/lead-groups",
            json={"name": "Warm Leads"},
        )
        self.assertEqual(created.status_code, 201)

        duplicate = self.client.post(
            "/api/lead-groups",
            json={"name": " warm leads "},
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_lead_group_assignment_rejects_missing_group_or_lead(self):
        lead = {
            "candidate_id": "domain:unassigned.example",
            "company_name": "Unassigned Company",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        created = self.client.post(
            "/api/lead-groups",
            json={"name": "Prospects"},
        )
        group_id = created.json()["id"]

        missing_group = self.client.post(
            f"/api/lead-groups/missing/leads/{api._lead_row_id(lead)}"
        )
        missing_lead = self.client.post(
            f"/api/lead-groups/{group_id}/leads/missing"
        )
        missing_group_removal = self.client.delete(
            f"/api/lead-groups/missing/leads/{api._lead_row_id(lead)}"
        )
        self.assertEqual(missing_group.status_code, 404)
        self.assertEqual(missing_lead.status_code, 404)
        self.assertEqual(missing_group_removal.status_code, 404)

    def test_bulk_lead_group_assignment_is_atomic_and_idempotent(self):
        leads = [
            {
                "candidate_id": "domain:first-bulk.example",
                "company_name": "First Bulk Company",
                "primary_email": "first@first-bulk.example",
            },
            {
                "candidate_id": "domain:second-bulk.example",
                "company_name": "Second Bulk Company",
                "primary_email": "second@second-bulk.example",
            },
        ]
        api._write_rows(self.paths["LEADS_PATH"], leads, api.LEAD_FIELDS)
        lead_ids = [api._lead_row_id(lead) for lead in leads]
        created = self.client.post(
            "/api/lead-groups",
            json={"name": "Bulk Prospects"},
        )
        group_id = created.json()["id"]

        assigned = self.client.post(
            f"/api/lead-groups/{group_id}/members",
            json={"lead_ids": lead_ids},
        )
        self.assertEqual(assigned.status_code, 200)
        self.assertEqual(assigned.json()["leadIds"], lead_ids)

        duplicate_assignment = self.client.post(
            f"/api/lead-groups/{group_id}/members",
            json={"lead_ids": [lead_ids[0], lead_ids[1], lead_ids[0]]},
        )
        self.assertEqual(duplicate_assignment.status_code, 200)
        self.assertEqual(duplicate_assignment.json()["leadIds"], lead_ids)

        rejected = self.client.post(
            f"/api/lead-groups/{group_id}/members",
            json={"lead_ids": [lead_ids[0], "missing-lead"]},
        )
        self.assertEqual(rejected.status_code, 404)
        current = self.client.get("/api/lead-groups").json()["groups"][0]
        self.assertEqual(current["leadIds"], lead_ids)

        empty = self.client.post(
            f"/api/lead-groups/{group_id}/members",
            json={"lead_ids": []},
        )
        self.assertEqual(empty.status_code, 422)

    def test_leads_without_email_cannot_be_added_to_groups(self):
        leads = [
            {
                "candidate_id": "domain:has-email.example",
                "company_name": "Has Email Company",
                "primary_email": "contact@has-email.example",
            },
            {
                "candidate_id": "domain:no-email.example",
                "company_name": "No Email Company",
                "primary_email": "  ",
            },
        ]
        api._write_rows(self.paths["LEADS_PATH"], leads, api.LEAD_FIELDS)
        group = self.client.post(
            "/api/lead-groups",
            json={"name": "Email Required"},
        ).json()
        no_email_id = api._lead_row_id(leads[1])

        single_assignment = self.client.post(
            f"/api/lead-groups/{group['id']}/leads/{no_email_id}"
        )
        self.assertEqual(single_assignment.status_code, 422)
        self.assertIn("no email address", single_assignment.json()["detail"])

        bulk_assignment = self.client.post(
            f"/api/lead-groups/{group['id']}/members",
            json={"lead_ids": [api._lead_row_id(leads[0]), no_email_id]},
        )
        self.assertEqual(bulk_assignment.status_code, 422)
        self.assertEqual(
            self.client.get(f"/api/lead-groups/{group['id']}").json()["leads"],
            [],
        )

    def test_group_email_sends_only_eligible_members_and_reports_skips(self):
        leads = [
            {
                "candidate_id": "domain:eligible-group.example",
                "company_name": "Eligible Company",
                "primary_email": "owner@eligible-group.example",
                "contact_consent": "opted_in",
                "consent_evidence": "Opted in through the company website.",
                "consent_timestamp": "2026-03-01T10:00:00+00:00",
                "unsubscribe_url": "https://eligible-group.example/unsubscribe",
                "unsubscribed": "false",
                "do_not_contact": "false",
            },
            {
                "candidate_id": "domain:no-consent-group.example",
                "company_name": "No Consent Company",
                "primary_email": "owner@no-consent-group.example",
                "contact_consent": "",
                "unsubscribed": "false",
                "do_not_contact": "false",
            },
            {
                "candidate_id": "domain:no-email-group.example",
                "company_name": "No Email Company",
            },
            {
                "candidate_id": "domain:suppressed-group.example",
                "company_name": "Suppressed Company",
                "primary_email": "owner@suppressed-group.example",
                "contact_consent": "opted_in",
                "consent_evidence": "Opted in through the company website.",
                "consent_timestamp": "2026-03-01T10:00:00+00:00",
                "unsubscribe_url": "https://suppressed-group.example/unsubscribe",
                "unsubscribed": "false",
                "do_not_contact": "false",
            },
            {
                "candidate_id": "domain:duplicate-unsubscribe-group.example",
                "company_name": "Duplicate Unsubscribe Company",
                "primary_email": "owner@duplicate-unsubscribe-group.example",
                "contact_consent": "opted_in",
                "consent_evidence": "Opted in through the company website.",
                "consent_timestamp": "2026-03-01T10:00:00+00:00",
                "unsubscribe_url": "https://eligible-group.example/unsubscribe",
                "unsubscribed": "false",
                "do_not_contact": "false",
            },
            {
                "candidate_id": "domain:second-eligible-group.example",
                "company_name": "Second Eligible Company",
                "primary_email": "owner@second-eligible-group.example",
                "contact_consent": "opted_in",
                "consent_evidence": "Opted in through the company website.",
                "consent_timestamp": "2026-03-01T10:00:00+00:00",
                "unsubscribe_url": "https://second-eligible-group.example/unsubscribe",
                "unsubscribed": "false",
                "do_not_contact": "false",
            },
        ]
        api._write_rows(self.paths["LEADS_PATH"], leads, api.LEAD_FIELDS)
        api._write_rows(
            self.paths["SEND_LOG_PATH"],
            [
                {
                    "email": "owner@suppressed-group.example",
                    "status": "unsubscribed",
                }
            ],
            api.email_agent.SEND_LOG_FIELDS,
        )
        group_response = self.client.post(
            "/api/lead-groups",
            json={"name": "Group Email Test"},
        )
        group_id = group_response.json()["id"]
        api._write_rows(
            self.paths["LEAD_GROUPS_PATH"],
            [
                {
                    "group_id": group_id,
                    "name": "Group Email Test",
                    "lead_ids": json.dumps(
                        [api._lead_row_id(lead) for lead in leads]
                    ),
                }
            ],
            api.LEAD_GROUP_FIELDS,
        )

        queued_jobs = []

        def capture_job(function, *args):
            queued_jobs.append((function, args))
            return Mock()

        graph = Mock()
        graph.invoke.return_value = {"sent": 1}
        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
            },
        ), patch.object(
            api.group_email_executor,
            "submit",
            side_effect=capture_job,
        ) as submit, patch.object(
            api.agent_workflows,
            "build_send_graph",
            return_value=graph,
        ), patch.object(api.time, "sleep"):
            response = self.client.post(
                f"/api/lead-groups/{group_id}/send-email",
                json={
                    "subject": "Hello group",
                    "body": "A message for all group members.",
                    "confirm": True,
                },
            )
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json()["status"], "running")
            self.assertEqual(response.json()["total"], 2)
            self.assertEqual(len(response.json()["skipped"]), 4)
            submit.assert_called_once()

            worker, args = queued_jobs[0]
            worker(*args)

        job_response = self.client.get(
            f"/api/lead-group-email-jobs/{response.json()['job_id']}"
        )
        self.assertEqual(job_response.status_code, 200)
        job = job_response.json()
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["sent"], 2)
        self.assertEqual(job["processed"], 2)
        skip_reasons = [item["reason"] for item in job["skipped"]]
        self.assertTrue(any("No email address" in reason for reason in skip_reasons))
        self.assertTrue(any("contact_consent" in reason for reason in skip_reasons))
        self.assertTrue(any("suppressed" in reason for reason in skip_reasons))
        self.assertTrue(
            any("unsubscribe link must be unique" in reason for reason in skip_reasons)
        )
        sent_drafts = [
            call.args[0]["drafts"][0] for call in graph.invoke.call_args_list
        ]
        self.assertEqual(len(sent_drafts), 2)
        self.assertEqual(
            {draft["primary_email"] for draft in sent_drafts},
            {
                "owner@eligible-group.example",
                "owner@second-eligible-group.example",
            },
        )
        self.assertEqual(
            {draft["subject"] for draft in sent_drafts},
            {"Hello group"},
        )
        self.assertEqual(
            {draft["text_content"] for draft in sent_drafts},
            {"A message for all group members."},
        )
        saved_drafts = api._read_rows(self.paths["DRAFTS_PATH"])
        self.assertEqual(len(saved_drafts), 2)
        self.assertEqual(
            {draft["draft_id"] for draft in saved_drafts},
            {draft["draft_id"] for draft in sent_drafts},
        )

    def test_group_email_requires_explicit_confirmation(self):
        group = self.client.post(
            "/api/lead-groups",
            json={"name": "Confirmation Required"},
        ).json()
        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
            },
        ):
            response = self.client.post(
                f"/api/lead-groups/{group['id']}/send-email",
                json={
                    "subject": "Hello",
                    "body": "Message",
                    "confirm": False,
                },
            )
        self.assertEqual(response.status_code, 400)

    def test_group_email_with_no_eligible_contacts_finishes_without_queueing(self):
        lead = {
            "candidate_id": "domain:no-opt-in-send.example",
            "company_name": "No Opt-in Recipient",
            "primary_email": "contact@no-opt-in-send.example",
            "contact_consent": "",
        }
        api._write_rows(self.paths["LEADS_PATH"], [lead], api.LEAD_FIELDS)
        group = self.client.post(
            "/api/lead-groups",
            json={"name": "No Eligible Recipients"},
        ).json()
        self.client.post(
            f"/api/lead-groups/{group['id']}/members",
            json={"lead_ids": [api._lead_row_id(lead)]},
        )

        with patch.dict(
            os.environ,
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
            },
        ), patch.object(api.group_email_executor, "submit") as submit:
            response = self.client.post(
                f"/api/lead-groups/{group['id']}/send-email",
                json={
                    "subject": "Hello",
                    "body": "Message",
                    "confirm": True,
                },
            )

        self.assertEqual(response.status_code, 202)
        job = response.json()
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["total"], 0)
        self.assertTrue(job["completed_at"])
        self.assertIn("contact_consent", job["skipped"][0]["reason"])
        submit.assert_not_called()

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

    def test_startup_continues_when_mongodb_is_unavailable(self):
        error = ServerSelectionTimeoutError("MongoDB is not reachable")
        with patch.object(api, "connect_to_mongodb", side_effect=error):
            with self.assertLogs(api.logger, level="WARNING") as logs:
                api.startup_mongodb()

        self.assertIsNone(api.app.state.mongodb)
        self.assertIn("continuing with CSV-backed workflows", logs.output[0])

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
                "search_keyword": "music",
            }
        )

        self.assertEqual(lead["qualification"], "Qualified")
        self.assertEqual(lead["searchKeyword"], "music")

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
                    "search_keyword": "music",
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
            "Find music academies in Hyderabad\nSearch keyword: music",
            "brief.pdf",
            b"%PDF-test",
            "music",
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
        api._write_rows(
            self.paths["LEADS_PATH"],
            [
                {
                    "company_name": lead["company_name"],
                    "primary_email": lead["primary_email"],
                }
                for lead in new_leads
            ],
            api.LEAD_FIELDS,
        )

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
            api._run_discovery(
                job_id, 3, "Music schools in Hyderabad", "", b"", "music"
            )

        job = api.jobs[job_id]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["requested_lead_count"], 3)
        self.assertEqual(job["lead_count"], 2)
        self.assertEqual(job["total_lead_count"], 3)
        self.assertEqual(job["new_leads"], new_leads)
        self.assertEqual(
            [row["search_keyword"] for row in api._read_rows(self.paths["LEADS_PATH"])],
            ["music", "music"],
        )
        self.assertEqual(job["new_leads"][0]["search_keyword"], "music")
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
