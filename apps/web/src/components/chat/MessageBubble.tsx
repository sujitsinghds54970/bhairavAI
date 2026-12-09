"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import { Check, Copy, LoaderCircle, ThumbsDown, ThumbsUp, Volume2, VolumeX } from "lucide-react";
import remarkGfm from "remark-gfm";
import { apiFetch, responseError, type FeedbackRating } from "@/lib/api";

interface MessageBubbleProps {
  content: string;
  isStreaming?: boolean;
  variant?: "default" | "public";
  canSpeak?: boolean;
  onFeedback?: (rating: FeedbackRating) => Promise<void>;
}

const markdownComponents: Components = {
  a: ({ children, href }) => (
    <a
      className="text-teal-300 underline decoration-teal-300/40 underline-offset-2 hover:text-teal-200"
      href={href}
      rel="noopener noreferrer"
      target="_blank"
    >
      {children}
    </a>
  ),
  blockquote: ({ children }) => (
    <blockquote className="my-3 border-l-2 border-teal-300/60 pl-4 text-foreground/80">
      {children}
    </blockquote>
  ),
  code: ({ children, className }) => (
    <code
      className={`${className ?? ""} rounded-md bg-white/[0.07] px-1.5 py-0.5 font-mono text-[0.92em] text-teal-100`}
    >
      {children}
    </code>
  ),
  h1: ({ children }) => (
    <h1 className="mb-2 mt-4 text-xl font-semibold tracking-tight first:mt-0">
      {children}
    </h1>
  ),
  h2: ({ children }) => (
    <h2 className="mb-2 mt-3 text-lg font-semibold tracking-tight first:mt-0">
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mb-1.5 mt-3 text-base font-semibold first:mt-0">{children}</h3>
  ),
  h4: ({ children }) => (
    <h4 className="mb-1.5 mt-3 text-sm font-semibold first:mt-0">{children}</h4>
  ),
  h5: ({ children }) => (
    <h5 className="mb-1.5 mt-2 text-sm font-semibold first:mt-0">{children}</h5>
  ),
  h6: ({ children }) => (
    <h6 className="mb-1.5 mt-2 text-xs font-semibold uppercase tracking-wide first:mt-0">
      {children}
    </h6>
  ),
  hr: () => <hr className="my-3 border-white/10" />,
  li: ({ children }) => <li className="my-0.5 pl-1">{children}</li>,
  ol: ({ children }) => (
    <ol className="my-2 list-decimal space-y-0.5 pl-6 marker:text-teal-200/80">
      {children}
    </ol>
  ),
  p: ({ children }) => (
    <p className="mb-2 text-sm leading-6 last:mb-0">{children}</p>
  ),
  pre: ({ children }) => (
    <pre className="my-3 max-w-full overflow-x-auto rounded-xl border border-white/10 bg-black/30 p-3 text-xs leading-5 [&>code]:bg-transparent [&>code]:px-0 [&>code]:py-0">
      {children}
    </pre>
  ),
  strong: ({ children }) => (
    <strong className="font-semibold text-foreground">{children}</strong>
  ),
  table: ({ children }) => (
    <div className="my-3 max-w-full overflow-x-auto rounded-xl border border-white/10">
      <table className="w-full border-collapse text-left text-sm">{children}</table>
    </div>
  ),
  tbody: ({ children }) => (
    <tbody className="divide-y divide-white/[0.07]">{children}</tbody>
  ),
  td: ({ children }) => (
    <td className="min-w-28 px-2.5 py-1.5 align-top leading-5">{children}</td>
  ),
  th: ({ children }) => (
    <th className="whitespace-nowrap bg-white/[0.05] px-2.5 py-1.5 font-semibold text-foreground">
      {children}
    </th>
  ),
  ul: ({ children }) => (
    <ul className="my-2 list-disc space-y-0.5 pl-6 marker:text-teal-200/80">
      {children}
    </ul>
  ),
};

function normalizeMarkdown(content: string): string {
  return content
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) =>
      /^\s*\|.*\|\s*$/.test(line)
        ? line.replace(/<br\s*\/?>/gi, " · ")
        : line.replace(/<br\s*\/?>/gi, "\n"),
    )
    .join("\n");
}

