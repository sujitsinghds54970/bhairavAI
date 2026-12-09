"use client";

import { createContext, useContext, useEffect, useState } from "react";

import { fetchPublicBranding, type PublicBranding } from "@/lib/api";

const BrandingContext = createContext<PublicBranding | null>(null);

export function useBranding(): PublicBranding | null {
  return useContext(BrandingContext);
}

function toHslChannels(hex: string): string {
  const red = Number.parseInt(hex.slice(1, 3), 16) / 255;
  const green = Number.parseInt(hex.slice(3, 5), 16) / 255;
  const blue = Number.parseInt(hex.slice(5, 7), 16) / 255;
  const maximum = Math.max(red, green, blue);
  const minimum = Math.min(red, green, blue);
  const difference = maximum - minimum;
  const lightness = (maximum + minimum) / 2;
  let hue = 0;
  let saturation = 0;
  if (difference !== 0) {
    saturation = difference / (1 - Math.abs(2 * lightness - 1));
    if (maximum === red) hue = ((green - blue) / difference) % 6;
    else if (maximum === green) hue = (blue - red) / difference + 2;
    else hue = (red - green) / difference + 4;
    hue *= 60;
    if (hue < 0) hue += 360;
  }
  return `${Math.round(hue)} ${Math.round(saturation * 100)}% ${Math.round(lightness * 100)}%`;
}

function relativeLuminance(hex: string): number {
  const channels = [1, 3, 5].map((offset) => {
    const channel = Number.parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
}

export function applyBranding(background: string, primary: string, accent: string): void {
  const root = document.documentElement;
  root.style.setProperty("--background", toHslChannels(background));
  root.style.setProperty(
    "--foreground",
    relativeLuminance(background) > 0.42 ? "222 47% 11%" : "210 20% 93%",
  );
  root.style.setProperty("--primary", toHslChannels(primary));
  root.style.setProperty("--accent", toHslChannels(accent));
  root.style.setProperty("--brand-background", background);
  root.style.setProperty("--brand-primary", primary);
  root.style.setProperty("--brand-accent", accent);
  root.style.setProperty(
    "--brand-primary-foreground",
    relativeLuminance(primary) > 0.42 ? "#0B0D11" : "#FFFFFF",
  );
}

export function BrandingProvider({
  children,
}: Readonly<{ children: React.ReactNode }>): React.JSX.Element {
  const [branding, setBranding] = useState<PublicBranding | null>(null);

  useEffect(() => {
    let active = true;
    const loadBranding = async (): Promise<void> => {
      try {
        const settings = await fetchPublicBranding();
        if (active) {
          setBranding(settings);
          applyBranding(
            settings.background_color,
            settings.primary_color,
            settings.accent_color,
          );
          document.title = `${settings.agent_name} | Command Center`;
          const description = document.querySelector<HTMLMetaElement>(
            'meta[name="description"]',
          );
          if (description) description.content = settings.agent_description;
          if (settings.favicon_url) {
            const iconUrl = new URL(settings.favicon_url, window.location.origin).toString();
            const icons = document.querySelectorAll<HTMLLinkElement>('link[rel~="icon"]');
            if (icons.length) {
              icons.forEach((icon) => {
                icon.href = iconUrl;
              });
            } else {
              const icon = document.createElement("link");
              icon.rel = "icon";
              icon.href = iconUrl;
              document.head.append(icon);
            }
          }
        }
      } catch (reason: unknown) {
        console.error("Could not load the current brand colors.", reason);
      }
    };
    void loadBranding();
    window.addEventListener("brand-settings-updated", loadBranding);
    return () => {
      active = false;
      window.removeEventListener("brand-settings-updated", loadBranding);
    };
  }, []);

  return <BrandingContext.Provider value={branding}>{children}</BrandingContext.Provider>;
}
