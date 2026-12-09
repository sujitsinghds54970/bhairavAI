"use client";

import { FormEvent, useState } from "react";
import { BrainCircuit, Search, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { searchMemories, uploadMemory } from "@/lib/api";
import type { MemoryResult } from "@/lib/types";

export default function MemoryPage(): React.JSX.Element {
  const [businessId, setBusinessId] = useState("");
  const [query, setQuery] = useState("");
  const [documentText, setDocumentText] = useState("");
  const [results, setResults] = useState<MemoryResult[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleSearch(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!businessId.trim() || !query.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      setResults(await searchMemories(query.trim(), businessId.trim()));
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not search business memory.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!businessId.trim() || !documentText.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const response = await uploadMemory(documentText.trim(), businessId.trim());
      setNotice(`Stored ${response.stored_count} memory chunk${response.stored_count === 1 ? "" : "s"}.`);
      setDocumentText("");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not upload business memory.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">Long-term context</p>
        <h1 className="text-3xl font-semibold tracking-tight">Business Memory</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Search indexed business knowledge or add context Bhairav can use in future conversations.
        </p>
      </div>

      <div className="max-w-xl">
        <label htmlFor="business-id" className="mb-2 block text-xs font-medium text-muted-foreground">
          Business ID
        </label>
        <Input
          id="business-id"
          value={businessId}
          onChange={(event) => setBusinessId(event.target.value)}
          placeholder="Your business UUID"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Search memory</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleSearch(event)} className="space-y-3">
              <Input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Ask about a policy, decision, or past event" />
              <Button type="submit" disabled={busy || !businessId.trim() || !query.trim()}>
                <Search size={15} /> Search
              </Button>
            </form>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Add business context</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={(event) => void handleUpload(event)} className="space-y-3">
              <textarea
                aria-label="Business memory content"
                value={documentText}
                onChange={(event) => setDocumentText(event.target.value)}
                placeholder="Paste a business rule, decision, or document excerpt…"
                rows={4}
                className="w-full resize-y rounded-lg border border-border bg-black/20 px-3 py-2 text-sm text-foreground outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-primary"
              />
              <Button type="submit" disabled={busy || !businessId.trim() || !documentText.trim()}>
                <Upload size={15} /> Add to memory
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {busy && <p className="text-sm text-muted-foreground">Working with business memory…</p>}
      {error && <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">{error}</p>}
      {notice && <p role="status" className="rounded-lg border border-emerald-500/20 bg-emerald-500/[0.06] p-3 text-sm text-emerald-300">{notice}</p>}
      {results.length > 0 && (
        <section className="space-y-3">
          <h2 className="flex items-center gap-2 text-sm font-medium">
            <BrainCircuit size={16} className="text-teal-300" /> Relevant memories
          </h2>
          {results.map((result) => (
            <Card key={result.id}>
              <CardContent className="pt-4">
                <p className="whitespace-pre-wrap text-sm leading-relaxed">{result.content}</p>
                <p className="mt-3 text-[11px] text-muted-foreground">
                  Relevance {Math.round(result.score * 100)}% · {new Date(result.created_at).toLocaleDateString()}
                </p>
              </CardContent>
            </Card>
          ))}
        </section>
      )}
      {!busy && results.length === 0 && query.trim() && !error && (
        <p className="text-sm text-muted-foreground">No matching memories found for this business.</p>
      )}
    </div>
  );
}
