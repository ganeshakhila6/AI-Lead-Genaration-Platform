import { LogOut, Menu } from "lucide-react";
import { useLocation } from "react-router-dom";

const pageTitles = {
  "/hr": { title: "Talent acquisition", eyebrow: "Hiring workspace" },
  "/sales": { title: "Sales dashboard", eyebrow: "Sales workspace" },
  "/leads": { title: "Generated leads", eyebrow: "Prospecting" },
  "/monitoring": { title: "Monitoring", eyebrow: "Campaign activity" },
};

export default function Header({
  onOpenMobileMenu,
  onLogout,
}) {
  const { pathname } = useLocation();
  const page = pathname.startsWith("/leads/groups/")
    ? pathname.endsWith("/email")
      ? {
          title: "Group email",
          eyebrow: "Lead management",
        }
      : {
          title: "Group companies",
          eyebrow: "Lead management",
        }
    : pageTitles[pathname] ?? pageTitles["/sales"];

  return (
    <header className="sticky top-0 z-20 border-b border-line/80 bg-white/90 shadow-[0_1px_8px_rgba(20,36,61,0.025)] backdrop-blur-xl">
      <div className="flex min-h-[72px] items-center justify-between gap-4 px-4 sm:px-7 xl:px-9">
        <div className="flex min-w-0 items-center gap-3">
          <button
            aria-label="Open navigation"
            onClick={onOpenMobileMenu}
            className="rounded-lg p-2 text-slate-600 hover:bg-canvas lg:hidden"
          >
            <Menu size={19} />
          </button>
          <div className="min-w-0">
            <p className="mb-0.5 text-[9px] font-semibold uppercase tracking-[0.16em] text-brand-600">
              {page.eyebrow}
            </p>
            <h1 className="text-[16px] font-semibold tracking-tight text-ink sm:text-[17px]">
              {page.title}
            </h1>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <button
            className="flex items-center gap-1.5 rounded-xl border border-transparent px-3 py-2 text-xs font-medium text-slate-600 transition-colors hover:border-line hover:bg-slate-50 hover:text-ink"
            onClick={onLogout}
            type="button"
          >
            <LogOut size={15} />
            <span className="hidden sm:inline">Sign out</span>
          </button>
        </div>
      </div>
    </header>
  );
}
