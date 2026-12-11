import { LogOut, Menu } from "lucide-react";
import { useLocation } from "react-router-dom";

const pageTitles = {
  "/hr": { title: "HR Dashboard" },
  "/sales": { title: "Sales Dashboard" },
  "/leads": { title: "Generated Leads" },
  "/monitoring": { title: "Monitoring Dashboard" },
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
        }
      : {
          title: "Group companies",
        }
    : pageTitles[pathname] ?? pageTitles["/sales"];

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-white/95 backdrop-blur">
      <div className="flex min-h-[72px] items-center justify-between gap-4 px-4 sm:px-7">
        <div className="flex min-w-0 items-center gap-3">
          <button
            aria-label="Open navigation"
            onClick={onOpenMobileMenu}
            className="rounded-lg p-2 text-slate-600 hover:bg-canvas lg:hidden"
          >
            <Menu size={19} />
          </button>
          <div className="min-w-0">
            <h1 className="text-[17px] font-semibold tracking-tight text-ink">
              {page.title}
            </h1>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-3">
          <button
            className="flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-ink"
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
