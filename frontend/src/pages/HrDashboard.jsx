import { useState } from "react";
import {
  ArrowUpRight,
  BriefcaseBusiness,
  Check,
  FileText,
  Linkedin,
  MapPin,
  Search,
  Sparkles,
  Upload,
  X,
} from "lucide-react";

const demoCandidates = [
  {
    name: "Jordan Lee",
    headline: "Senior Product Designer · SaaS",
    location: "San Francisco Bay Area",
    experience: "8 years",
    company: "Northstar Labs",
    skills: ["Product design", "Figma", "Design systems", "Research"],
    initials: "JL",
    color: "bg-violet-100 text-violet-700",
  },
  {
    name: "Priya Nair",
    headline: "Product Designer · B2B platforms",
    location: "New York, NY",
    experience: "6 years",
    company: "Brightpath",
    skills: ["UX strategy", "Prototyping", "Figma", "Accessibility"],
    initials: "PN",
    color: "bg-emerald-100 text-emerald-700",
  },
  {
    name: "Alex Morgan",
    headline: "Lead UX Designer · Fintech",
    location: "Remote · United States",
    experience: "9 years",
    company: "Cedar Financial",
    skills: ["Design leadership", "User research", "B2B SaaS", "Figma"],
    initials: "AM",
    color: "bg-amber-100 text-amber-700",
  },
  {
    name: "Sam Rivera",
    headline: "Product Design Lead · Developer tools",
    location: "Austin, TX",
    experience: "7 years",
    company: "Orbit Systems",
    skills: ["Design systems", "Interaction design", "Figma", "Mentoring"],
    initials: "SR",
    color: "bg-sky-100 text-sky-700",
  },
];

function formatFileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function HrDashboard() {
  const [jobTitle, setJobTitle] = useState("");
  const [description, setDescription] = useState("");
  const [files, setFiles] = useState([]);
  const [saved, setSaved] = useState(false);
  const [showCandidates, setShowCandidates] = useState(false);

  function addFiles(fileList) {
    const newFiles = Array.from(fileList);
    setFiles((current) => [
      ...current,
      ...newFiles.filter(
        (file) =>
          !current.some(
            (existing) =>
              existing.name === file.name &&
              existing.size === file.size &&
              existing.lastModified === file.lastModified,
          ),
      ),
    ]);
    setSaved(false);
  }

  function saveJob(event) {
    event.preventDefault();
    setSaved(true);
  }

  function searchLinkedIn() {
    const query = [jobTitle, description].filter(Boolean).join(" ").slice(0, 250);
    const url = `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(query)}`;
    window.open(url, "_blank", "noopener,noreferrer");
    setShowCandidates(true);
  }

  return (
    <div className="space-y-6">
      <section className="overflow-hidden rounded-2xl bg-[#142b55] text-white shadow-panel">
        <div className="relative flex flex-col gap-6 p-6 sm:p-8 lg:flex-row lg:items-end lg:justify-between">
          <div className="pointer-events-none absolute -right-10 -top-24 h-72 w-72 rounded-full border border-white/10" />
          <div className="relative max-w-2xl">
            <span className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.08] px-3 py-1.5 text-[11px] font-medium text-blue-100">
              <Sparkles size={13} />
              TALENT ACQUISITION
            </span>
            <h2 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">
              Find your next great hire.
            </h2>
            <p className="mt-2 max-w-xl text-sm leading-6 text-blue-100/75">
              Add a role description, then search LinkedIn for people who match
              what your team needs.
            </p>
          </div>
          <div className="relative flex gap-6 rounded-xl border border-white/10 bg-white/[0.07] px-5 py-4">
            <div>
              <p className="text-2xl font-semibold">{showCandidates ? 4 : "—"}</p>
              <p className="mt-1 text-[11px] text-blue-100/70">
                sample profiles
              </p>
            </div>
            <div className="w-px bg-white/15" />
            <div>
              <p className="text-2xl font-semibold">{files.length}</p>
              <p className="mt-1 text-[11px] text-blue-100/70">
                attached files
              </p>
            </div>
          </div>
        </div>
      </section>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <section className="rounded-xl border border-line bg-white shadow-panel">
          <div className="border-b border-line px-5 py-4">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                <BriefcaseBusiness size={18} />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-ink">
                  Create a job
                </h2>
                <p className="mt-0.5 text-xs text-muted">
                  Add details as text, attach files, or both.
                </p>
              </div>
            </div>
          </div>

          <form className="space-y-5 p-5" onSubmit={saveJob}>
            <label className="block">
              <span className="mb-2 block text-xs font-medium text-slate-700">
                Job title
              </span>
              <input
                className="h-11 w-full rounded-lg border border-slate-200 px-3 text-sm text-ink outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                onChange={(event) => {
                  setJobTitle(event.target.value);
                  setSaved(false);
                }}
                placeholder="e.g. Senior Product Designer"
                value={jobTitle}
              />
            </label>

            <label className="block">
              <span className="mb-2 block text-xs font-medium text-slate-700">
                Job description
              </span>
              <textarea
                className="min-h-40 w-full resize-y rounded-lg border border-slate-200 px-3 py-3 text-sm leading-6 text-ink outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                onChange={(event) => {
                  setDescription(event.target.value);
                  setSaved(false);
                }}
                placeholder="Describe the role, responsibilities, skills, and experience you are looking for…"
                value={description}
              />
            </label>

            <div>
              <span className="mb-2 block text-xs font-medium text-slate-700">
                Attach files
              </span>
              <label className="flex cursor-pointer flex-col items-center rounded-xl border border-dashed border-slate-300 bg-slate-50/70 px-4 py-6 text-center transition hover:border-brand-400 hover:bg-brand-50/40">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white text-brand-700 shadow-sm">
                  <Upload size={19} />
                </span>
                <span className="mt-3 text-xs font-medium text-slate-700">
                  Choose any file type
                </span>
                <span className="mt-1 text-[10px] text-slate-400">
                  PDF, DOCX, TXT, images, or other formats
                </span>
                <input
                  className="sr-only"
                  multiple
                  onChange={(event) => {
                    addFiles(event.target.files);
                    event.target.value = "";
                  }}
                  type="file"
                />
              </label>
            </div>

            {files.length > 0 && (
              <ul aria-label="Attached files" className="space-y-2">
                {files.map((file, index) => (
                  <li
                    className="flex items-center gap-3 rounded-lg border border-line px-3 py-2.5"
                    key={`${file.name}-${file.lastModified}-${index}`}
                  >
                    <FileText className="shrink-0 text-brand-600" size={17} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-xs font-medium text-slate-700">
                        {file.name}
                      </span>
                      <span className="text-[10px] text-slate-400">
                        {formatFileSize(file.size)}
                      </span>
                    </span>
                    <button
                      aria-label={`Remove ${file.name}`}
                      className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-rose-600"
                      onClick={() => {
                        setFiles((current) =>
                          current.filter((_, fileIndex) => fileIndex !== index),
                        );
                        setSaved(false);
                      }}
                      type="button"
                    >
                      <X size={15} />
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {saved && (
              <p
                aria-live="polite"
                className="flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2.5 text-xs font-medium text-emerald-700"
              >
                <Check size={15} />
                Job description saved for this browser session.
              </p>
            )}

            <div className="flex flex-col gap-2 border-t border-line pt-4 sm:flex-row">
              <button
                className="inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 text-xs font-semibold text-white transition hover:bg-brand-700"
                type="submit"
              >
                <Check size={15} />
                Save job
              </button>
              <button
                className="inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-lg border border-[#0a66c2]/20 bg-[#0a66c2] px-4 text-xs font-semibold text-white transition hover:bg-[#004182]"
                onClick={searchLinkedIn}
                type="button"
              >
                <Linkedin size={15} />
                Search LinkedIn
                <ArrowUpRight size={14} />
              </button>
            </div>
          </form>
        </section>

        <section className="overflow-hidden rounded-xl border border-line bg-white shadow-panel">
          <div className="flex flex-col gap-3 border-b border-line px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-3">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                <Search size={18} />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-ink">
                  Candidate profiles
                </h2>
                <p className="mt-0.5 text-xs text-muted">
                  {showCandidates
                    ? `${demoCandidates.length} matching demo profiles`
                    : "Run a search to preview candidates"}
                </p>
              </div>
            </div>
            {showCandidates && (
              <span className="w-fit rounded-full bg-amber-50 px-2.5 py-1 text-[10px] font-medium text-amber-700">
                Sample data
              </span>
            )}
          </div>

          {showCandidates ? (
            <div className="divide-y divide-line">
              {demoCandidates.map((candidate) => (
                <article className="p-5" key={candidate.name}>
                  <div className="flex items-start gap-3">
                    <span
                      className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${candidate.color}`}
                    >
                      {candidate.initials}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-semibold text-ink">
                            {candidate.name}
                          </h3>
                          <p className="mt-0.5 text-xs leading-5 text-slate-600">
                            {candidate.headline}
                          </p>
                        </div>
                        <a
                          className="inline-flex shrink-0 items-center gap-1 rounded-md border border-line px-2.5 py-1.5 text-[10px] font-medium text-slate-600 transition hover:border-brand-200 hover:text-brand-700"
                          href={`https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(candidate.name)}`}
                          rel="noreferrer"
                          target="_blank"
                        >
                          View on LinkedIn
                          <ArrowUpRight size={12} />
                        </a>
                      </div>
                      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-[10px] text-slate-500">
                        <span className="inline-flex items-center gap-1">
                          <MapPin size={12} />
                          {candidate.location}
                        </span>
                        <span>{candidate.experience} experience</span>
                        <span>Previously at {candidate.company}</span>
                      </div>
                      <div className="mt-3 flex flex-wrap gap-1.5">
                        {candidate.skills.map((skill) => (
                          <span
                            className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-medium text-slate-600"
                            key={skill}
                          >
                            {skill}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <div className="flex min-h-[330px] flex-col items-center justify-center px-6 py-10 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">
                <Search size={20} />
              </span>
              <h3 className="mt-4 text-sm font-semibold text-slate-800">
                Your candidate list starts here
              </h3>
              <p className="mt-2 max-w-xs text-xs leading-5 text-muted">
                Add a role description and choose Search LinkedIn to open
                LinkedIn in a new tab and preview the demo candidate cards.
              </p>
            </div>
          )}

          <div className="border-t border-line bg-slate-50 px-5 py-3 text-[10px] leading-5 text-slate-500">
            <strong className="font-semibold text-slate-600">
              Demo note:
            </strong>{" "}
            Candidate profiles are fictional sample data. LinkedIn search opens
            LinkedIn; it does not import or scrape profile information.
            {files.length > 0 &&
              " Job text and attached files remain in this browser session."}
          </div>
        </section>
      </div>
    </div>
  );
}
