"use client";

import { useState } from "react";
import { Check, Clock3, X } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { submitApprovalDecision } from "@/lib/api";
import type { ApprovalRead, RiskLevel } from "@/lib/types";

interface ApprovalCardProps {
  approval: ApprovalRead;
  onDecision: (approval: ApprovalRead) => void;
  canApprove: boolean;
}

function payloadRisk(approval: ApprovalRead): RiskLevel {
  const value = approval.payload.risk_level;
  if (
    value === "critical" ||
    value === "high" ||
    value === "medium" ||
    value === "moderate" ||
    value === "low"
  ) {
    return value;
  }
  if (
    [
      "send_email",
      "gmail_send",
      "whatsapp_send",
      "calendar_create_event",
      "send_linkedin_message",
      "send_sms",
      "initiate_call",
    ].includes(approval.action_type)
  ) {
    return "high";
  }
  if (
    ["create_linkedin_post", "draft_email", "draft_whatsapp_reply"].includes(
      approval.action_type,
    )
  ) {
    return "medium";
  }
  return "moderate";
}

function displayValue(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

function actionLabel(actionType: string): string {
  const labels: Record<string, string> = {
    send_email: "Send email",
    email_send: "Send email",
    gmail_send: "Send Gmail message",
    draft_email: "Draft email",
    whatsapp_send: "Send WhatsApp message",
    draft_whatsapp_reply: "Draft WhatsApp reply",
    calendar_create_event: "Create calendar event",
    create_linkedin_post: "Publish LinkedIn post",
    send_linkedin_message: "Send LinkedIn message",
    send_sms: "Send SMS",
    initiate_call: "Initiate phone call",
    erp_write: "ERP record update",
  };
  return labels[actionType] ?? actionType.replaceAll("_", " ");
}

export function ApprovalCard({
  approval,
  onDecision,
  canApprove,
}: ApprovalCardProps): React.JSX.Element {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const risk = payloadRisk(approval);
  const priority = approval.payload.priority;
  const riskStyle = {
    critical: "border-red-500/30 bg-red-500/10 text-red-300",
    high: "border-red-500/30 bg-red-500/10 text-red-300",
    medium: "border-amber-500/30 bg-amber-500/10 text-amber-300",
    moderate: "border-amber-500/30 bg-amber-500/10 text-amber-300",
    low: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  }[risk];

  async function decide(decision: "approved" | "rejected"): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const updated = await submitApprovalDecision(approval.id, { decision });
      onDecision(updated);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not submit decision.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardContent className="pt-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-base font-semibold capitalize">{actionLabel(approval.action_type)}</p>
            <p className="mt-1 text-xs text-muted-foreground">Requested {new Date(approval.created_at).toLocaleString()}</p>
            {priority === "high" && (
              <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-amber-300">
                High-priority VIP contact
              </p>
            )}
          </div>
          <Badge className={riskStyle}>{risk} risk</Badge>
        </div>
        <div className="mt-4 space-y-2 rounded-lg border border-border bg-black/15 p-3">
          {Object.entries(approval.payload)
            .filter(([key]) => !key.startsWith("__") && key !== "tool_name")
            .map(([key, value]) => (
              <div key={key} className="grid grid-cols-[90px_1fr] gap-3 text-xs">
                <span className="capitalize text-muted-foreground">{key.replaceAll("_", " ")}</span>
                <span className="break-words text-foreground">{displayValue(value)}</span>
              </div>
            ))}
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Clock3 size={13} /> Pending your review
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="destructive" disabled={busy || !canApprove} onClick={() => void decide("rejected")}>
              <X size={14} /> Reject
            </Button>
            <Button size="sm" disabled={busy || !canApprove} onClick={() => void decide("approved")}>
              <Check size={14} /> Approve
            </Button>
          </div>
        </div>
        {error && <p role="alert" className="mt-3 text-xs text-red-300">{error}</p>}
      </CardContent>
    </Card>
  );
}
