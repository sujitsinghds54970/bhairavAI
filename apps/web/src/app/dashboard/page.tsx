import Link from "next/link";

export default function DashboardPage(): React.JSX.Element {
  return (
    <main className="min-h-screen bg-slate-950 px-6 py-10 text-slate-50">
      <div className="mx-auto max-w-6xl space-y-6">
        <header className="flex flex-col gap-4 border-b border-white/10 pb-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.28em] text-teal-300">
              Command Center
            </p>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight">Bhairav Executive Console</h1>
          </div>
          <div className="flex items-center gap-3">
            <Link className="rounded-lg border border-teal-400/40 px-3 py-2 text-sm text-teal-200 hover:bg-teal-400/10" href="/chat">
              Open Chat
            </Link>
            <Link className="rounded-lg bg-teal-300 px-3 py-2 text-sm font-semibold text-slate-950 hover:bg-teal-200" href="/approvals">
              Approvals
            </Link>
            <Link className="rounded-lg border border-white/15 px-3 py-2 text-sm text-slate-200 hover:bg-white/5" href="/admin">
              Public Admin
            </Link>
          </div>
        </header>

        <section className="grid gap-4 md:grid-cols-3">
          <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
            <p className="text-xs uppercase tracking-[0.24em] text-slate-400">Status</p>
            <h2 className="mt-4 text-3xl font-semibold text-emerald-300">Operational</h2>
            <p className="mt-2 text-sm text-slate-300">Supervisor and private workflows are ready.</p>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
            <p className="text-xs uppercase tracking-[0.24em] text-slate-400">Focus</p>
            <h2 className="mt-4 text-3xl font-semibold text-sky-300">Owner</h2>
            <p className="mt-2 text-sm text-slate-300">The private CEO workspace remains available.</p>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
            <p className="text-xs uppercase tracking-[0.24em] text-slate-400">Access</p>
            <h2 className="mt-4 text-3xl font-semibold text-violet-300">Secure</h2>
            <p className="mt-2 text-sm text-slate-300">Authenticated executive tools remain protected.</p>
          </div>
        </section>

        <section className="rounded-2xl border border-white/10 bg-gradient-to-br from-slate-900 to-slate-950 p-6">
          <p className="text-xs uppercase tracking-[0.22em] text-teal-300">Overview</p>
          <h2 className="mt-3 text-2xl font-semibold">Private dashboard</h2>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-300">
            This is the owner-only workspace. Public users continue to see the landing experience while the Super CEO remains in the secure command center.
          </p>
        </section>
      </div>
    </main>
  );
}
