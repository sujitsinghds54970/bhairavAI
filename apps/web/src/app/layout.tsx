import type { Metadata } from "next";

import { AppShell } from "@/components/layout/AppShell";
import { BrandingProvider } from "@/components/layout/BrandingProvider";
import "./globals.css";

export const dynamic = "force-dynamic";

interface BrandingMetadata {
  agent_name: string;
  agent_description: string;
  favicon_url: string | null;
}

function isBrandingMetadata(value: unknown): value is BrandingMetadata {
  return (
    typeof value === "object" &&
    value !== null &&
    "agent_name" in value &&
    typeof value.agent_name === "string" &&
    "agent_description" in value &&
    typeof value.agent_description === "string" &&
    "favicon_url" in value &&
    (typeof value.favicon_url === "string" || value.favicon_url === null)
  );
}

export async function generateMetadata(): Promise<Metadata> {
  const apiBaseUrl =
    process.env.API_BASE_URL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8000";
  try {
    const url = new URL("/api/v1/branding/public", apiBaseUrl);
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`Brand metadata request failed (HTTP ${response.status}).`);
    }
    const value: unknown = await response.json();
    if (!isBrandingMetadata(value)) {
      throw new Error("Brand metadata response was invalid.");
    }
    return {
      title: `${value.agent_name} | Command Center`,
      description: value.agent_description,
      icons: value.favicon_url ? { icon: value.favicon_url } : undefined,
    };
  } catch (reason: unknown) {
    console.error("Could not load dynamic page metadata.", reason);
    return {
      title: "Bhairav | Command Center",
      description: "Human-governed executive AI command center",
    };
  }
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>): React.JSX.Element {
  return (
    <html lang="en" className="dark">
      <body>
        <BrandingProvider>
          <AppShell>{children}</AppShell>
        </BrandingProvider>
      </body>
    </html>
  );
}
