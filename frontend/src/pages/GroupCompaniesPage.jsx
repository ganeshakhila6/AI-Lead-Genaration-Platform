import { useEffect, useState } from "react";
import { ArrowLeft, LoaderCircle, Mail, Trash2 } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { apiRequest } from "../services/api.js";

export default function GroupCompaniesPage() {
  const navigate = useNavigate();
  const { groupId } = useParams();
  const [group, setGroup] = useState(null);
  const [leads, setLeads] = useState([]);
  const [messages, setMessages] = useState({});
  const [statusMessage, setStatusMessage] = useState("");
  const [removingLeadId, setRemovingLeadId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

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

  async function removeLead(lead) {
    const confirmed = window.confirm(
      `Remove ${lead.company} from ${group.name}? This will not delete the lead.`,
    );
    if (!confirmed) return;

    setRemovingLeadId(lead.id);
    setStatusMessage("");
    setMessages((current) => ({ ...current, [lead.id]: "" }));
    try {
      const updatedGroup = await apiRequest({
        method: "delete",
        url: `/api/lead-groups/${encodeURIComponent(groupId)}/leads/${encodeURIComponent(lead.id)}`,
      });
      setGroup(updatedGroup);
      setLeads((current) => current.filter((item) => item.id !== lead.id));
      setStatusMessage(`${lead.company} was removed from ${group.name}.`);
    } catch (error) {
      setMessages((current) => ({ ...current, [lead.id]: error.message }));
    } finally {
      setRemovingLeadId(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted">
        <LoaderCircle className="animate-spin" size={17} />
        Loading group…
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
      <header className="flex flex-col gap-3 rounded-xl border border-line bg-white p-5 shadow-panel sm:flex-row sm:items-center sm:justify-between">
        <div>
          <button
            className="mb-3 inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:text-brand-900"
            onClick={() => navigate("/leads")}
            type="button"
          >
            <ArrowLeft size={14} />
            Back to generated leads
          </button>
          <h2 className="text-base font-semibold text-ink">{group.name}</h2>
          <p className="mt-1 text-xs text-muted">
            {leads.length} compan{leads.length === 1 ? "y" : "ies"}
          </p>
        </div>
        <button
          className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          disabled={leads.length === 0}
          onClick={() =>
            navigate(`/leads/groups/${encodeURIComponent(group.id)}/email`)
          }
          type="button"
        >
          <Mail size={14} />
          Send email
        </button>
      </header>
      {statusMessage && (
        <p
          className="text-xs text-emerald-700"
          role="status"
        >
          {statusMessage}
        </p>
      )}

      <div className="overflow-hidden rounded-xl border border-line bg-white shadow-panel">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[800px] text-left">
            <thead>
              <tr className="border-b border-line bg-[#fbfcfe] text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-400">
                <th className="px-4 py-3">Company</th>
                <th className="px-3 py-3">Email</th>
                <th className="min-w-[240px] px-4 py-3">Phone</th>
                <th className="px-4 py-3">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {leads.map((lead) => {
                const message = messages[lead.id] || "";
                return (
                  <tr className="align-top hover:bg-slate-50/70" key={lead.id}>
                    <td className="px-4 py-4 text-xs font-semibold text-ink">
                      {lead.company}
                      {message && (
                        <p className="mt-1 text-[10px] text-rose-600" role="alert">
                          {message}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-4 text-xs text-slate-600">
                      {lead.email || "No email address"}
                    </td>
                    <td className="break-all px-4 py-4 text-xs text-slate-700">
                      {lead.phone || "No phone number"}
                      {lead.phoneUpdated && " (edited)"}
                    </td>
                    <td className="px-4 py-3.5">
                      <button
                        aria-label={`Remove ${lead.company} from ${group.name}`}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 px-2.5 py-1.5 text-[11px] font-medium text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50"
                        disabled={removingLeadId !== null}
                        onClick={() => removeLead(lead)}
                        type="button"
                      >
                        {removingLeadId === lead.id ? (
                          <LoaderCircle className="animate-spin" size={13} />
                        ) : (
                          <Trash2 size={13} />
                        )}
                        {removingLeadId === lead.id ? "Removing…" : "Remove"}
                      </button>
                    </td>
                  </tr>
                );
              })}
              {leads.length === 0 && (
                <tr>
                  <td
                    className="px-5 py-12 text-center text-sm text-muted"
                    colSpan="4"
                  >
                    This group has no current leads.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
