import { useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  BriefcaseBusiness,
  Check,
  ChevronLeft,
  ChevronRight,
  FileText,
  Linkedin,
  LoaderCircle,
  MapPin,
  Search,
  Upload,
  X,
} from "lucide-react";
import { apiRequest } from "../services/api.js";
import { indiaLocations } from "../data/indiaLocations.js";

const cityOptions = [...new Set(Object.values(indiaLocations).flat())].sort();
const CANDIDATES_PER_PAGE = 5;
const industryOptions = [
  "IT & Software",
  "Healthcare",
  "Banking & Finance",
  "Education",
  "Manufacturing",
  "Retail & E-commerce",
  "Telecommunications",
  "Consulting",
];

const avatarColors = [
  "bg-violet-100 text-violet-700",
  "bg-emerald-100 text-emerald-700",
  "bg-amber-100 text-amber-700",
  "bg-sky-100 text-sky-700",
  "bg-rose-100 text-rose-700",
];

function initialsFor(name) {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}

function formatFileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function HrDashboard() {
  const [jobTitle, setJobTitle] = useState("");
  const [description, setDescription] = useState("");
  const [location, setLocation] = useState("");
  const [experienceRange, setExperienceRange] = useState("any");
  const [industry, setIndustry] = useState("");
  const [files, setFiles] = useState([]);
  const [saved, setSaved] = useState(false);
  const [searchResult, setSearchResult] = useState(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [candidatePage, setCandidatePage] = useState(1);

  const linkedin = searchResult?.linkedin;
  const candidates = linkedin?.all_candidates ?? [];
  const totalCandidatePages = Math.max(
    1,
    Math.ceil(candidates.length / CANDIDATES_PER_PAGE),
  );
  const firstCandidateIndex = (candidatePage - 1) * CANDIDATES_PER_PAGE;
  const visibleCandidates = candidates.slice(
    firstCandidateIndex,
    firstCandidateIndex + CANDIDATES_PER_PAGE,
  );
  const rankedByUrl = new Map(
    (linkedin?.ranked_candidates ?? []).map((candidate) => [candidate.URL, candidate]),
  );
  const shortlistedUrls = new Set(
    (linkedin?.shortlisted ?? []).map((candidate) => candidate.URL),
  );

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

  async function searchLinkedIn() {
    if (!jobTitle.trim() || !description.trim()) {
      setSearchError("Enter a job title and description before searching.");
      return;
    }

    setSearching(true);
    setSearchError("");
    setSearchResult(null);
    setCandidatePage(1);
    try {
      const result = await apiRequest({
        method: "post",
        url: "/api/hr/candidate-search",
        timeout: 120_000,
        data: {
          job_title: jobTitle.trim(),
          description: description.trim(),
          location: location.trim(),
          experience_range: experienceRange,
          industry,
        },
      });
      setSearchResult(result);
      setCandidatePage(1);
    } catch (error) {
      setSearchError(error.message);
    } finally {
      setSearching(false);
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl bg-[#142b55] text-white shadow-panel">
        <div className="px-6 py-5 sm:px-7 sm:py-6">
          <p className="text-[11px] font-medium uppercase tracking-[0.14em] text-blue-200">
            HR workspace
          </p>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight sm:text-[28px]">
            Find your next great hire
          </h2>
          <p className="mt-1.5 max-w-2xl text-sm leading-6 text-blue-100/80">
            Create a role, set your candidate filters, and review matching profiles.
          </p>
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
                  Add role details and optional search filters.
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
                required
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
                required
                value={description}
              />
            </label>

            <section
              aria-label="Candidate search filters"
              className="space-y-4 rounded-xl border border-slate-100 bg-slate-50/80 p-4"
            >
              <div>
                <h3 className="text-xs font-semibold text-slate-800">
                  Candidate filters
                </h3>
                <p className="mt-1 text-[11px] text-muted">
                  Optional filters to focus your search.
                </p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-2 block text-xs font-medium text-slate-700">
                    City
                  </span>
                  <span className="relative block">
                    <MapPin
                      aria-hidden="true"
                      className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                      size={15}
                    />
                    <input
                      className="h-10 w-full rounded-lg border border-slate-200 bg-white pl-10 pr-3 text-xs text-ink outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                      list="hr-candidate-cities"
                      onChange={(event) => setLocation(event.target.value)}
                      placeholder="Any city"
                      value={location}
                    />
                  </span>
                  <datalist id="hr-candidate-cities">
                    {cityOptions.map((city) => (
                      <option key={city} value={city} />
                    ))}
                  </datalist>
                </label>

                <label className="block">
                  <span className="mb-2 block text-xs font-medium text-slate-700">
                    Industry
                  </span>
                  <select
                    className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-xs text-ink outline-none transition focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                    onChange={(event) => setIndustry(event.target.value)}
                    value={industry}
                  >
                    <option value="">Any industry</option>
                    {industryOptions.map((option) => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block sm:col-span-2">
                  <span className="mb-2 block text-xs font-medium text-slate-700">
                    Experience range
                  </span>
                  <select
                    className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-xs text-ink outline-none transition focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                    onChange={(event) => setExperienceRange(event.target.value)}
                    value={experienceRange}
                  >
                    <option value="any">Any experience</option>
                    <option value="0-2">0–2 years</option>
                    <option value="3-5">3–5 years</option>
                    <option value="6-10">6–10 years</option>
                    <option value="10+">10+ years</option>
                  </select>
                </label>
              </div>
            </section>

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

            {searchError && (
              <p
                aria-live="polite"
                className="flex items-start gap-2 rounded-lg border border-rose-100 bg-rose-50 px-3 py-2.5 text-xs leading-5 text-rose-700"
                role="alert"
              >
                <AlertCircle className="mt-0.5 shrink-0" size={15} />
                {searchError}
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
                disabled={searching || !jobTitle.trim() || !description.trim()}
                type="button"
              >
                {searching ? (
                  <>
                    <LoaderCircle className="animate-spin" size={15} />
                    Searching profiles…
                  </>
                ) : (
                  <>
                    <Linkedin size={15} />
                    Search LinkedIn
                    <ArrowUpRight size={14} />
                  </>
                )}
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
              </div>
            </div>
            {linkedin && (
              <div className="flex flex-wrap gap-2">
                <span className="w-fit rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-medium text-slate-600">
                  {candidates.length} profiles found
                </span>
                <span className="w-fit rounded-full bg-emerald-50 px-2.5 py-1 text-[10px] font-medium text-emerald-700">
                  {linkedin.stats.profiles_shortlisted} shortlisted for review
                </span>
              </div>
            )}
          </div>

          {searching ? (
            <div className="flex min-h-[330px] flex-col items-center justify-center px-6 py-10 text-center">
              <LoaderCircle className="animate-spin text-brand-600" size={25} />
              <h3 className="mt-4 text-sm font-semibold text-slate-800">
                Searching LinkedIn-indexed profiles
              </h3>
              <p className="mt-2 max-w-xs text-xs leading-5 text-muted">
                Analyzing the job description, finding profiles, and preparing
                match details. This can take a short while.
              </p>
            </div>
          ) : candidates.length > 0 ? (
            <div className="divide-y divide-line">
              {visibleCandidates.map((candidate, index) => {
                const ranked = rankedByUrl.get(candidate.URL);
                const isShortlisted = shortlistedUrls.has(candidate.URL);
                return (
                <article className="p-5" key={candidate.URL || candidate.Name}>
                  <div className="flex items-start gap-3">
                    <span
                      className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${avatarColors[index % avatarColors.length]}`}
                    >
                      {initialsFor(candidate.Name)}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-semibold text-ink">
                            {candidate.Name}
                          </h3>
                          <p className="mt-0.5 text-xs leading-5 text-slate-600">
                            {candidate.Title || "LinkedIn profile"}
                          </p>
                          {candidate.Location && (
                            <p className="mt-1 inline-flex items-center gap-1 text-[10px] text-slate-500">
                              <MapPin size={11} />
                              {candidate.Location}
                            </p>
                          )}
                        </div>
                        <a
                          className="inline-flex shrink-0 items-center gap-1 rounded-md border border-line px-2.5 py-1.5 text-[10px] font-medium text-slate-600 transition hover:border-brand-200 hover:text-brand-700"
                          href={candidate.URL}
                          rel="noreferrer"
                          target="_blank"
                        >
                          View on LinkedIn
                          <ArrowUpRight size={12} />
                        </a>
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        {ranked && (
                          <span className="rounded-md bg-brand-50 px-2 py-1 text-[10px] font-semibold text-brand-700">
                            Match score {ranked.Score}/100
                          </span>
                        )}
                        {ranked?.ExperienceYears != null && (
                          <span className="rounded-md bg-slate-100 px-2 py-1 text-[10px] font-medium text-slate-600">
                            {ranked.ExperienceYears}{ranked.ExperienceIsMinimum ? "+" : ""} years
                          </span>
                        )}
                        {isShortlisted && (
                          <span className="rounded-md bg-emerald-50 px-2 py-1 text-[10px] font-medium text-emerald-700">
                            Shortlisted for review
                          </span>
                        )}
                      </div>
                      {candidate.Snippet && (
                        <p className="mt-3 text-xs leading-5 text-slate-600">
                          {candidate.Snippet}
                        </p>
                      )}
                      {ranked?.Reasoning && (
                        <p className="mt-2 text-[10px] leading-4 text-slate-500">
                          Match notes: {ranked.Reasoning}
                        </p>
                      )}
                    </div>
                  </div>
                </article>
                );
              })}
              {totalCandidatePages > 1 && (
                <nav
                  aria-label="Candidate result pages"
                  className="flex flex-col gap-3 border-t border-line bg-slate-50 px-5 py-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <p aria-live="polite" className="text-[11px] text-slate-500">
                    Showing {firstCandidateIndex + 1}–{Math.min(firstCandidateIndex + CANDIDATES_PER_PAGE, candidates.length)} of {candidates.length} profiles
                  </p>
                  <div className="flex items-center justify-between gap-2 sm:justify-end">
                    <button
                      className="inline-flex items-center gap-1 rounded-md border border-line bg-white px-3 py-2 text-xs font-medium text-slate-600 transition hover:border-brand-200 hover:text-brand-700 disabled:cursor-not-allowed disabled:opacity-40"
                      disabled={candidatePage === 1}
                      onClick={() => setCandidatePage((page) => Math.max(1, page - 1))}
                      type="button"
                    >
                      <ChevronLeft size={14} />
                      Previous
                    </button>
                    <span className="min-w-16 text-center text-[11px] font-medium text-slate-600">
                      Page {candidatePage} of {totalCandidatePages}
                    </span>
                    <button
                      className="inline-flex items-center gap-1 rounded-md border border-line bg-white px-3 py-2 text-xs font-medium text-slate-600 transition hover:border-brand-200 hover:text-brand-700 disabled:cursor-not-allowed disabled:opacity-40"
                      disabled={candidatePage === totalCandidatePages}
                      onClick={() => setCandidatePage((page) => Math.min(totalCandidatePages, page + 1))}
                      type="button"
                    >
                      Next
                      <ChevronRight size={14} />
                    </button>
                  </div>
                </nav>
              )}
            </div>
          ) : linkedin ? (
            <div className="flex min-h-[280px] flex-col items-center justify-center px-6 py-10 text-center">
              <Search className="text-slate-400" size={22} />
              <h3 className="mt-4 text-sm font-semibold text-slate-800">
                No profiles scored 80 or higher with these filters
              </h3>
              <p className="mt-2 max-w-xs text-xs leading-5 text-muted">
                Indexed {linkedin.stats.profiles_indexed ?? 0} profiles; {industry ? <>{linkedin.stats.profiles_industry_matched ?? 0} matched {industry}; </> : null}{linkedin.stats.profiles_location_matched ?? 0} supported the city; {linkedin.stats.profiles_experience_matched ?? 0} passed the experience filter. {industry ? "The selected industry must be supported by indexed profile text. " : ""}Profiles also need an 80/100 match score.
              </p>
            </div>
          ) : searchError ? (
            <div className="flex min-h-[280px] flex-col items-center justify-center px-6 py-10 text-center">
              <AlertCircle className="text-rose-500" size={22} />
              <h3 className="mt-4 text-sm font-semibold text-slate-800">
                Search could not be completed
              </h3>
              <p className="mt-2 max-w-xs text-xs leading-5 text-muted">
                Review the error above, update your search, and try again.
              </p>
            </div>
          ) : (
            <div className="flex min-h-[330px] flex-col items-center justify-center px-6 py-10 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">
                <Search size={20} />
              </span>
              <h3 className="mt-4 text-sm font-semibold text-slate-800">
                Your sourced candidates will appear here
              </h3>
              <p className="mt-2 max-w-xs text-xs leading-5 text-muted">
                Add a job title and description, then search LinkedIn-indexed
                public profiles using the configured search service.
              </p>
            </div>
          )}

          <div className="border-t border-line bg-slate-50 px-5 py-3 text-[10px] leading-5 text-slate-500">
            Search results contain public LinkedIn-indexed snippets; profile
            pages are not scraped. Open to Work wording is not required, and a
            any selected city or industry filter must be supported by indexed profile text.
            Match scores are advisory; review every profile against the job
            requirements before making decisions. Profiles below 80/100 are
            excluded from the results.
            {files.length > 0 &&
              " Attachments remain in this browser session; paste the JD text above to include it in search."}
          </div>
        </section>
      </div>
    </div>
  );
}
