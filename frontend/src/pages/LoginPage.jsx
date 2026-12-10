import { useState } from "react";
import { ArrowRight, Bot, Eye, EyeOff, LockKeyhole, Mail } from "lucide-react";
import { apiRequest } from "../services/api.js";

export default function LoginPage({ onAuthenticated }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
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
      onAuthenticated(session.username);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSubmitting(false);
    }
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
                OUTREACH WORKSPACE
              </span>
            </span>
          </div>

          <div className="relative my-12">
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/[0.07] px-3 py-1.5 text-[11px] font-medium text-blue-100">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
              YOUR SALES WORKSPACE
            </div>
            <h1 className="max-w-md text-4xl font-semibold leading-[1.12] tracking-tight lg:text-[42px]">
              Find the right leads. Build better conversations.
            </h1>
            <p className="mt-5 max-w-sm text-sm leading-6 text-blue-100/75">
              Research prospects, review campaign-ready drafts, and manage
              outreach from one focused workspace.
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
              <span>Designed for thoughtful, human-reviewed outreach</span>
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
              Welcome back
            </p>
            <h2 className="mt-2 text-[28px] font-semibold tracking-tight text-ink">
              Sign in to your workspace
            </h2>
            <p className="mt-2 text-sm leading-6 text-muted">
              Use your marketing team demo account to continue.
            </p>

            <form className="mt-8 space-y-5" onSubmit={handleSubmit}>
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
                    placeholder="marketing@demo.local"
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

            <p className="mt-7 border-t border-slate-100 pt-5 text-center text-[11px] leading-5 text-slate-400">
              Demo access is for local evaluation. Ask your workspace
              administrator for the login details.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}