export function MessageBubble({
  content,
  isStreaming = false,
  variant = "default",
  canSpeak = true,
  onFeedback,
}: MessageBubbleProps): React.JSX.Element {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [speechBusy, setSpeechBusy] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [feedbackRecorded, setFeedbackRecorded] = useState(false);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);

  useEffect(() => () => {
    audioRef.current?.pause();
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
  }, []);

  async function copyResponse(): Promise<void> {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setCopyFailed(false);
    } catch {
      setCopied(false);
      setCopyFailed(true);
    }
  }

  async function sendFeedback(rating: "positive" | "negative"): Promise<void> {
    if (!onFeedback || feedbackBusy || feedbackRecorded) return;
    setFeedbackBusy(true);
    setFeedbackError(null);
    try {
      await onFeedback(rating);
      setFeedbackRecorded(true);
    } catch (reason: unknown) {
      setFeedbackError(
        reason instanceof Error ? reason.message : "Could not save your feedback.",
      );
    } finally {
      setFeedbackBusy(false);
    }
  }

  async function speakResponse(): Promise<void> {
    setSpeechError(null);
    if (audioRef.current && !audioRef.current.paused) {
      audioRef.current.pause();
      setSpeaking(false);
      return;
    }

    setSpeechBusy(true);
    try {
      if (!audioRef.current) {
        const response = await apiFetch(
          "/api/v1/tts/speak",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: content }),
          },
          false,
        );
        if (!response.ok) throw new Error(await responseError(response));
        audioUrlRef.current = URL.createObjectURL(await response.blob());
        audioRef.current = new Audio(audioUrlRef.current);
        audioRef.current.onended = () => setSpeaking(false);
      } else {
        audioRef.current.currentTime = 0;
      }
      await audioRef.current.play();
      setSpeaking(true);
    } catch (reason: unknown) {
      setSpeaking(false);
      setSpeechError(reason instanceof Error ? reason.message : "Could not play speech.");
    } finally {
      setSpeechBusy(false);
    }
  }

  return (
    <div className={`min-w-0 ${variant === "public" ? "max-w-[78ch]" : ""}`}>
      {variant === "public" && (
        <div className="mb-3 flex min-h-7 items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs font-semibold tracking-wide text-foreground/75">
            <span aria-hidden="true">✨</span>
            <span>Bhairav AI</span>
          </div>
          {!isStreaming && (
            <button
              type="button"
              onClick={() => void copyResponse()}
              aria-label={copied ? "Response copied" : "Copy response"}
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-muted-foreground transition hover:bg-white/[0.06] hover:text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300"
            >
              {copied ? (
                <Check aria-hidden="true" size={14} />
              ) : (
                <Copy aria-hidden="true" size={14} />
              )}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          )}
        </div>
      )}
      <div className="break-words text-sm leading-6">
        <ReactMarkdown components={markdownComponents} remarkPlugins={[remarkGfm]}>
          {normalizeMarkdown(content)}
        </ReactMarkdown>
        {isStreaming && (
          <span
            aria-label="Response streaming"
            className="ml-1 inline-block h-4 w-1 animate-pulse rounded-full bg-primary align-middle"
          />
        )}
      </div>
      {canSpeak && !isStreaming && content.trim() && (
        <div className="mt-2 flex items-center gap-2">
          <button
            type="button"
            onClick={() => void speakResponse()}
            disabled={speechBusy}
            aria-label={speaking ? "Stop reading response aloud" : "Read response aloud"}
            title={speaking ? "Stop reading aloud" : "Read response aloud"}
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-muted-foreground transition hover:bg-white/[0.06] hover:text-foreground disabled:opacity-50"
          >
            {speechBusy ? (
              <LoaderCircle aria-hidden="true" className="animate-spin" size={15} />
            ) : speaking ? (
              <VolumeX aria-hidden="true" size={15} />
            ) : (
              <Volume2 aria-hidden="true" size={15} />
            )}
            <span>{speaking ? "Stop" : "Listen"}</span>
          </button>
          {speechError && (
            <p className="text-xs text-rose-300" role="alert">{speechError}</p>
          )}
        </div>
      )}
      {copyFailed && (
        <p className="mt-1 text-xs text-rose-300" role="status">
          Could not copy this response.
        </p>
      )}
      {onFeedback && !isStreaming && (
        <div className="mt-3 flex items-center gap-2">
          {feedbackRecorded ? (
            <p className="text-xs text-muted-foreground" role="status">Thanks for the feedback.</p>
          ) : (
            <>
              <span className="text-xs text-muted-foreground">Helpful?</span>
              <button
                type="button"
                aria-label="This response was helpful"
                disabled={feedbackBusy}
                onClick={() => void sendFeedback("positive")}
                className="rounded-md p-1.5 text-muted-foreground transition hover:bg-white/[0.07] hover:text-emerald-200 disabled:opacity-50"
              >
                <ThumbsUp size={14} />
              </button>
              <button
                type="button"
                aria-label="This response was not helpful"
                disabled={feedbackBusy}
                onClick={() => void sendFeedback("negative")}
                className="rounded-md p-1.5 text-muted-foreground transition hover:bg-white/[0.07] hover:text-rose-200 disabled:opacity-50"
              >
                <ThumbsDown size={14} />
              </button>
            </>
          )}
          {feedbackError && <p className="text-xs text-rose-300" role="alert">{feedbackError}</p>}
        </div>
      )}
    </div>
  );
}
