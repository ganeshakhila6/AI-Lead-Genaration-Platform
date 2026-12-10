import { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Eye,
  LoaderCircle,
  Mail,
  Plus,
  Save,
  Search,
  X,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import StatusBadge from "../components/common/StatusBadge.jsx";
import { apiRequest } from "../services/api.js";

function searchCategoryFor(lead) {
  return lead.searchKeyword?.trim() || "Uncategorized";
}

function hasEmailAddress(lead) {
  return Boolean(String(lead.email || "").trim());
}

function filterPhoneCharacters(value) {
  return value.replace(/[^\d+().\-\s]/g, "");
}

export default function GeneratedLeadsPage() {
  const navigate = useNavigate();
  const [leads, setLeads] = useState([]);
  const [groups, setGroups] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [groupError, setGroupError] = useState("");
  const [query, setQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("");
  const [editingPhoneId, setEditingPhoneId] = useState(null);
  const [savingId, setSavingId] = useState(null);
  const [messages, setMessages] = useState({});
  const [groupDialogOpen, setGroupDialogOpen] = useState(false);
  const [groupName, setGroupName] = useState("");
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [groupActionError, setGroupActionError] = useState("");
  const [selectedLeadIds, setSelectedLeadIds] = useState([]);
  const [groupAssignmentDialogOpen, setGroupAssignmentDialogOpen] =
    useState(false);
  const [assignmentGroupId, setAssignmentGroupId] = useState("");
  const [assigningSelected, setAssigningSelected] = useState(false);
  const [groupAssignmentError, setGroupAssignmentError] = useState("");
  const [groupAssignmentMessage, setGroupAssignmentMessage] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest({ method: "get", url: "/api/leads" })
      .then(({ leads: loadedLeads }) => {
        if (!active) return;
        setLeads(loadedLeads);
        setDrafts(
          Object.fromEntries(
            loadedLeads.map((lead) => [
              lead.id,
              {
                phone: lead.phone || "",
                feedback: lead.phoneCallFeedback || "",
              },
            ]),
          ),
        );
      })
      .catch((error) => {
        if (active) setLoadError(error.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    apiRequest({ method: "get", url: "/api/lead-groups" })
      .then(({ groups: loadedGroups }) => {
        if (active) setGroups(loadedGroups);
      })
      .catch((error) => {
        if (active) setGroupError(error.message);
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!groupDialogOpen && !groupAssignmentDialogOpen) return undefined;
    function closeOnEscape(event) {
      if (event.key === "Escape") {
        setGroupDialogOpen(false);
        setGroupAssignmentDialogOpen(false);
      }
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [groupDialogOpen, groupAssignmentDialogOpen]);

  const categories = useMemo(
    () => [...new Set(leads.map(searchCategoryFor))].sort((a, b) => a.localeCompare(b)),
    [leads],
  );

  const filteredLeads = useMemo(() => {
    const search = query.trim().toLowerCase();
    return leads.filter((lead) =>
      (!selectedCategory ||
        searchCategoryFor(lead) === selectedCategory) &&
      (!search ||
        [
          lead.company,
          lead.phone,
          lead.email,
          lead.website,
          lead.industry,
          searchCategoryFor(lead),
        ].some((value) => String(value || "").toLowerCase().includes(search))),
    );
  }, [leads, query, selectedCategory]);

  const selectableLeads = filteredLeads.filter(hasEmailAddress);
  const allVisibleLeadsSelected =
    selectableLeads.length > 0 &&
    selectableLeads.every((lead) => selectedLeadIds.includes(lead.id));

  function toggleLeadSelection(leadId, selected) {
    setSelectedLeadIds((current) =>
      selected
        ? [...new Set([...current, leadId])]
        : current.filter((id) => id !== leadId),
    );
    setGroupAssignmentMessage("");
  }

  function toggleVisibleLeadSelection(selected) {
    const visibleIds = new Set(selectableLeads.map((lead) => lead.id));
    setSelectedLeadIds((current) =>
      selected
        ? [...new Set([...current, ...visibleIds])]
        : current.filter((id) => !visibleIds.has(id)),
    );
    setGroupAssignmentMessage("");
  }

  function cancelPhoneEdit(lead) {
    setDrafts((current) => ({
      ...current,
      [lead.id]: {
        ...(current[lead.id] || {}),
        phone: lead.phone || "",
      },
    }));
    setEditingPhoneId(null);
    setMessages((current) => ({ ...current, [lead.id]: "" }));
  }

  function updateDraft(lead, field, value) {
    setDrafts((current) => ({
      ...current,
      [lead.id]: {
        ...(current[lead.id] || {
          phone: lead.phone || "",
          feedback: lead.phoneCallFeedback || "",
        }),
        [field]: value,
      },
    }));
    setMessages((current) => ({ ...current, [lead.id]: "" }));
  }

  async function saveLead(lead, { phone = false, feedback = false } = {}) {
    const draft = drafts[lead.id] || {
      phone: lead.phone || "",
      feedback: lead.phoneCallFeedback || "",
    };
    setSavingId(lead.id);
    setMessages((current) => ({ ...current, [lead.id]: "" }));

    try {
      const updatedLead = await apiRequest({
        method: "patch",
        url: `/api/leads/${encodeURIComponent(lead.id)}/contact-details`,
        data: {
          phone: phone ? draft.phone : lead.phone || "",
          phone_call_feedback: feedback
            ? draft.feedback
            : lead.phoneCallFeedback || "",
        },
      });
      setLeads((current) =>
        current.map((item) =>
          item.id === lead.id ? { ...item, ...updatedLead } : item,
        ),
      );
      setDrafts((current) => ({
        ...current,
        [lead.id]: {
          phone: phone
            ? updatedLead.phone || ""
            : current[lead.id]?.phone ?? lead.phone ?? "",
          feedback: feedback
            ? updatedLead.phoneCallFeedback || ""
            : current[lead.id]?.feedback ?? lead.phoneCallFeedback ?? "",
        },
      }));
      setMessages((current) => ({
        ...current,
        [lead.id]: feedback ? "Saved" : "",
      }));
      if (phone && editingPhoneId === lead.id) setEditingPhoneId(null);
    } catch (error) {
      setMessages((current) => ({ ...current, [lead.id]: error.message }));
    } finally {
      setSavingId(null);
    }
  }

  async function createGroup(event) {
    event.preventDefault();
    const name = groupName.trim();
    if (!name) {
      setGroupActionError("Enter a group name.");
      return;
    }

    setCreatingGroup(true);
    setGroupActionError("");
    try {
      const group = await apiRequest({
        method: "post",
        url: "/api/lead-groups",
        data: { name },
      });
      setGroups((current) =>
        [...current, group].sort((a, b) => a.name.localeCompare(b.name)),
      );
      setGroupName("");
      setGroupDialogOpen(false);
    } catch (error) {
      setGroupActionError(error.message);
    } finally {
      setCreatingGroup(false);
    }
  }

  async function addSelectedLeadsToGroup(event) {
    event.preventDefault();
    if (!assignmentGroupId || selectedLeadIds.length === 0) return;

    setAssigningSelected(true);
    setGroupAssignmentError("");
    setGroupAssignmentMessage("");
    try {
      const updatedGroup = await apiRequest({
        method: "post",
        url: `/api/lead-groups/${encodeURIComponent(assignmentGroupId)}/members`,
        data: { lead_ids: selectedLeadIds },
      });
      setGroups((current) =>
        current.map((group) =>
          group.id === updatedGroup.id ? updatedGroup : group,
        ),
      );
      setGroupAssignmentMessage(
        `Added ${selectedLeadIds.length} lead${selectedLeadIds.length === 1 ? "" : "s"} to ${updatedGroup.name}.`,
      );
      setSelectedLeadIds([]);
      setAssignmentGroupId("");
      setGroupAssignmentDialogOpen(false);
    } catch (error) {
      setGroupAssignmentError(error.message);
    } finally {
      setAssigningSelected(false);
    }
  }

  return (
    <section className="space-y-5">
      <div className="flex justify-end rounded-xl border border-line bg-white p-4 shadow-panel">
        <label className="relative w-full sm:max-w-xs">
          <Search
            aria-hidden="true"
            className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
            size={15}
          />
          <input
            aria-label="Search generated leads"
            className="h-9 w-full rounded-lg border border-line bg-white pl-9 pr-3 text-xs outline-none placeholder:text-slate-400 focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search leads"
            type="search"
            value={query}
          />
        </label>
      </div>

      <section
        aria-label="Lead groups"
        className="space-y-3 rounded-xl border border-line bg-white p-4 shadow-panel"
      >
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-ink">Groups</h2>
          <button
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700"
            onClick={() => {
              setGroupActionError("");
              setGroupDialogOpen(true);
            }}
            type="button"
          >
            <Plus size={14} />
            Create group
          </button>
        </div>
        {groupError && (
          <p className="text-xs text-rose-700" role="alert">
            Could not load groups: {groupError}
          </p>
        )}
        {groups.length === 0 ? (
          <p className="text-xs text-muted">No groups created yet.</p>
        ) : (
          <div className="divide-y divide-line" role="list">
            {groups.map((group) => {
              const memberCount = leads.filter((lead) =>
                group.leadIds.includes(lead.id),
              ).length;
              return (
                <div
                  className="flex flex-col gap-3 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between"
                  key={group.id}
                  role="listitem"
                >
                  <div className="min-w-0">
                    <h3 className="truncate text-xs font-semibold text-ink">
                      {group.name}
                    </h3>
                    <p className="mt-1 text-[11px] text-muted">
                      {memberCount} compan{memberCount === 1 ? "y" : "ies"}
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <button
                      className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      onClick={() =>
                        navigate(`/leads/groups/${encodeURIComponent(group.id)}`)
                      }
                      type="button"
                    >
                      <Eye size={14} />
                      View
                    </button>
                    <button
                      className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-brand-200 px-3 text-xs font-medium text-brand-700 hover:bg-brand-50"
                      disabled={memberCount === 0}
                      onClick={() =>
                        navigate(
                          `/leads/groups/${encodeURIComponent(group.id)}/email`,
                        )
                      }
                      type="button"
                    >
                      <Mail size={14} />
                      Send email
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {groupDialogOpen && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/35 p-4"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setGroupDialogOpen(false);
            }
          }}
          role="presentation"
        >
          <section
            aria-labelledby="create-group-title"
            aria-modal="true"
            className="w-full max-w-sm rounded-xl border border-line bg-white p-5 shadow-xl"
            role="dialog"
          >
            <div className="flex items-center justify-between gap-3">
              <h2
                className="text-sm font-semibold text-ink"
                id="create-group-title"
              >
                Create a group
              </h2>
              <button
                aria-label="Close create group dialog"
                className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100"
                onClick={() => setGroupDialogOpen(false)}
                type="button"
              >
                <X size={16} />
              </button>
            </div>
            <form className="mt-4 space-y-4" onSubmit={createGroup}>
              <label className="block text-xs font-medium text-slate-700">
                Group name
                <input
                  autoFocus
                  className="mt-1.5 h-10 w-full rounded-lg border border-line bg-white px-3 text-sm text-slate-700 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
                  maxLength={80}
                  onChange={(event) => setGroupName(event.target.value)}
                  placeholder="e.g. Follow up this week"
                  value={groupName}
                />
              </label>
              {groupActionError && (
                <p className="text-xs text-rose-700" role="alert">
                  {groupActionError}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <button
                  className="h-9 rounded-lg border border-line px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  disabled={creatingGroup}
                  onClick={() => setGroupDialogOpen(false)}
                  type="button"
                >
                  Cancel
                </button>
                <button
                  className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                  disabled={creatingGroup}
                  type="submit"
                >
                  {creatingGroup && (
                    <LoaderCircle className="animate-spin" size={14} />
                  )}
                  Create
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      <div
        aria-label="Filter leads by search keyword"
        className="flex flex-wrap gap-2"
        role="group"
      >
        {[
          { value: "", label: "All", count: leads.length },
          ...categories.map((category) => ({
            value: category,
            label: category,
            count: leads.filter(
              (lead) =>               searchCategoryFor(lead) === category,
            ).length,
          })),
        ].map(({ value, label, count }) => {
          const selected = selectedCategory === value;
          return (
            <button
              aria-pressed={selected}
              className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                selected
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-line bg-white text-slate-600 hover:border-brand-300 hover:text-brand-700"
              }`}
              key={value || "all"}
              onClick={() => setSelectedCategory(value)}
              type="button"
            >
              {label} <span className="opacity-75">({count})</span>
            </button>
          );
        })}
      </div>

      <div className="flex flex-col gap-3 rounded-xl border border-line bg-white px-4 py-3 shadow-panel sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-xs font-medium text-slate-700">
            {selectedLeadIds.length} selected
          </span>
          {groups.length === 0 && (
            <span className="text-[11px] text-slate-500">
              Create a group before assigning leads.
            </span>
          )}
          {groupAssignmentMessage && (
            <span className="text-[11px] text-emerald-700" role="status">
              {groupAssignmentMessage}
            </span>
          )}
        </div>
        <button
          className="inline-flex h-9 items-center justify-center rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          disabled={
            selectedLeadIds.length === 0 ||
            groups.length === 0 ||
            assigningSelected
          }
          onClick={() => {
            setGroupAssignmentError("");
            setAssignmentGroupId("");
            setGroupAssignmentDialogOpen(true);
          }}
          type="button"
        >
          Add to group
        </button>
      </div>

      {groupAssignmentDialogOpen && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/35 p-4"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !assigningSelected) {
              setGroupAssignmentDialogOpen(false);
            }
          }}
          role="presentation"
        >
          <section
            aria-labelledby="add-selected-to-group-title"
            aria-modal="true"
            className="w-full max-w-sm rounded-xl border border-line bg-white p-5 shadow-xl"
            role="dialog"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2
                  className="text-sm font-semibold text-ink"
                  id="add-selected-to-group-title"
                >
                  Add selected leads to a group
                </h2>
                <p className="mt-1 text-xs text-muted">
                  {selectedLeadIds.length} lead
                  {selectedLeadIds.length === 1 ? "" : "s"} selected
                </p>
              </div>
              <button
                aria-label="Close add leads to group dialog"
                className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 disabled:cursor-not-allowed"
                disabled={assigningSelected}
                onClick={() => setGroupAssignmentDialogOpen(false)}
                type="button"
              >
                <X size={16} />
              </button>
            </div>
            <form
              className="mt-4 space-y-4"
              onSubmit={addSelectedLeadsToGroup}
            >
              <label className="block text-xs font-medium text-slate-700">
                Choose a group
                <select
                  autoFocus
                  className="mt-1.5 h-10 w-full rounded-lg border border-line bg-white px-3 text-sm text-slate-700 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
                  onChange={(event) =>
                    setAssignmentGroupId(event.target.value)
                  }
                  required
                  value={assignmentGroupId}
                >
                  <option value="">Select a group</option>
                  {groups.map((group) => (
                    <option key={group.id} value={group.id}>
                      {group.name}
                    </option>
                  ))}
                </select>
              </label>
              {groupAssignmentError && (
                <p className="text-xs text-rose-700" role="alert">
                  {groupAssignmentError}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <button
                  className="h-9 rounded-lg border border-line px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  disabled={assigningSelected}
                  onClick={() => setGroupAssignmentDialogOpen(false)}
                  type="button"
                >
                  Cancel
                </button>
                <button
                  className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                  disabled={!assignmentGroupId || assigningSelected}
                  type="submit"
                >
                  {assigningSelected && (
                    <LoaderCircle className="animate-spin" size={14} />
                  )}
                  Add to group
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-line bg-white shadow-panel">
        {loading ? (
          <div className="flex items-center justify-center gap-2 px-5 py-16 text-sm text-muted">
            <LoaderCircle className="animate-spin" size={17} />
            Loading generated leads…
          </div>
        ) : loadError ? (
          <p className="px-5 py-12 text-center text-sm text-rose-700" role="alert">
            Could not load generated leads: {loadError}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1320px] text-left">
              <thead>
                <tr className="border-b border-line bg-[#fbfcfe] text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-400">
                  <th className="px-4 py-3">
                    <label className="flex items-center gap-2">
                      <input
                        aria-label="Select all visible leads"
                        checked={allVisibleLeadsSelected}
                        className="h-4 w-4 rounded border-line text-brand-600 focus:ring-brand-500"
                        disabled={selectableLeads.length === 0}
                        onChange={(event) =>
                          toggleVisibleLeadSelection(event.target.checked)
                        }
                        type="checkbox"
                      />
                      <span>Company</span>
                    </label>
                  </th>
                  <th className="px-3 py-3">Phone</th>
                  <th className="px-3 py-3">Email</th>
                  <th className="px-3 py-3">Website</th>
                  <th className="px-3 py-3">Industry</th>
                  <th className="px-3 py-3">Lead score</th>
                  <th className="px-3 py-3">Qualification</th>
                  <th className="min-w-[260px] px-3 py-3">Groups</th>
                  <th className="min-w-[300px] px-4 py-3">
                    Phone Call Feedback
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {filteredLeads.map((lead) => {
                  const draft = drafts[lead.id] || {
                    phone: lead.phone || "",
                    feedback: lead.phoneCallFeedback || "",
                  };
                  const feedbackDirty =
                    draft.feedback !== (lead.phoneCallFeedback || "");
                  const message = messages[lead.id] || "";
                  const messageIsError =
                    message !== "" && message !== "Saved";
                  const memberGroups = groups.filter((group) =>
                    group.leadIds.includes(lead.id),
                  );

                  return (
                    <tr className="align-top hover:bg-slate-50/70" key={lead.id}>
                      <td className="px-4 py-4">
                        <label className="flex items-start gap-2.5 text-xs font-semibold text-ink">
                          <input
                            aria-label={`Select ${lead.company}`}
                            checked={selectedLeadIds.includes(lead.id)}
                            className="mt-0.5 h-4 w-4 shrink-0 rounded border-line text-brand-600 focus:ring-brand-500"
                            disabled={!hasEmailAddress(lead)}
                            onChange={(event) =>
                              toggleLeadSelection(
                                lead.id,
                                event.target.checked,
                              )
                            }
                            title={
                              hasEmailAddress(lead)
                                ? undefined
                                : "No email address; this lead cannot be added to a group."
                            }
                            type="checkbox"
                          />
                          <span>{lead.company}</span>
                        </label>
                      </td>
                      <td className="px-3 py-3.5">
                        <div className="min-w-[220px]">
                          {editingPhoneId === lead.id ? (
                            <div className="space-y-2">
                              <input
                                aria-label={`Phone number for ${lead.company}`}
                                autoFocus
                                className="h-9 w-full rounded-lg border border-line bg-white px-2.5 text-xs text-slate-700 outline-none focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
                                maxLength={500}
                                onChange={(event) =>
                                  updateDraft(
                                    lead,
                                    "phone",
                                    filterPhoneCharacters(event.target.value),
                                  )
                                }
                                inputMode="tel"
                                placeholder="Add phone number"
                                type="tel"
                                value={draft.phone}
                              />
                              <div className="flex items-center gap-3">
                                <button
                                  className="text-[11px] font-medium text-brand-700 hover:text-brand-900 disabled:cursor-not-allowed disabled:text-slate-400"
                                  disabled={
                                    draft.phone === (lead.phone || "") ||
                                    savingId !== null
                                  }
                                  onClick={() => saveLead(lead, { phone: true })}
                                  type="button"
                                >
                                  {savingId === lead.id
                                    ? "Saving…"
                                    : "Save phone"}
                                </button>
                                <button
                                  className="text-[11px] font-medium text-slate-500 hover:text-slate-800"
                                  disabled={savingId !== null}
                                  onClick={() => cancelPhoneEdit(lead)}
                                  type="button"
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          ) : (
                            <div className="flex items-start justify-between gap-2">
                              <span className="break-all text-xs text-slate-700">
                                {lead.phone || "No phone number"}
                                {lead.phoneUpdated && " (edited)"}
                              </span>
                              <button
                                aria-label={`Edit phone number for ${lead.company}`}
                                className="shrink-0 text-[11px] font-medium text-brand-700 hover:text-brand-900"
                                disabled={
                                  savingId !== null ||
                                  (editingPhoneId !== null &&
                                    editingPhoneId !== lead.id)
                                }
                                onClick={() => setEditingPhoneId(lead.id)}
                                type="button"
                              >
                                Edit
                              </button>
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-4 text-xs text-slate-600">
                        {hasEmailAddress(lead) ? (
                          lead.email
                        ) : (
                          <span className="inline-flex flex-col gap-0.5">
                            <span className="font-medium text-slate-500">
                              No email
                            </span>
                            <span className="text-[10px] text-slate-400">
                              Cannot add to group
                            </span>
                          </span>
                        )}
                      </td>
                      <td className="max-w-56 px-3 py-4 text-xs text-slate-600">
                        {lead.website || "Not found"}
                      </td>
                      <td className="px-3 py-4 text-xs text-slate-600">
                        {lead.industry}
                      </td>
                      <td className="px-3 py-4 text-xs font-semibold text-slate-700">
                        {lead.score}
                      </td>
                      <td className="px-3 py-4">
                        <StatusBadge>{lead.qualification}</StatusBadge>
                      </td>
                      <td className="px-3 py-3.5">
                        <div className="min-w-[180px]">
                          <div className="flex flex-wrap gap-1">
                            {memberGroups.length > 0 ? (
                              memberGroups.map((group) => (
                                <span
                                  className="rounded-full bg-brand-50 px-2 py-1 text-[10px] font-medium text-brand-700"
                                  key={group.id}
                                >
                                  {group.name}
                                </span>
                              ))
                            ) : (
                              <span className="text-[11px] text-slate-400">
                                No group
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="min-w-[270px]">
                          <textarea
                            aria-label={`Phone call feedback for ${lead.company}`}
                            className="min-h-20 w-full resize-y rounded-lg border border-line bg-white px-2.5 py-2 text-xs leading-5 text-slate-700 outline-none placeholder:text-slate-400 focus:border-brand-400 focus:ring-2 focus:ring-brand-100"
                            maxLength={2000}
                            onChange={(event) =>
                              updateDraft(lead, "feedback", event.target.value)
                            }
                            placeholder="Write call outcome or next step…"
                            value={draft.feedback}
                          />
                          <div className="mt-2 flex min-h-8 items-center justify-between gap-2">
                            <span
                              className={`truncate text-[10px] ${
                                messageIsError
                                  ? "text-rose-600"
                                  : "text-emerald-700"
                              }`}
                              role={messageIsError ? "alert" : undefined}
                            >
                              {message}
                            </span>
                            <button
                              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-brand-600 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                              disabled={!feedbackDirty || savingId !== null}
                              onClick={() => saveLead(lead, { feedback: true })}
                              type="button"
                            >
                              {savingId === lead.id ? (
                                <LoaderCircle
                                  className="animate-spin"
                                  size={12}
                                />
                              ) : message === "Saved" && !feedbackDirty ? (
                                <CheckCircle2 size={12} />
                              ) : (
                                <Save size={12} />
                              )}
                              {savingId === lead.id ? "Saving…" : "Save feedback"}
                            </button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {filteredLeads.length === 0 && (
                  <tr>
                    <td
                      className="px-5 py-14 text-center text-sm text-slate-600"
                      colSpan="9"
                    >
                      {leads.length === 0
                        ? "No generated leads yet."
                        : "No leads match your search."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
        {!loading && !loadError && leads.length > 0 && (
          <div className="border-t border-line px-4 py-3 text-[11px] text-slate-500">
            Showing {filteredLeads.length} of {leads.length} generated leads
          </div>
        )}
      </div>
    </section>
  );
}
