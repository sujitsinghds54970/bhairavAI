"use client";

import { useEffect, useState } from "react";
import { Bot } from "lucide-react";

interface BrandLogoProps {
  logoUrl: string | null | undefined;
  name: string;
  className: string;
  iconSize?: number;
}

export function BrandLogo({
  logoUrl,
  name,
  className,
  iconSize = 20,
}: BrandLogoProps): React.JSX.Element {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);

  useEffect(() => {
    setFailedUrl(null);
  }, [logoUrl]);

  return (
    <span className={`relative inline-grid shrink-0 place-items-center overflow-hidden ${className}`}>
      {logoUrl && failedUrl !== logoUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          key={logoUrl}
          src={logoUrl}
          alt={`${name} logo`}
          className="absolute inset-0 h-full w-full object-contain"
          onError={() => setFailedUrl(logoUrl)}
        />
      ) : (
        <Bot size={iconSize} aria-hidden="true" />
      )}
    </span>
  );
}
