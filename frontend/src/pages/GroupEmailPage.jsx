import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, LoaderCircle, Send, X } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { apiRequest } from "../services/api.js";

export default function GroupEmailPage() {
  const navigate = useNavigate();
  const { groupId } = useParams();
  const [group, setGroup] = useState(null);
  const [leads, setLeads] = useState([]);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [sendError, setSendError] = useState("");
  const [pollError, setPollError] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [startingSend, setStartingSend] = useState(false);
  const [job, setJob] = useState(null);

  useEffect(() => {
    let active = true;
    apiRequest({
      method: "get",
      url: `/api/lead-groups/${encodeURIComponent(groupId)}`,
    })
      .then(({ group: loadedGroup, leads: loadedLeads }) => {
        if (!active) return;
        setGroup(loadedGroup);
        setLeads(loadedLeads);
      })
      .catch((error) => {
        if (active) setLoadError(error.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [groupId]);

  useEffect(() => {
    if (!confirmOpen) return undefined;
    function closeOnEscape(event) {
      if (event.key === "Escape" && !startingSend) setConfirmOpen(false);
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [confirmOpen, startingSend]);

  useEffect(() => {
    if (!job?.job_id || job.status !== "running") return undefined;
    let active = true;
    let timeoutId;

    async function pollJob() {
      try {
        const updatedJob = await apiRequest({
          method: "get",
          url: `/api/lead-group-email-jobs/${encodeURIComponent(job.job_id)}`,
        });
        if (!active) return;
        setPollError("");
        setJob(updatedJob);
        if (updatedJob.status === "running") {
          timeoutId = window.setTimeout(pollJob, 1500);
        }
      } catch (error) {
        if (active) {
          setPollError(error.message);
          timeoutId = window.setTimeout(pollJob, 3000);
        }
      }
    }

    pollJob();
    return () => {
      active = false;
      window.clearTimeout(timeoutId);
    };
  }, [job?.job_id, job?.status]);

  const optedInCount = useMemo(
    () =>
      leads.filter(
        (lead) => lead.email && lead.consent === "Opt-in recorded",
      ).length,
    [leads],
  );

  function reviewSend(event) {
    event.preventDefault();
    setSendError("");
    setConfirmOpen(true);
  }

  async function confirmSend() {
    setStartingSend(true);
    setSendError("");
    setPollError("");
    try {
      const newJob = await apiRequest({
        method: "post",
        url: `/api/lead-groups/${encodeURIComponent(groupId)}/send-email`,
        data: { subject, body, confirm: true },
      });
      setJob(newJob);
      setConfirmOpen(false);
    } catch (error) {
      setSendError(error.message);
    } finally {
      setStartingSend(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted">
        <LoaderCircle className="animate-spin" size={17} />
        Loading email composer…
      </div>
    );
  }

  if (loadError || !group) {
    return (
      <div className="space-y-4 rounded-xl border border-line bg-white p-5 shadow-panel">
        <button
          className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:text-brand-900"
          onClick={() => navigate("/leads")}
          type="button"
        >
          <ArrowLeft size={14} />
          Back to generated leads
        </button>
        <p className="text-sm text-rose-700" role="alert">
          Could not load this group{loadError ? `: ${loadError}` : "."}
        </p>
      </div>
    );
  }

  return (
    <section className="space-y-5">
      <header className="rounded-xl border border-line bg-white p-5 shadow-panel">
        <button
          className="mb-3 inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:text-brand-900"
          onClick={() =>
            navigate(`/leads/groups/${encodeURIComponent(group.id)}`)
          }
          type="button"
        >
          <ArrowLeft size={14} />
          Back to {group.name}
        </button>
        <h2 className="text-base font-semibold text-ink">
          Email the {group.name} group
        </h2>
        <p className="mt-1 text-xs text-muted">
          {leads.length} group member{leads.length === 1 ? "" : "s"} ·{" "}
          {optedInCount} have an email address and opted-in consent recorded
        </p>
      </header>

      <form
        className="space-y-5 rounded-xl border border-line bg-white p-5 shadow-panel"
        onSubmit={reviewSend}
      >
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
          Write this message once; every eligible group member receives the
          same subject and content. Deliveries are handled separately to keep
          recipients private and preserve each person's consent and unsubscribe
          protections. Ineligible recipients will be listed as skipped.
        </div>

        <label className="block text-xs font-medium text-slate-700">
          Subject
          <input
            className="mt-1.5 h-10 w-full rounded-lg border border-line bg-white px-3 text-sm text-slate-700 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
            disabled={job?.status === "running"}
            maxLength={150}
            onChange={(event) => setSubject(event.target.value)}
            placeholder="Write the email subject"
            required
            value={subject}
          />
        </label>

        <label className="block text-xs font-medium text-slate-700">
          Email content
          <textarea
            className="mt-1.5 min-h-64 w-full resize-y rounded-lg border border-line bg-white px-3 py-2.5 text-sm leading-6 text-slate-700 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
            disabled={job?.status === "running"}
            maxLength={5000}
            onChange={(event) => setBody(event.target.value)}
            placeholder="Write the message to send to this group"
            required
            value={body}
          />
        </label>

        {(sendError || pollError) && (
          <p className="text-xs text-rose-700" role="alert">
            {sendError || pollError}
          </p>
        )}

        {job && (
          <section
            aria-live="polite"
            className={`space-y-2 rounded-lg border p-3 text-xs ${
              job.status === "failed"
                ? "border-rose-200 bg-rose-50 text-rose-900"
                : job.status === "running"
                  ? "border-brand-200 bg-brand-50 text-brand-900"
                  : "border-slate-200 bg-slate-50 text-slate-800"
            }`}
          >
            <p className="font-semibold">{job.message}</p>
            {job.status === "running" && (
              <p>
                Processed {job.processed} of {job.total} eligible recipients;{" "}
                {job.sent} sent.
              </p>
            )}
            {job.error && <p>{job.error}</p>}
            {job.skipped?.length > 0 && (
              <details className="pt-1">
                <summary className="cursor-pointer font-medium">
                  {job.skipped.length} skipped recipient
                  {job.skipped.length === 1 ? "" : "s"}
                </summary>
                <ul className="mt-2 space-y-1">
                  {job.skipped.map((item, index) => (
                    <li key={`${item.company}-${index}`}>
                      {item.company}: {item.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </section>
        )}

        <div className="flex justify-end border-t border-line pt-4">
          <button
            className="inline-flex h-10 items-center gap-2 rounded-lg bg-brand-600 px-4 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            disabled={
              !subject.trim() ||
              !body.trim() ||
              startingSend ||
              job?.status === "running"
            }
            type="submit"
          >
            <Send size={14} />
            Send email
          </button>
        </div>
      </form>

      {confirmOpen && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/35 p-4"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !startingSend) {
              setConfirmOpen(false);
            }
          }}
          role="presentation"
        >
          <section
            aria-labelledby="confirm-group-email-title"
            aria-modal="true"
            className="w-full max-w-md rounded-xl border border-line bg-white p-5 shadow-xl"
            role="dialog"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  className="text-sm font-semibold text-ink"
                  id="confirm-group-email-title"
                >
                  Send email to {group.name}?
                </h2>
                <p className="mt-1 text-xs leading-5 text-muted">
                  This queues the same message for {leads.length} group
                  member{leads.length === 1 ? "" : "s"}. Each recipient must
                  pass verified opt-in, suppression, and duplicate-send checks.
                </p>
              </div>
              <button
                aria-label="Close send confirmation"
                className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 disabled:cursor-not-allowed"
                disabled={startingSend}
                onClick={() => setConfirmOpen(false)}
                type="button"
              >
                <X size={16} />
              </button>
            </div>
            <div className="mt-5 flex justify-end gap-2">
              {sendError && (
                <p
                  className="mr-auto self-center text-xs text-rose-700"
                  role="alert"
                >
                  {sendError}
                </p>
              )}
              <button
                className="h-9 rounded-lg border border-line px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                disabled={startingSend}
                onClick={() => setConfirmOpen(false)}
                type="button"
              >
                Cancel
              </button>
              <button
                className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                disabled={startingSend}
                onClick={confirmSend}
                type="button"
              >
                {startingSend && (
                  <LoaderCircle className="animate-spin" size={14} />
                )}
                Confirm &amp; send
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
