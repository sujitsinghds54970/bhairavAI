"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BrainCircuit,
  CheckCheck,
  CreditCard,
  Database,
  LayoutDashboard,
  MessageSquare,
  Settings2,
  Shield,
  Users,
  UserRound,
} from "lucide-react";

import { ErpConnectionModal } from "@/components/erp/ErpConnectionModal";
import { BrandLogo } from "@/components/layout/BrandLogo";
import { useBranding } from "@/components/layout/BrandingProvider";
import { authFetch, fetchCurrentUser } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CurrentUser } from "@/lib/types";

const navigation = [
  { label: "Dashboard", href: "/", icon: LayoutDashboard },
  { label: "Chat", href: "/chat", icon: MessageSquare },
  { label: "Approvals", href: "/approvals", icon: CheckCheck },
  { label: "Memory", href: "/memory", icon: BrainCircuit },
];

export function Sidebar(): React.JSX.Element {
  const pathname = usePathname();
  const router = useRouter();
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [erpModalOpen, setErpModalOpen] = useState(false);
  const [deploymentMode, setDeploymentMode] = useState<"personal" | "saas" | null>(null);
  const branding = useBranding();

  useEffect(() => {
    let active = true;
    const loadUser = async (): Promise<void> => {
      try {
        const statusResponse = await authFetch("/status", { cache: "no-store" });
        if (!statusResponse.ok) throw new Error("Could not load deployment settings.");
        const status: unknown = await statusResponse.json();
        if (
          typeof status === "object" &&
          status !== null &&
          "deployment_mode" in status &&
          (status.deployment_mode === "personal" || status.deployment_mode === "saas")
        ) {
          if (active) setDeploymentMode(status.deployment_mode);
        }
        const user = await fetchCurrentUser();
        if (active) {
          if (active) setCurrentUser(user);
          if (
            active &&
            (pathname.startsWith("/admin") || pathname.startsWith("/audit")) &&
            user.role !== "OWNER" &&
            user.role !== "ADMIN"
          ) {
            router.replace("/");
          }
        }
      } catch {
        if (active) setCurrentUser(null);
      }
    };
    void loadUser();
    const handleTenantChange = (): void => {
      void loadUser();
    };
    window.addEventListener("tenant-changed", handleTenantChange);
    return () => {
      active = false;
      window.removeEventListener("tenant-changed", handleTenantChange);
    };
  }, [pathname, router]);

  const canManageTenant = currentUser?.role === "OWNER" || currentUser?.role === "ADMIN";
  const baseNavigation = deploymentMode === "saas"
    ? [...navigation, { label: "Billing", href: "/billing", icon: CreditCard }]
    : navigation;
  const visibleNavigation = canManageTenant
    ? [
        ...baseNavigation,
        { label: "Admin", href: "/admin/users", icon: Users },
        { label: "Audit", href: "/audit", icon: Shield },
        ...(currentUser?.role === "OWNER"
          ? [
              { label: "Owner settings", href: "/owner/settings", icon: Settings2 },
              { label: "Plans & billing", href: "/owner/settings/billing", icon: CreditCard },
              { label: "User management", href: "/owner/users", icon: Users },
              { label: "Profile settings", href: "/owner/profile", icon: UserRound },
            ]
          : []),
      ]
    : baseNavigation;

  return (
    <>
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-64 border-r border-border bg-black/20 px-4 py-6 backdrop-blur-xl md:flex md:flex-col">
        <Link href="/" className="mb-10 flex items-center gap-3 px-2">
          <BrandLogo
            logoUrl={branding?.logo_url}
            name={branding?.agent_name || "Bhairav"}
            className="h-10 w-10 rounded-xl bg-primary/15 text-primary"
            iconSize={23}
          />
          <span>
            <span className="block text-sm font-semibold tracking-wide">
              {(branding?.agent_name || "BHAIRAV").toUpperCase()}
            </span>
            <span className="block text-xs text-muted-foreground">EXECUTIVE SYSTEM</span>
          </span>
        </Link>
        <div className="mb-3 px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-muted-foreground">
          Workspace
        </div>
        <nav className="space-y-1">
          {visibleNavigation.map(({ label, href, icon: Icon }) => {
            const active = pathname === href || (href !== "/" && pathname.startsWith(href));
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors",
                  active
                    ? "bg-primary/10 font-medium text-teal-300"
                    : "text-muted-foreground hover:bg-white/5 hover:text-foreground",
                )}
              >
                <Icon size={17} />
                {label}
              </Link>
            );
          })}
        </nav>
        {deploymentMode === "personal" && <button
          type="button"
          onClick={() => setErpModalOpen(true)}
          className="mt-4 flex w-full items-center gap-3 rounded-lg border border-teal-400/25 bg-teal-400/[0.08] px-3 py-2.5 text-left text-sm font-medium text-teal-200 transition-colors hover:border-teal-300/50 hover:bg-teal-400/[0.14]"
        >
          <Database size={17} />
          ERP Connection
        </button>}
        <div className="mt-auto rounded-xl border border-border bg-white/[0.03] p-4">
          <div className="mb-2 flex items-center gap-2 text-xs font-medium">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            Governance active
          </div>
          <p className="text-xs leading-relaxed text-muted-foreground">
            Consequential actions pause for your approval.
          </p>
        </div>
      </aside>
      <nav
        aria-label="Primary navigation"
        className={cn(
          "fixed inset-x-0 bottom-0 z-20 grid border-t border-border bg-background/95 px-2 py-2 backdrop-blur-xl md:hidden",
          visibleNavigation.length > 7
            ? "grid-cols-8"
            : visibleNavigation.length > 5
            ? "grid-cols-7"
            : visibleNavigation.length > 4
              ? "grid-cols-6"
              : "grid-cols-5",
        )}
      >
        {visibleNavigation.map(({ label, href, icon: Icon }) => {
          const active = pathname === href || (href !== "/" && pathname.startsWith(href));
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex flex-col items-center gap-1 rounded-lg py-1.5 text-[10px]",
                active ? "text-teal-300" : "text-muted-foreground",
              )}
            >
              <Icon size={18} />
              {label}
            </Link>
          );
        })}
        {deploymentMode === "personal" && <button
          type="button"
          onClick={() => setErpModalOpen(true)}
          className="flex flex-col items-center gap-1 rounded-lg py-1.5 text-[10px] text-teal-300"
        >
          <Database size={18} />
          ERP
        </button>}
      </nav>
      {deploymentMode === "personal" && <ErpConnectionModal
        open={erpModalOpen}
        canManage={currentUser?.role === "OWNER" || currentUser?.role === "ADMIN"}
        onClose={() => setErpModalOpen(false)}
      />}
    </>
  );
}
