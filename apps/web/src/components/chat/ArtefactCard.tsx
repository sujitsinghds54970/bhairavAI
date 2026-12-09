"use client";

import { Download } from "lucide-react";

import { Card } from "@/components/ui/card";
import type { ChatArtifact } from "@/lib/types";

function artifactUrl(artifact: ChatArtifact): string {
  if (artifact.data_base64) {
    return `data:${artifact.mime_type};base64,${artifact.data_base64}`;
  }
  if (artifact.file_url?.startsWith("https://")) {
    return artifact.file_url;
  }
  return "";
}

export function ArtefactCard({ artifact }: { artifact: ChatArtifact }): React.JSX.Element {
  const url = artifactUrl(artifact);
  const fileType = artifact.file_type ?? artifact.mime_type;
  const isImage = fileType.startsWith("image/") && Boolean(url);
  const isVideo = fileType === "video/mp4" && Boolean(url);
  const isAudio = fileType.startsWith("audio/") && Boolean(url);
  return (
    <Card className="mt-3 overflow-hidden border-fuchsia-400/20 bg-black/20 p-3">
      {isImage && (
        // Generated images are data URLs from the sandbox, not remote image sources.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={url}
          alt={artifact.filename}
          className="mb-3 max-h-80 max-w-full rounded-lg object-contain"
        />
      )}
      {isVideo && (
        <video
          src={url}
          controls
          preload="metadata"
          className="mb-3 max-h-96 max-w-full rounded-lg"
        >
          Your browser does not support MP4 video playback.
        </video>
      )}
      {isAudio && (
        <audio
          src={url}
          controls
          preload="metadata"
          className="mb-3 w-full"
        >
          Your browser does not support audio playback.
        </audio>
      )}
      {url && (
        <a
          href={url}
          download={artifact.filename}
          className="inline-flex items-center gap-2 text-xs font-medium text-fuchsia-200 hover:text-fuchsia-100"
        >
          <Download size={14} /> Download {artifact.filename}
        </a>
      )}
    </Card>
  );
}
