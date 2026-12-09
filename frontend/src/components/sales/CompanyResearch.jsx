import { Building2, ExternalLink, Lightbulb, MapPin } from "lucide-react";

export default function CompanyResearch({ lead }) {
  const safeSourceUrl = (value) =>
    /^https?:\/\//i.test(value || "") ? value : "";
  const websiteUrl = lead.website
    ? /^https?:\/\//i.test(lead.website)
      ? lead.website
      : `https://${lead.website}`
    : "";
  const mapSourceUrl = safeSourceUrl(lead.mapSourceUrl);
  const companyNameSourceUrl = safeSourceUrl(lead.companyNameSourceUrl);

  return (
    <div className="space-y-4">
      <section>
        <h3 className="text-xs font-semibold text-slate-800">
          Company overview
        </h3>
        <p className="mt-1.5 text-xs leading-5 text-slate-600">
          {lead.companyDescription}
        </p>
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-[11px] text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <Building2 size={13} />
            {lead.industry}
          </span>
          {lead.mapCategory && (
            <span className="inline-flex items-center gap-1.5">
              <Building2 size={13} />
              {lead.mapCategory}
            </span>
          )}
          <span className="inline-flex items-center gap-1.5">
            <MapPin size={13} />
            {lead.location}
          </span>
          {lead.physicalAddress && (
            <span className="inline-flex items-center gap-1.5">
              <MapPin size={13} />
              {lead.physicalAddress}
            </span>
          )}
          {websiteUrl && (
            <a
              className="inline-flex items-center gap-1.5 text-brand-700 hover:underline"
              href={websiteUrl}
              rel="noreferrer"
              target="_blank"
            >
              <ExternalLink size={12} />
              {lead.website}
            </a>
          )}
          {mapSourceUrl && (
            <a
              className="inline-flex items-center gap-1.5 text-brand-700 hover:underline"
              href={mapSourceUrl}
              rel="noreferrer"
              target="_blank"
            >
              <ExternalLink size={12} />
              Google Maps listing
            </a>
          )}
          {companyNameSourceUrl && companyNameSourceUrl !== mapSourceUrl && (
            <a
              className="inline-flex items-center gap-1.5 text-brand-700 hover:underline"
              href={companyNameSourceUrl}
              rel="noreferrer"
              target="_blank"
            >
              <ExternalLink size={12} />
              Name source
            </a>
          )}
          {lead.mapRating && (
            <span className="inline-flex items-center gap-1.5">
              Google Maps rating: {lead.mapRating}
              {lead.mapReviewCount ? ` (${lead.mapReviewCount} reviews)` : ""}
            </span>
          )}
        </div>
      </section>
      <section className="rounded-lg border border-line bg-slate-50/70 p-3">
        <h3 className="text-xs font-semibold text-slate-800">Research summary</h3>
        <p className="mt-1.5 text-xs leading-5 text-slate-600">{lead.summary}</p>
        <p className="mt-2 text-[10px] text-slate-500">
          Source: {lead.source}
        </p>
        <p className="mt-1 text-[10px] text-slate-500">
          Website status: {lead.websiteStatus || "Not checked"}
        </p>
        {lead.emailSourceDetails && (
          <p className="mt-1 break-words text-[10px] text-slate-500">
            Email source: {lead.emailSourceDetails}
          </p>
        )}
        {lead.phoneSourceDetails && (
          <p className="mt-1 break-words text-[10px] text-slate-500">
            Phone source: {lead.phoneSourceDetails}
          </p>
        )}
      </section>
      <section>
        <h3 className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
          <Lightbulb size={14} className="text-amber-500" />
          Potential opportunities
        </h3>
        <ul className="mt-2 space-y-1.5">
          {lead.opportunities.map((item) => (
            <li
              className="flex gap-2 text-xs leading-5 text-slate-600"
              key={item}
            >
              <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-brand-500" />
              {item}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
