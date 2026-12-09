"use client";

import dynamic from "next/dynamic";

const BhairavAvatarCanvas = dynamic(() => import("./BhairavAvatarCanvas"), {
  ssr: false,
  loading: () => <div className="h-full w-full animate-pulse rounded-full bg-transparent" />,
});

interface BhairavAvatarProps {
  analyser?: AnalyserNode | null;
  audioElement?: HTMLAudioElement | null;
  className?: string;
}

export function BhairavAvatar({
  analyser = null,
  audioElement = null,
  className,
}: BhairavAvatarProps): React.JSX.Element {
  return (
    <div className={className} role="img" aria-label="Animated digital presence of Bhairav">
      <BhairavAvatarCanvas analyser={analyser} audioElement={audioElement} />
    </div>
  );
}
