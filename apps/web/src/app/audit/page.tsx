"use client";

import { useCallback, useEffect, useState } from "react";
import { LoaderCircle, RefreshCw, Shield } from "lucide-react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { fetchCurrentUser, fetchExecutionTraces } from "@/lib/api";
import type { ExecutionTrace } from "@/lib/types";

function readText(value: unknown): string {
  if (typeof value === "string") return value;
  if (value === null || value === undefined) return "";
  return JSON.stringify(value, null, 2);
}

function readCount(value: unknown): string {
  return typeof value === "number" ? value.toLocaleString() : "Unavailable";
}

function formatCost(value: unknown): string {
  return typeof value === "number" ? `$${value.toFixed(6)}` : "Unavailable";
}

export default function AuditPage(): React.JSX.Element {
  const router = useRouter();
  const [traces, setTraces] = useState<ExecutionTrace[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const user = await fetchCurrentUser();
      if (user.role !== "OWNER" && user.role !== "ADMIN") {
        router.replace("/");
        return;
      }
      setTraces(await fetchExecutionTraces());
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load execution traces.");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    void refresh();
    window.addEventListener("tenant-changed", refresh);
    return () => window.removeEventListener("tenant-changed", refresh);
  }, [refresh]);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">
            Tenant observability
          </p>
          <h1 className="text-3xl font-semibold tracking-tight">Execution traces</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Recent agent routing, tool activity, model usage, and outcomes for the selected tenant.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void refresh()} disabled={loading}>
          <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
        </Button>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-300">
          {error}
        </p>
      )}

      {loading ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-muted-foreground">
          <LoaderCircle size={16} className="animate-spin" /> Loading traces…
        </div>
      ) : traces.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            No traces have been recorded for this tenant yet.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {traces.map((trace) => (
            <Card key={trace.id}>
              <CardHeader className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <span className="mt-0.5 rounded-lg border border-teal-500/20 bg-teal-500/10 p-2 text-teal-300">
                    <Shield size={16} />
                  </span>
                  <div>
                    <h2 className="font-medium">Execution {trace.id.slice(0, 8)}</h2>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {new Date(trace.created_at).toLocaleString()} · Requester {trace.requested_by_id.slice(0, 8)}
                    </p>
                  </div>
                </div>
                <span className="rounded-full border border-border px-2.5 py-1 text-[10px] uppercase tracking-wide">
                  {trace.status}
                </span>
              </CardHeader>
              <CardContent className="space-y-5">
                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Agents and verification
                  </h3>
                  {trace.reasoning_steps.length > 0 ? (
                    <ol className="space-y-2 border-l border-border pl-4">
                      {trace.reasoning_steps.map((step, index) => {
                        const agent = readText(step.agent) || "Workflow";
                        const description =
                          readText(step.step) ||
                          readText(step.event) ||
                          readText(step.checks) ||
                          "Workflow event";
                        return (
                          <li key={`${trace.id}-step-${index}`} className="text-sm">
                            <span className="font-medium">{agent.replaceAll("_", " ")}</span>
                            <span className="ml-2 text-muted-foreground">{description}</span>
                          </li>
                        );
                      })}
                    </ol>
                  ) : (
                    <p className="text-sm text-muted-foreground">No agent steps were captured.</p>
                  )}
                </section>

                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Tool calls ({trace.tool_calls.length})
                  </h3>
                  {trace.tool_calls.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No tools were called.</p>
                  ) : (
                    <div className="space-y-2">
                      {trace.tool_calls.map((call, index) => (
                        <details key={`${trace.id}-tool-${index}`} className="rounded-lg border border-border p-3">
                          <summary className="cursor-pointer text-sm">
                            <span className="font-medium">{readText(call.tool) || "Tool"}</span>
                            <span className="ml-2 text-xs text-muted-foreground">
                              {readText(call.status)} · {readText(call.latency_ms)} ms
                            </span>
                          </summary>
                          <dl className="mt-3 grid gap-3 text-xs">
                            <div>
                              <dt className="text-muted-foreground">Input</dt>
                              <dd className="mt-1 whitespace-pre-wrap break-words">{readText(call.input)}</dd>
                            </div>
                            <div>
                              <dt className="text-muted-foreground">Output</dt>
                              <dd className="mt-1 whitespace-pre-wrap break-words">{readText(call.output ?? call.error)}</dd>
                            </div>
                          </dl>
                        </details>
                      ))}
                    </div>
                  )}
                </section>

                <section>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Language model calls ({trace.llm_calls.length})
                  </h3>
                  {trace.llm_calls.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No model calls were captured.</p>
                  ) : (
                    <div className="space-y-2">
                      {trace.llm_calls.map((call, index) => (
                        <details key={`${trace.id}-llm-${index}`} className="rounded-lg border border-border p-3">
                          <summary className="cursor-pointer text-sm">
                            <span className="font-medium">{readText(call.model) || "Unknown model"}</span>
                            <span className="ml-2 text-xs text-muted-foreground">
                              {readText(call.latency_ms)} ms · {readCount(call.total_tokens)} tokens ·{" "}
                              {formatCost(call.estimated_cost_usd)}
                              {call.cost_status === "estimated" ? " estimated" : " cost"}
                            </span>
                          </summary>
                          <dl className="mt-3 grid gap-3 text-xs">
                            <div>
                              <dt className="text-muted-foreground">Prompt</dt>
                              <dd className="mt-1 whitespace-pre-wrap break-words">{readText(call.prompt)}</dd>
                            </div>
                            <div>
                              <dt className="text-muted-foreground">Response</dt>
                              <dd className="mt-1 whitespace-pre-wrap break-words">{readText(call.response ?? call.error)}</dd>
                            </div>
                          </dl>
                        </details>
                      ))}
                    </div>
                  )}
                </section>

                <section className="rounded-lg border border-border bg-black/10 p-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Final outcome
                  </h3>
                  <p className="mt-2 whitespace-pre-wrap text-sm">
                    {trace.final_outcome || trace.error_message || "No final response was recorded."}
                  </p>
                </section>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
