import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  Download,
} from "lucide-react";
import BulkActionToolbar from "../components/sales/BulkActionToolbar.jsx";
import FileUpload from "../components/sales/FileUpload.jsx";
import LeadDetailsDrawer from "../components/sales/LeadDetailsDrawer.jsx";
import LeadGenerationProgress from "../components/sales/LeadGenerationProgress.jsx";
import DraftEmailViewer from "../components/sales/DraftEmailViewer.jsx";
import LeadsTable from "../components/sales/LeadsTable.jsx";
import CallApprovalQueue from "../components/voice/CallApprovalQueue.jsx";
import VoiceAgentSetup from "../components/voice/VoiceAgentSetup.jsx";
import Toast from "../components/common/Toast.jsx";
import { demoLeads, demoMode } from "../services/demoData.js";
import { apiRequest } from "../services/api.js";

function makeDemoDraft(lead, revision) {
  return {
    subject:
      revision > 0
        ? `A fresh idea for ${lead.company}`
        : `An idea for ${lead.company}'s workflow`,
    body: `Hi ${lead.contact.split(" ")[0]},\n\nI came across ${lead.company} while looking into teams working in ${lead.industry.toLowerCase()}. I thought it might be useful to compare notes on ${lead.opportunities[0]?.toLowerCase() ?? "your current priorities"}.\n\nWould you be open to a short conversation?\n\nBest,\nSales Team`,
  };
}

