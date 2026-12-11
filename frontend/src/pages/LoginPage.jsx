import { useState } from "react";
import {
  ArrowRight,
  Bot,
  BriefcaseBusiness,
  Eye,
  EyeOff,
  LockKeyhole,
  Mail,
  UsersRound,
} from "lucide-react";
import { apiRequest } from "../services/api.js";

const demoAccounts = {
  sales: {
    label: "Sales workspace",
    username: "marketing@demo.local",
    password: "WelcomeDemo2026!",
    description: "Prospecting and outreach",
  },
  hr: {
    label: "HR workspace",
    username: "hr@demo.local",
    password: "HireDemo2026!",
    description: "Hiring and candidate search",
  },
};

export default function LoginPage({ onAuthenticated }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [selectedAccount, setSelectedAccount] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const session = await apiRequest({
        method: "post",
        url: "/api/auth/login",
        data: { username, password },
      });
      onAuthenticated(session.username, session.role);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSubmitting(false);
    }
  }

  function chooseAccount(account) {
    const credentials = demoAccounts[account];
    setSelectedAccount(account);
    setUsername(credentials.username);
    setPassword(credentials.password);
    setError("");
  }

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-[#f4f7fc] px-4 py-10">
      <div className="pointer-events-none absolute -left-32 -top-32 h-96 w-96 rounded-full bg-blue-200/40 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-40 -right-20 h-[28rem] w-[28rem] rounded-full bg-indigo-200/40 blur-3xl" />
      <div className="relative grid w-full max-w-[980px] overflow-hidden rounded-[28px] border border-white/80 bg-white shadow-[0_32px_100px_-40px_rgba(27,48,88,0.35)] md:min-h-[590px] md:grid-cols-[1.05fr_0.95fr]">
        <section className="relative hidden flex-col justify-between overflow-hidden bg-[#142b55] p-10 text-white md:flex lg:p-12">
          <div className="pointer-events-none absolute -right-24 top-28 h-72 w-72 rounded-full border border-white/10" />
          <div className="pointer-events-none absolute -right-10 top-44 h-44 w-44 rounded-full border border-white/10" />
          <div className="relative flex items-center gap-3">
            <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-white/10 ring-1 ring-white/15">
              <Bot size={24} />
            </span>
            <span>
              <span className="block text-sm font-semibold tracking-wide">
                AI Sales Agent
              </span>
              <span className="mt-0.5 block text-[10px] font-medium tracking-[0.2em] text-blue-200">
                SALES + TALENT WORKSPACE
              </span>
            </span>
          </div>

          <div className="relative my-12">
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.07] px-3 py-1.5 text-[11px] font-medium text-blue-100">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
              SALES + HR WORKSPACES
            </div>
            <h1 className="max-w-md text-4xl font-semibold leading-[1.12] tracking-tight lg:text-[42px]">
              Find the right people for your team.
            </h1>
            <p className="mt-5 max-w-sm text-sm leading-6 text-blue-100/75">
              Switch between sales prospecting and HR hiring tools from one
              focused workspace.
            </p>
            <div className="mt-9 flex items-center gap-3 text-xs text-blue-100/70">
              <span className="flex -space-x-2">
                {["M", "S", "A"].map((letter, index) => (
                  <span
                    className={`flex h-8 w-8 items-center justify-center rounded-full border-2 border-[#142b55] text-[10px] font-semibold text-white ${
                      ["bg-sky-500", "bg-violet-500", "bg-emerald-500"][index]
                    }`}
                    key={letter}
                  >
                    {letter}
                  </span>
                ))}
              </span>
              <span>Built for thoughtful, human-reviewed decisions</span>
            </div>
          </div>

          <p className="relative text-[10px] tracking-wide text-blue-100/45">
            AI LEAD GENERATION PLATFORM
          </p>
        </section>

        <section className="flex items-center justify-center px-6 py-10 sm:px-10 md:px-9 lg:px-12">
          <div className="w-full max-w-[360px]">
            <div className="mb-8 md:hidden">
              <span className="inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-brand-600 text-white">
                <Bot size={24} />
              </span>
            </div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-brand-600">
              WELCOME BACK
            </p>
            <h2 className="mt-2 text-[28px] font-semibold tracking-tight text-ink">
              Choose your workspace
            </h2>
            <p className="mt-2 text-sm leading-6 text-muted">
              Select an account to fill its demo login details.
            </p>

            <div
              aria-label="Choose account type"
              className="mt-5 grid grid-cols-2 gap-3"
            >
              {Object.entries(demoAccounts).map(([account, details]) => {
                const AccountIcon =
                  account === "hr" ? UsersRound : BriefcaseBusiness;
                const isSelected = selectedAccount === account;
                return (
                  <button
                    aria-pressed={isSelected}
                    className={`rounded-xl border p-3 text-left transition focus:outline-none focus:ring-4 focus:ring-brand-100 ${
                      isSelected
                        ? "border-brand-500 bg-brand-50 ring-2 ring-brand-100"
                        : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
                    }`}
                    key={account}
                    onClick={() => chooseAccount(account)}
                    type="button"
                  >
                    <span
                      className={`flex h-9 w-9 items-center justify-center rounded-lg ${
                        isSelected
                          ? "bg-brand-600 text-white"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      <AccountIcon size={17} />
                    </span>
                    <span className="mt-3 block text-xs font-semibold text-ink">
                      {details.label}
                    </span>
                    <span className="mt-1 block text-[10px] leading-4 text-muted">
                      {details.description}
                    </span>
                    <span className="mt-2 block truncate text-[9px] text-slate-400">
                      {details.username}
                    </span>
                  </button>
                );
              })}
            </div>

            <form className="mt-5 space-y-4" onSubmit={handleSubmit}>
              <label className="block">
                <span className="mb-2 block text-xs font-medium text-slate-700">
                  Email or username
                </span>
                <span className="relative block">
                  <Mail
                    aria-hidden="true"
                    className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                    size={17}
                  />
                  <input
                    autoComplete="username"
                    autoFocus
                    className="h-12 w-full rounded-xl border border-slate-200 bg-white pl-10 pr-3 text-sm text-ink outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                    onChange={(event) => setUsername(event.target.value)}
                    placeholder="Choose a workspace or enter username"
                    required
                    type="text"
                    value={username}
                  />
                </span>
              </label>

              <label className="block">
                <span className="mb-2 block text-xs font-medium text-slate-700">
                  Password
                </span>
                <span className="relative block">
                  <LockKeyhole
                    aria-hidden="true"
                    className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                    size={17}
                  />
                  <input
                    autoComplete="current-password"
                    className="h-12 w-full rounded-xl border border-slate-200 bg-white pl-10 pr-11 text-sm text-ink outline-none transition placeholder:text-slate-400 focus:border-brand-500 focus:ring-4 focus:ring-brand-100"
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder="Enter your password"
                    required
                    type={showPassword ? "text" : "password"}
                    value={password}
                  />
                  <button
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:text-slate-700"
                    onClick={() => setShowPassword((visible) => !visible)}
                    type="button"
                  >
                    {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                  </button>
                </span>
              </label>

              {error && (
                <p
                  aria-live="polite"
                  className="rounded-lg border border-rose-100 bg-rose-50 px-3 py-2.5 text-xs leading-5 text-rose-700"
                  role="alert"
                >
                  {error}
                </p>
              )}

              <button
                className="flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-brand-600 px-4 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(37,99,235,0.75)] transition hover:bg-brand-700 focus:outline-none focus:ring-4 focus:ring-brand-200 disabled:cursor-not-allowed disabled:opacity-60"
                disabled={submitting}
                type="submit"
              >
                {submitting ? "Signing in…" : "Sign in"}
                {!submitting && <ArrowRight size={17} />}
              </button>
            </form>

            <p className="mt-5 border-t border-slate-100 pt-4 text-center text-[10px] leading-5 text-slate-400">
              Demo accounts are for local evaluation only. Replace their
              credentials before sharing access.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}
