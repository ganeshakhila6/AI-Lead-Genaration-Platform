import { useState } from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  LockKeyhole,
  Mail,
} from "lucide-react";
import { apiRequest } from "../services/api.js";
import sprintparkLogo from "../assets/sprintpark-logo.png";

export default function LoginPage({ onAuthenticated }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [workspace, setWorkspace] = useState("sales");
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
      if (session.role !== workspace) {
        await apiRequest({ method: "post", url: "/api/auth/logout" });
        setError(
          `This account belongs to the ${session.role === "hr" ? "HR" : "Sales"} workspace. Switch workspaces and try again.`,
        );
        return;
      }
      onAuthenticated(session.username, session.role);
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
        <section className="relative hidden flex-col justify-between overflow-hidden border-r border-slate-100 bg-[#f8fafc] p-10 text-ink md:flex lg:p-12">
          <div className="pointer-events-none absolute -right-24 top-28 h-72 w-72 rounded-full border border-slate-200/70" />
          <div className="pointer-events-none absolute -right-10 top-44 h-44 w-44 rounded-full border border-slate-200/70" />
          <div className="relative flex items-center">
            <img alt="SprintPark" className="h-auto w-[220px] object-contain" src={sprintparkLogo} />
          </div>

          <div className="relative my-12">
            <h1 className="max-w-md text-4xl font-semibold leading-[1.12] tracking-tight lg:text-[42px]">
              Find the right people for your team.
            </h1>
          </div>
          <div />
        </section>

        <section className="flex items-center justify-center px-6 py-10 sm:px-10 md:px-9 lg:px-12">
          <div className="w-full max-w-[360px]">
            <div className="mb-8 md:hidden">
              <img alt="SprintPark" className="h-auto w-[220px] object-contain" src={sprintparkLogo} />
            </div>
            <h2 className="mt-2 text-[28px] font-semibold tracking-tight text-ink">
              Sign in
            </h2>

            <div className="mt-6">
              <p className="mb-2 text-xs font-medium text-slate-700">
                Workspace
              </p>
              <div
                aria-label="Choose workspace"
                className="grid grid-cols-2 rounded-xl border border-slate-200 bg-slate-50 p-1"
                role="group"
              >
                {[{ id: "sales", label: "Sales" }, { id: "hr", label: "HR" }].map(
                  (option) => (
                    <button
                      aria-pressed={workspace === option.id}
                      className={`h-10 rounded-lg text-sm font-medium transition-colors ${
                        workspace === option.id
                          ? "bg-white text-brand-700 shadow-sm"
                          : "text-slate-500 hover:text-slate-800"
                      }`}
                      key={option.id}
                      onClick={() => {
                        setWorkspace(option.id);
                        setError("");
                      }}
                      type="button"
                    >
                      {option.label}
                    </button>
                  ),
                )}
              </div>
            </div>

            <form className="mt-6 space-y-4" onSubmit={handleSubmit}>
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
          </div>
        </section>
      </div>
    </main>
  );
}