export default function SalesDashboard() {
  const [leads, setLeads] = useState(demoMode ? demoLeads : []);
  const [selectedIds, setSelectedIds] = useState([]);
  const [selectedLeadId, setSelectedLeadId] = useState(null);
  const [viewingDrafts, setViewingDrafts] = useState([]);
  const [drawerInitialTab, setDrawerInitialTab] = useState("Research");
  const [generation, setGeneration] = useState(null);
  const [toast, setToast] = useState(null);
  const [draftRevisions, setDraftRevisions] = useState({});
  const [backendStatus, setBackendStatus] = useState("Connecting to FastAPI…");
  const [discovering, setDiscovering] = useState(false);
  const [downloadingLeads, setDownloadingLeads] = useState(false);
  const [whatsappBulkJob, setWhatsappBulkJob] = useState(null);

  useEffect(() => {
    const currentLeadIds = new Set(leads.map((lead) => lead.id));
    setSelectedIds((current) => {
      const retained = current.filter((id) => currentLeadIds.has(id));
      return retained.length === current.length ? current : retained;
    });
  }, [leads]);

  useEffect(() => {
    if (demoMode) {
      setBackendStatus("Demo data enabled");
      return;
    }
    let active = true;
    apiRequest({ method: "get", url: "/api/health" })
      .then(() => {
        if (active) setBackendStatus("FastAPI connected");
      })
      .catch((error) => {
        if (!active) return;
        setBackendStatus("FastAPI unavailable");
        showToast(error.message, "error");
      });

    apiRequest({ method: "get", url: "/api/leads" })
      .then((result) => {
        if (active) setLeads(result.leads);
      })
      .catch((error) => {
        if (!active) return;
        setBackendStatus("FastAPI unavailable");
        showToast(error.message, "error");
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!generation?.jobId || generation.status !== "running") return undefined;
    let active = true;
    let timeoutId;
    async function checkJob() {
      try {
        const job = await apiRequest({
          method: "get",
          url: `/api/jobs/${generation.jobId}`,
        });
        if (!active) return;
        if (job.status === "running") {
          setGeneration({
            ...job,
            jobId: job.job_id,
            task: "discovery",
            activeStage: 0,
            completedStage: -1,
          });
          timeoutId = window.setTimeout(checkJob, 2500);
          return;
        }
        setDiscovering(false);
        if (job.status === "completed") {
          const result = await apiRequest({ method: "get", url: "/api/leads" });
          if (active) {
            setLeads(result.leads);
            setGeneration({
              ...job,
              jobId: job.job_id,
              status: "completed",
              task: "discovery",
              errors: [],
              completedStage: 2,
              total_lead_count: result.total,
            });
          }
        } else {
          setGeneration({
            ...job,
            jobId: job.job_id,
            status: "error",
            task: "discovery",
            errors: job.error ? [job.error] : [],
            completedStage: -1,
          });
        }
      } catch (error) {
        if (!active) return;
        setGeneration({
          status: "error",
          message: "Could not update the lead discovery results.",
          errors: [error.message],
        });
        setDiscovering(false);
      }
    }
    checkJob();
    return () => {
      active = false;
      window.clearTimeout(timeoutId);
    };
  }, [generation?.jobId, generation?.status]);

  useEffect(() => {
    if (
      !whatsappBulkJob?.job_id ||
      whatsappBulkJob.status !== "running"
    ) {
      return undefined;
    }
    let active = true;
    let timeoutId;
    async function checkWhatsAppJob() {
      try {
        const job = await apiRequest({
          method: "get",
          url: `/api/whatsapp/send-jobs/${whatsappBulkJob.job_id}`,
        });
        if (!active) return;
        if (job.status === "running") {
          setWhatsappBulkJob(job);
          timeoutId = window.setTimeout(checkWhatsAppJob, 1500);
          return;
        }
        const result = await apiRequest({ method: "get", url: "/api/leads" });
        if (active) {
          setWhatsappBulkJob(job);
          setLeads(result.leads);
          showToast(
            `${job.message} ${job.sent} sent, ${job.skipped} skipped, ${job.failed} failed.`,
            job.status === "completed" ? "success" : "error",
          );
        }
      } catch (error) {
        if (!active) return;
        setWhatsappBulkJob((current) => ({
          ...current,
          status: "failed",
          message: "Could not retrieve WhatsApp send progress.",
        }));
        showToast(error.message, "error");
      }
    }
    checkWhatsAppJob();
    return () => {
      active = false;
      window.clearTimeout(timeoutId);
    };
  }, [whatsappBulkJob?.job_id, whatsappBulkJob?.status]);

  const selectedLead = leads.find((lead) => lead.id === selectedLeadId) ?? null;
  const approvedCount = leads.filter(
    (lead) => lead.emailStatus === "Approved",
  ).length;
  const selectedDrafts = leads.filter(
    (lead) => selectedIds.includes(lead.id) && lead.draft,
  );
  const whatsappEligibleCount = new Set(
    leads
      .filter(
        (lead) =>
          lead.whatsappEligible &&
          !["attempted", "sent", "delivered"].includes(lead.whatsappStatus),
      )
      .map((lead) => lead.whatsappPhone)
      .filter(Boolean),
  ).size;

  function showToast(message, type = "info") {
    setToast({ message, type });
    window.setTimeout(() => setToast(null), 5000);
  }

  function openLead(lead, tab = "Research") {
    setDrawerInitialTab(tab);
    setSelectedLeadId(lead.id);
  }

  function viewDrafts(targetLeads) {
    setViewingDrafts(targetLeads.filter((lead) => lead.draft));
  }

  async function handleImportLeads(files) {
    if (demoMode) {
      showToast("File imports are disabled while demo data is enabled.", "error");
      return;
    }
    setGeneration({
      status: "running",
      task: "import",
      message: "Uploading and validating lead records.",
      activeStage: 0,
      completedStage: -1,
    });
    try {
      const imported = { added: 0, updated: 0, skipped: [], total: 0, leads: [] };
      for (const file of files) {
        const result = await apiRequest({
          method: "post",
          url: "/api/leads/import",
          params: { filename: file.name },
          data: file,
          headers: { "Content-Type": "application/octet-stream" },
          timeout: 60000,
        });
        imported.added += result.added;
        imported.updated += result.updated;
        imported.skipped.push(...(result.skipped ?? []));
        imported.total = result.total;
        imported.leads = result.leads;
      }
      setLeads(imported.leads);
      setGeneration({
        status: "completed",
        task: "import",
        message: `Imported ${imported.added} new lead${imported.added === 1 ? "" : "s"}; updated ${imported.updated}.`,
        completedStage: 2,
        lead_count: imported.total,
        skipped_rows: imported.skipped.length,
      });
      const skipped = imported.skipped.length;
      showToast(
        skipped
          ? `Import finished; ${skipped} row(s) need correction.`
          : `Lead import complete (${imported.total} total).`,
        skipped ? "info" : "success",
      );
    } catch (error) {
      try {
        const result = await apiRequest({ method: "get", url: "/api/leads" });
        setLeads(result.leads);
      } catch {
        setBackendStatus("FastAPI unavailable");
      }
      setGeneration({
        status: "error",
        task: "import",
        message: "The lead file could not be imported.",
        errors: [error.message],
      });
      showToast(error.message, "error");
    }
  }

  async function handleDiscoverLeads({
    leadCount,
    searchKeyword,
    targetingPrompt,
    referenceFile,
  }) {
    if (demoMode || discovering) return;
    setDiscovering(true);
    setSelectedIds([]);
    setLeads([]);
    setGeneration({
      status: "running",
      task: "discovery",
      message: "Starting lead discovery from your campaign brief.",
      activeStage: 0,
      completedStage: -1,
    });
    try {
      const job = await apiRequest({
        method: "post",
        url: "/api/leads/discover",
        data: (() => {
          const form = new FormData();
          form.append("lead_count", String(leadCount));
          form.append("search_keyword", searchKeyword);
          form.append("targeting_prompt", targetingPrompt);
          if (referenceFile) form.append("reference_file", referenceFile);
          return form;
        })(),
        timeout: 60000,
      });
      setGeneration({
        ...job,
        jobId: job.job_id,
        task: "discovery",
        activeStage: job.status === "running" ? 0 : -1,
        completedStage: job.status === "completed" ? 2 : -1,
      });
      if (job.status !== "running") {
        setDiscovering(false);
        if (job.status === "completed") {
          const result = await apiRequest({ method: "get", url: "/api/leads" });
          setLeads(result.leads);
          setGeneration({
            ...job,
            jobId: job.job_id,
            status: "completed",
            task: "discovery",
            errors: [],
            completedStage: 2,
            total_lead_count: result.total,
          });
        } else if (job.status === "failed") {
          showToast(job.error || "Lead discovery failed.", "error");
        }
      }
    } catch (error) {
      setDiscovering(false);
      setGeneration({
        status: "error",
        task: "discovery",
        message: "Lead discovery could not start.",
        errors: [error.message],
      });
      showToast(error.message, "error");
    }
  }

  async function updateLeadDraft(lead, draft, announceSaved = false) {
    setLeads((current) =>
      current.map((item) =>
        item.id === lead.id
          ? {
              ...item,
              draft,
              emailStatus:
                item.emailStatus === "Approved"
                  ? "Pending approval"
                  : "Draft generated",
            }
          : item,
      ),
    );
    if (announceSaved) {
      if (demoMode) {
        showToast("Demo draft saved in this page session.", "success");
        return;
      }
      try {
        await apiRequest({
          method: "patch",
          url: `/api/drafts/${encodeURIComponent(lead.draft.draftId)}`,
          data: { subject: draft.subject, body: draft.body },
        });
        showToast("Draft saved to FastAPI.", "success");
      } catch (error) {
        try {
          const result = await apiRequest({ method: "get", url: "/api/leads" });
          setLeads(result.leads);
        } catch {
          setBackendStatus("FastAPI unavailable");
        }
        showToast(error.message, "error");
      }
    }
  }

  async function generateEmail(lead) {
    if (!lead.email) {
      showToast("This lead has no verified email address to draft to.", "error");
      return;
    }
    if (!demoMode) {
      try {
        const result = await apiRequest({
          method: "post",
          url: `/api/leads/${encodeURIComponent(lead.id)}/draft`,
          data: {
            business_requirement:
              "Write concise, accurate B2B content based only on the campaign brief and supplied company information. Ask for a relevant next step and do not invent personal details or claims.",
          },
        });
        setLeads((current) =>
          current.map((item) =>
            item.id === lead.id ? result.lead : item,
          ),
        );
        setSelectedLeadId(lead.id);
        setDrawerInitialTab("Email review");
        showToast("Email draft generated and saved for review.", "success");
      } catch (error) {
        showToast(error.message, "error");
      }
      return;
    }
    const revision = (draftRevisions[lead.id] ?? 0) + 1;
    setDraftRevisions((current) => ({ ...current, [lead.id]: revision }));
    updateLeadDraft(lead, makeDemoDraft(lead, revision));
    openLead(lead, "Email review");
    showToast(
      "Created a local demo draft. AI did not generate this email.",
      "info",
    );
  }

  async function generateSelectedEmails() {
    const selected = leads.filter((lead) => selectedIds.includes(lead.id));
    const targets = selected.filter((lead) => lead.email);
    const skipped = selected.length - targets.length;
    if (targets.length === 0) {
      if (skipped > 0) {
        showToast("Selected leads have no email addresses for drafting.", "info");
      }
      return;
    }
    if (!demoMode) {
      const results = [];
      for (const lead of targets.slice(0, 20)) {
        try {
          const result = await apiRequest({
            method: "post",
            url: `/api/leads/${encodeURIComponent(lead.id)}/draft`,
            data: {
              business_requirement:
                "Write concise, accurate B2B content based only on the campaign brief and supplied company information. Ask for a relevant next step and do not invent personal details or claims.",
            },
          });
          if (result.lead.id !== lead.id) {
            throw new Error(
              `Draft response did not match selected lead ${lead.company}.`,
            );
          }
          results.push({
            leadId: lead.id,
            company: lead.company,
            status: "fulfilled",
            value: result.lead,
          });
        } catch (reason) {
          results.push({
            leadId: lead.id,
            company: lead.company,
            status: "rejected",
            reason,
          });
        }
      }
      const updates = new Map(
        results
          .filter((result) => result.status === "fulfilled")
          .map((result) => [result.leadId, result.value]),
      );
      setLeads((current) =>
        current.map((lead) => updates.get(lead.id) ?? lead),
      );
      const successfulIds = new Set(
        results
          .filter((result) => result.status === "fulfilled")
          .map((result) => result.leadId),
      );
      setSelectedIds((current) =>
        current.filter((id) => !successfulIds.has(id)),
      );
      const failures = results.filter((result) => result.status === "rejected");
      const failuresByReason = new Map();
      results.forEach((result) => {
        if (result.status !== "rejected") return;
        const reason = result.reason.message || "The draft request failed.";
        const companies = failuresByReason.get(reason) ?? [];
        companies.push(result.company);
        failuresByReason.set(reason, companies);
      });
      const failureDetails = [...failuresByReason]
        .map(([reason, companies]) => `${reason} (${companies.join(", ")})`)
        .join("; ");
      showToast(
        failures.length
          ? `${updates.size} draft(s) generated; ${failures.length} failed. ${failureDetails}${skipped ? ` ${skipped} selected lead(s) had no email and were skipped.` : ""}${targets.length > 20 ? " The remaining leads stay selected." : ""}`
          : `Generated ${updates.size} draft(s) for review.${skipped ? ` ${skipped} selected lead(s) had no email and were skipped.` : ""}${targets.length > 20 ? " The remaining leads stay selected." : ""}`,
        failures.length ? "error" : "success",
      );
      return;
    }
    setLeads((current) =>
      current.map((lead) =>
        selectedIds.includes(lead.id)
          ? {
              ...lead,
              draft: makeDemoDraft(lead, draftRevisions[lead.id] ?? 0),
              emailStatus: "Draft generated",
            }
          : lead,
      ),
    );
    setSelectedIds([]);
    showToast(
      `Created ${targets.length} local demo draft${targets.length === 1 ? "" : "s"}.${skipped ? ` ${skipped} selected lead(s) had no email and were skipped.` : ""} No email was sent.`,
      "success",
    );
  }

  function rejectDemoDraft(lead) {
    setLeads((current) =>
      current.map((item) =>
        item.id === lead.id
          ? { ...item, draft: null, emailStatus: "Rejected" }
          : item,
      ),
    );
    showToast(
      "Demo draft rejected locally. No backend record was changed.",
      "info",
    );
  }

  async function rejectDraft(lead) {
    if (!demoMode && lead.draft?.draftId) {
      try {
        await apiRequest({
          method: "delete",
          url: `/api/drafts/${encodeURIComponent(lead.draft.draftId)}`,
        });
      } catch (error) {
        showToast(error.message, "error");
        return;
      }
      setLeads((current) =>
        current.map((item) =>
          item.id === lead.id
            ? { ...item, draft: null, emailStatus: "Rejected" }
            : item,
        ),
      );
      showToast("Draft rejected and removed from FastAPI.", "success");
      return;
    }
    rejectDemoDraft(lead);
  }

  async function approveAndSend(lead) {
    if (demoMode) {
      showToast("Sending is disabled while demo data is enabled.", "error");
      return;
    }
    if (!lead.draft?.draftId) {
      showToast("Save a generated draft before sending.", "error");
      return;
    }
    try {
      await apiRequest({
        method: "patch",
        url: `/api/drafts/${encodeURIComponent(lead.draft.draftId)}`,
        data: {
          subject: lead.draft.subject,
          body: lead.draft.body,
        },
      });
      await apiRequest({
        method: "post",
        url: `/api/drafts/${encodeURIComponent(lead.draft.draftId)}/send`,
      });
      const result = await apiRequest({ method: "get", url: "/api/leads" });
      setLeads(result.leads);
      setSelectedLeadId(null);
      showToast(`Email sent to ${lead.email}.`, "success");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function sendApprovedDrafts() {
    try {
      const result = await apiRequest({
        method: "post",
        url: "/api/drafts/send-approved",
        data: { confirm: true, limit: 20 },
      });
      const leadsResult = await apiRequest({
        method: "get",
        url: "/api/leads",
      });
      setLeads(leadsResult.leads);
      showToast(`Sent ${result.sent} approved email(s).`, "success");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function createWhatsAppDraft(lead) {
    if (demoMode) {
      showToast("WhatsApp sending is disabled while demo data is enabled.", "error");
      return;
    }
    try {
      const result = await apiRequest({
        method: "post",
        url: `/api/leads/${encodeURIComponent(lead.id)}/whatsapp-draft`,
      });
      setLeads((current) =>
        current.map((item) => (item.id === lead.id ? result.lead : item)),
      );
      setSelectedLeadId(lead.id);
      setDrawerInitialTab("WhatsApp");
      showToast("WhatsApp template draft prepared for review.", "success");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function rejectWhatsAppDraft(lead) {
    if (!lead.whatsappDraft?.draftId) return;
    try {
      await apiRequest({
        method: "delete",
        url: `/api/whatsapp-drafts/${encodeURIComponent(lead.whatsappDraft.draftId)}`,
      });
      const result = await apiRequest({ method: "get", url: "/api/leads" });
      setLeads(result.leads);
      showToast("WhatsApp draft rejected.", "success");
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function sendWhatsAppDraft(lead) {
    if (demoMode || !lead.whatsappDraft?.draftId) {
      showToast("A saved WhatsApp draft is required before sending.", "error");
      return;
    }
    try {
      await apiRequest({
        method: "post",
        url: `/api/whatsapp-drafts/${encodeURIComponent(lead.whatsappDraft.draftId)}/send`,
      });
      const result = await apiRequest({ method: "get", url: "/api/leads" });
      setLeads(result.leads);
      setSelectedLeadId(null);
      showToast(`WhatsApp message accepted for ${lead.company}.`, "success");
    } catch (error) {
      try {
        const result = await apiRequest({ method: "get", url: "/api/leads" });
        setLeads(result.leads);
      } catch {
        setBackendStatus("FastAPI unavailable");
      }
      showToast(error.message, "error");
    }
  }

  async function sendAllEligibleWhatsApp() {
    if (demoMode) {
      showToast("WhatsApp sending is disabled while demo data is enabled.", "error");
      return;
    }
    try {
      const job = await apiRequest({
        method: "post",
        url: "/api/whatsapp/send-all",
        data: { confirm: true },
      });
      setWhatsappBulkJob(job);
      showToast(
        `WhatsApp bulk send started for ${job.eligible} eligible recipient(s).`,
        "info",
      );
    } catch (error) {
      showToast(error.message, "error");
    }
  }

  async function downloadGeneratedLeads() {
    setDownloadingLeads(true);
    try {
      const workbook = await apiRequest({
        method: "get",
        url: "/api/leads/export",
        responseType: "blob",
      });
      const url = window.URL.createObjectURL(workbook);
      const link = document.createElement("a");
      link.href = url;
      link.download = "leads.xlsx";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
      showToast("Generated Excel sheet downloaded.", "success");
    } catch (error) {
      showToast(`Could not download the Excel sheet: ${error.message}`, "error");
    } finally {
      setDownloadingLeads(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.15em] text-brand-700">
            Prospecting workspace
          </p>
          <h2 className="mt-1 text-xl font-semibold tracking-tight text-ink">
            Find the right conversations.
          </h2>
          <p className="mt-1 text-xs leading-5 text-muted">
                Research leads and prepare outreach. Sending requires a reviewed
                draft and a permitted outreach path.
          </p>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 self-start rounded-md border px-2.5 py-1.5 text-[10px] font-semibold sm:self-auto ${
            demoMode
              ? "border-amber-200 bg-amber-50 text-amber-900"
              : "border-slate-200 bg-white text-slate-600"
          }`}
        >
          <AlertCircle size={13} />
          {backendStatus}
        </span>
      </div>

      {!demoMode && (
        <FileUpload
        generating={generation?.status === "running"}
        onGenerateLeads={handleDiscoverLeads}
        onImportLeads={handleImportLeads}
        />
      )}
      <LeadGenerationProgress state={generation} />
      {!demoMode &&
        generation?.task === "discovery" &&
        generation.status === "completed" &&
        generation.lead_count > 0 && (
          <div className="flex justify-end">
            <button
              className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60"
              disabled={downloadingLeads}
              onClick={downloadGeneratedLeads}
              type="button"
            >
              <Download size={15} />
              {downloadingLeads ? "Downloading…" : "Download generated Excel"}
            </button>
          </div>
        )}

      {demoMode && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2.5 text-[10px] leading-4 text-amber-900">
          <AlertCircle className="mt-0.5 shrink-0" size={14} />
          All companies, scores, research, consent labels, activity, and drafts
          on this screen are illustrative demo data. They are not real
          prospects, provider events, verified consent, or AI output.
        </div>
      )}

      <BulkActionToolbar
        approvedCount={approvedCount}
        onGenerateSelected={generateSelectedEmails}
        onViewSelected={() => viewDrafts(selectedDrafts)}
        onSendApproved={sendApprovedDrafts}
        onSendAllWhatsApp={sendAllEligibleWhatsApp}
        selectedCount={selectedIds.length}
        totalLeadCount={leads.length}
        whatsappEligibleCount={whatsappEligibleCount}
        whatsappJob={whatsappBulkJob}
        viewableCount={selectedDrafts.length}
      />
      <LeadsTable
        leads={leads}
        onGenerateEmail={generateEmail}
        onOpenWhatsApp={(lead) => openLead(lead, "WhatsApp")}
        onOpenLead={(lead) => openLead(lead)}
        onSelectionChange={setSelectedIds}
        onViewDraft={(lead) => viewDrafts([lead])}
        selectedIds={selectedIds}
      />

      <details className="group rounded-xl border border-line bg-white shadow-panel">
        <summary className="cursor-pointer list-none px-4 py-4 sm:px-5">
          <span className="flex items-center justify-between gap-3">
            <span>
              <span className="block text-sm font-semibold text-ink">
                Voice calling setup and approvals
              </span>
              <span className="mt-1 block text-xs text-muted">
                Review leads and planned agent settings. Calling is not
                connected.
              </span>
            </span>
            <span className="shrink-0 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[10px] font-semibold text-amber-900">
              Preview only
            </span>
          </span>
        </summary>
        <div className="space-y-4 border-t border-line p-4 sm:p-5">
          <CallApprovalQueue error="" leads={leads} loading={false} />
          <VoiceAgentSetup />
        </div>
      </details>

      <div className="flex items-start gap-2 px-1 text-[10px] leading-4 text-slate-500">
        <ArrowUpRight className="mt-0.5 shrink-0" size={13} />
        {demoMode
          ? "Demo interactions are local to this browser session. Turn off demo data to connect to FastAPI."
          : "Lead imports, discovery, email drafting, review, and guarded sending are handled by the local FastAPI service."}
      </div>

      {selectedLead && (
        <LeadDetailsDrawer
          initialTab={drawerInitialTab}
          lead={selectedLead}
          onApproveAndSend={approveAndSend}
          onClose={() => setSelectedLeadId(null)}
          onCreateWhatsAppDraft={createWhatsAppDraft}
          onGenerateEmail={generateEmail}
          onRejectDraft={rejectDraft}
          onRejectWhatsAppDraft={rejectWhatsAppDraft}
          onSaveDraft={updateLeadDraft}
          onSendWhatsAppDraft={sendWhatsAppDraft}
        />
      )}
      {viewingDrafts.length > 0 && (
        <DraftEmailViewer
          leads={viewingDrafts}
          onClose={() => setViewingDrafts([])}
        />
      )}
      <Toast
        message={toast?.message}
        onClose={() => setToast(null)}
        type={toast?.type}
      />
    </div>
  );
}
