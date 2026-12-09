"use client";

import {
  Activity,
  Calculator,
  ClipboardList,
  Code2,
  Palette,
  Search,
  ShieldCheck,
  Stethoscope,
  UserRound,
  Workflow,
} from "lucide-react";

import { Card } from "@/components/ui/card";

const agents = [
  { id: "personal_assistant", label: "Personal Assistant", icon: UserRound },
  { id: "finance_agent", label: "Finance", icon: Calculator },
  { id: "research_agent", label: "Research", icon: Search },
  { id: "operations_agent", label: "Operations", icon: ClipboardList },
  { id: "tech_data_agent", label: "Tech & Data", icon: Code2 },
  { id: "creative_agent", label: "Creative", icon: Palette },
  { id: "business_ops_agent", label: "Business Ops", icon: Workflow },
  { id: "expert_agent", label: "Experts", icon: Stethoscope },
  { id: "verification_agent", label: "Verification", icon: ShieldCheck },
] as const;

interface AgentStatusGridProps {
  activeAgent: string | null;
  completedAgents: string[];
  activeTool: string | null;
}

export function AgentStatusGrid({
  activeAgent,
  completedAgents = [],
  activeTool,
}: AgentStatusGridProps): React.JSX.Element {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        {agents.map(({ id, label, icon: Icon }) => {
          const working = activeAgent === id;
          const completed = completedAgents.includes(id);
          return (
            <Card
              key={id}
              className={`flex items-center gap-2 px-3 py-2 ${
                working ? "border-teal-400/40 bg-teal-400/[0.07]" : ""
              }`}
            >
              <Icon size={15} className={working ? "text-teal-300" : "text-muted-foreground"} />
              <span className="min-w-0 flex-1 truncate text-xs">{label}</span>
              <span
                className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9px] ${
                  working
                    ? "bg-teal-400/10 text-teal-200"
                    : completed
                      ? "bg-emerald-500/10 text-emerald-300"
                      : "bg-white/5 text-muted-foreground"
                }`}
              >
                {working ? (
                  <Activity size={11} className="animate-pulse" aria-label="Working" />
                ) : completed ? (
                  "Done"
                ) : (
                  "Ready"
                )}
              </span>
            </Card>
          );
        })}
      </div>
      {activeTool && (
        <Card className="border-teal-400/20 bg-teal-400/[0.04] px-4 py-3" role="status">
          <p className="text-xs font-medium text-teal-200">{activeTool}</p>
        </Card>
      )}
    </div>
  );
}
