"use client";

import Image from "next/image";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  Check,
  AudioLines,
  ImagePlus,
  LoaderCircle,
  Mic,
  MicOff,
  Pencil,
  Send,
  ShieldAlert,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";

import { ArtefactCard } from "@/components/chat/ArtefactCard";
import { ChatInput } from "@/components/chat/ChatInput";
import { MessageBubble } from "@/components/chat/MessageBubble";
import { AgentStatusGrid } from "@/components/agents/AgentStatusGrid";
import { BhairavAvatar } from "@/components/avatar/BhairavAvatar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import { useVoiceChat } from "@/hooks/useVoiceChat";
import { useVoiceAssistantContext } from "@/components/voice/VoiceAssistantProvider";
import {
  getDocumentUploadStatus,
  resolveActiveTenantId,
  submitApprovalDecision,
  submitChatFeedback,
  synthesizeSpeech,
  uploadDocument,
  type FeedbackRating,
} from "@/lib/api";
import type { ChatArtifact, ChatInterrupt, ChatMessage } from "@/lib/types";

interface ChatWindowProps {
  messages: ChatMessage[];
  streamingMessageId: string | null;
  busy: boolean;
  error: string | null;
  interrupt: ChatInterrupt | null;
  activeAgent: string | null;
  completedAgents: string[];
  activeTool: string | null;
  conversationId: string | null;
  artifacts: ChatArtifact[];
  onConversationIdChange: (conversationId: string) => void;
  onDocumentIndexed: (conversationId: string, notice: string) => void;
  onSend: (
    message: string,
    businessId: string,
    imageData?: string,
    signal?: AbortSignal,
  ) => Promise<string | null>;
  onEditMessage: (
    messageId: string,
    message: string,
    businessId: string,
    imageData?: string,
  ) => Promise<string | null>;
  onInterruptResolved: () => void;
}

function describeAction(interrupt: ChatInterrupt): string {
  const action = interrupt.action.replaceAll("_", " ");
  const details = Object.entries(interrupt.payload)
    .filter(([key]) => !key.startsWith("__") && key !== "tool_name")
    .map(([key, value]) => `${key}: ${String(value)}`)
    .join(" · ");
  return details ? `${action} — ${details}` : action;
}

export function ChatWindow({
  messages,
  streamingMessageId,
  busy,
  error,
  interrupt,
  activeAgent,
  completedAgents,
  activeTool,
  conversationId,
  artifacts,
  onConversationIdChange,
  onDocumentIndexed,
  onSend,
  onEditMessage,
  onInterruptResolved,
}: ChatWindowProps): React.JSX.Element {
  const [businessId, setBusinessId] = useState("");
  const [decisionBusy, setDecisionBusy] = useState(false);
  const [decisionError, setDecisionError] = useState<string | null>(null);
  const [generatingImage, setGeneratingImage] = useState(false);
  const [documentBusy, setDocumentBusy] = useState(false);
  const [documentStatus, setDocumentStatus] = useState<string | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [imageData, setImageData] = useState<string | null>(null);
  const [imageName, setImageName] = useState("");
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const [audioElement, setAudioElement] = useState<HTMLAudioElement | null>(null);
  const realtimeVoice = useVoiceChat();
  const speech = useSpeechRecognition();
  const alwaysListeningVoice = useVoiceAssistantContext();
  const stopRealtimeVoice = realtimeVoice.stop;
  const audioContextRef = useRef<AudioContext | null>(null);
  const audioElementRef = useRef<HTMLAudioElement | null>(null);
  const chatRequestControllerRef = useRef<AbortController | null>(null);
  const voiceEnabledRef = useRef(false);

  useEffect(
    () => () => {
      stopRealtimeVoice();
      chatRequestControllerRef.current?.abort();
      audioElementRef.current?.pause();
      if (audioElementRef.current) {
        URL.revokeObjectURL(audioElementRef.current.src);
      }
      window.speechSynthesis?.cancel();
      void audioContextRef.current?.close();
    },
    [stopRealtimeVoice],
  );

  async function sendMessage(
    message: string,
    selectedBusinessId: string,
    selectedImageData?: string,
  ): Promise<string | null> {
    chatRequestControllerRef.current?.abort();
    const controller = new AbortController();
    chatRequestControllerRef.current = controller;
    const isImageGenerationRequest =
      /\b(?:create|make|generate|draw|design|produce)\b.{0,80}\bimage\b/i.test(message);
    setGeneratingImage(isImageGenerationRequest);
    const timeout = window.setTimeout(
      () => controller.abort(new Error("Chat request timed out after 180 seconds.")),
      180_000,
    );
    try {
      return await onSend(message, selectedBusinessId, selectedImageData, controller.signal);
    } finally {
      window.clearTimeout(timeout);
      setGeneratingImage(false);
      if (chatRequestControllerRef.current === controller) {
        chatRequestControllerRef.current = null;
      }
    }
  }

  async function toggleVoice(): Promise<void> {
    if (realtimeVoice.status !== "idle") {
      setVoiceError("Stop the real-time conversation before enabling voice responses.");
      return;
    }
    if (voiceEnabledRef.current) {
      voiceEnabledRef.current = false;
      setVoiceEnabled(false);
      audioElementRef.current?.pause();
      if (audioElementRef.current) {
        audioElementRef.current.currentTime = 0;
        URL.revokeObjectURL(audioElementRef.current.src);
        audioElementRef.current = null;
      }
      window.speechSynthesis?.cancel();
      setSpeaking(false);
      setAnalyser(null);
      setAudioElement(null);
      return;
    }

    try {
      const context = audioContextRef.current ?? new window.AudioContext();
      audioContextRef.current = context;
      await context.resume();
      voiceEnabledRef.current = true;
      setVoiceEnabled(true);
      setVoiceError(null);
      if (!("speechSynthesis" in window)) {
        setVoiceError("Browser speech fallback is unavailable in this browser.");
      }
      const latestAssistantMessage = [...messages]
        .reverse()
        .find((message) => message.role === "assistant" && message.content.trim());
      if (!busy && latestAssistantMessage) {
        await speakResponse(latestAssistantMessage.content);
      }
    } catch (reason: unknown) {
      setVoiceError(
        reason instanceof Error ? reason.message : "Audio playback could not be started.",
      );
    }
  }

  async function toggleRealtimeVoice(): Promise<void> {
    if (realtimeVoice.status !== "idle") {
      realtimeVoice.stop();
      return;
    }
    if (speech.listening) speech.stop();
    setVoiceError(null);
    voiceEnabledRef.current = false;
    setVoiceEnabled(false);
    audioElementRef.current?.pause();
    window.speechSynthesis?.cancel();
    setSpeaking(false);
    try {
      const tenantId = await resolveActiveTenantId();
      await realtimeVoice.start(tenantId);
    } catch (reason: unknown) {
      setVoiceError(
        reason instanceof Error ? reason.message : "Realtime voice conversation could not start.",
      );
    }
  }

  async function speakResponse(text: string): Promise<void> {
    if (!voiceEnabledRef.current || !text.trim()) return;

    const context = audioContextRef.current;
    if (!context) return;
    const nextAnalyser = context.createAnalyser();
    nextAnalyser.fftSize = 64;
    nextAnalyser.connect(context.destination);
    setAnalyser(nextAnalyser);
    const responseText = text.trim();
    let remaining = responseText;
    let spokenCharacters = 0;

    try {
      while (remaining && voiceEnabledRef.current) {
        let chunk = remaining.slice(0, 3900);
        if (remaining.length > chunk.length) {
          const sentenceBoundary = Math.max(
            chunk.lastIndexOf(". "),
            chunk.lastIndexOf("? "),
            chunk.lastIndexOf("! "),
          );
          const wordBoundary = chunk.lastIndexOf(" ");
          const boundary = sentenceBoundary > 0 ? sentenceBoundary + 1 : wordBoundary;
          if (boundary > 0) chunk = chunk.slice(0, boundary);
        }
        remaining = remaining.slice(chunk.length).trimStart();

        const audio = await synthesizeSpeech(chunk);
        if (!voiceEnabledRef.current) break;
        const audioUrl = URL.createObjectURL(audio);
        const audioElement = new Audio(audioUrl);
        audioElementRef.current = audioElement;
        setAudioElement(audioElement);
        const source = context.createMediaElementSource(audioElement);
        source.connect(nextAnalyser);
        setSpeaking(true);
        await new Promise<void>((resolve, reject) => {
          audioElement.onended = () => {
            source.disconnect();
            URL.revokeObjectURL(audioUrl);
            if (audioElementRef.current === audioElement) audioElementRef.current = null;
            setAudioElement(null);
            resolve();
          };
          audioElement.onerror = () => {
            source.disconnect();
            URL.revokeObjectURL(audioUrl);
            if (audioElementRef.current === audioElement) audioElementRef.current = null;
            setAudioElement(null);
            reject(new Error("The generated speech audio could not be played."));
          };
          void audioElement.play().catch(() => {
            source.disconnect();
            URL.revokeObjectURL(audioUrl);
            if (audioElementRef.current === audioElement) audioElementRef.current = null;
            setAudioElement(null);
            reject(new Error("Browser playback was blocked. Turn Voice Off and On, then retry."));
          });
        });
        spokenCharacters += chunk.length;
      }
    } catch (reason: unknown) {
      if (!voiceEnabledRef.current) return;
      if (!("speechSynthesis" in window)) {
        setVoiceError(
          reason instanceof Error
            ? `OpenAI speech failed: ${reason.message}`
            : "OpenAI speech failed and browser speech is unavailable.",
        );
        return;
      }
      setVoiceError("OpenAI speech is unavailable; reading this response with your device voice.");
      try {
        await speakWithBrowser(responseText.slice(spokenCharacters).trim() || responseText);
      } catch (fallbackReason: unknown) {
        setVoiceError(
          fallbackReason instanceof Error
            ? `Device voice could not read this response: ${fallbackReason.message}`
            : "Device voice could not read this response.",
        );
      }
    } finally {
      setSpeaking(false);
      setAnalyser(null);
      setAudioElement(null);
    }
  }

  async function speakWithBrowser(text: string): Promise<void> {
    const speech = window.speechSynthesis;
    if (!speech) throw new Error("This browser does not support speech playback.");

    const voices = speech.getVoices();
    const preferredVoice = voices.find((voice) =>
      /(?:alex|daniel|david|fred|male|rishi)/i.test(voice.name),
    );
    const utterances: string[] = [];
    let chunk = "";
    for (const word of text.split(/\s+/)) {
      if (chunk && `${chunk} ${word}`.length > 220) {
        utterances.push(chunk);
        chunk = word;
      } else {
        chunk = chunk ? `${chunk} ${word}` : word;
      }
    }
    if (chunk) utterances.push(chunk);

    setSpeaking(true);
    for (const part of utterances) {
      if (!voiceEnabledRef.current) break;
      await new Promise<void>((resolve, reject) => {
        const utterance = new SpeechSynthesisUtterance(part);
        utterance.lang = "en-US";
        utterance.rate = 0.94;
        utterance.pitch = 0.84;
        if (preferredVoice) utterance.voice = preferredVoice;
        utterance.onend = () => resolve();
        utterance.onerror = (event) => {
          if (event.error === "canceled" || event.error === "interrupted") resolve();
          else reject(new Error(`Speech playback error: ${event.error}`));
        };
        speech.speak(utterance);
      });
    }
  }

  async function handleDocumentSelected(file: File): Promise<void> {
    if (!businessId.trim()) {
      setVoiceError("Enter a business ID before uploading a document.");
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      setVoiceError("Documents must be 25 MB or smaller.");
      return;
    }
    setDocumentBusy(true);
    setVoiceError(null);
    setDocumentStatus("Parsing document…");
    try {
      const upload = await uploadDocument(file, businessId.trim(), conversationId);
      onConversationIdChange(upload.conversation_id);
      let completed = false;
      for (let attempt = 0; attempt < 300; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1_000));
        const status = await getDocumentUploadStatus(upload.job_id);
        if (status.status === "completed") {
          const notice = status.notice ?? `Document ${file.name} uploaded and indexed successfully.`;
          setDocumentStatus(notice);
          onDocumentIndexed(upload.conversation_id, notice);
          completed = true;
          break;
        }
        if (status.status === "failed") {
          throw new Error(status.error ?? "Document parsing or indexing failed.");
        }
      }
      if (!completed) throw new Error("Document parsing is taking too long. Check the API logs.");
    } catch (reason: unknown) {
      const message = reason instanceof Error ? reason.message : "Document upload failed.";
      setDocumentStatus(null);
      setVoiceError(message);
    } finally {
      setDocumentBusy(false);
    }
  }

  async function handleImageSelected(file: File): Promise<void> {
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      setVoiceError("Choose a JPEG, PNG, or WebP image.");
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      setVoiceError("Image must be 8 MB or smaller.");
      return;
    }
    setVoiceError(null);
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === "string") resolve(reader.result);
          else reject(new Error("Could not read the selected image."));
        };
        reader.onerror = () => reject(new Error("Could not read the selected image."));
        reader.readAsDataURL(file);
      });
      setImageData(dataUrl);
      setImageName(file.name);
    } catch (reason: unknown) {
      setVoiceError(
        reason instanceof Error ? reason.message : "Could not read the selected image.",
      );
    }
  }

  async function submitMessage(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const message = draft.trim() || (imageData ? "Please describe and analyze this image." : "");
    if (!message || busy || Boolean(interrupt)) return;
    const originalMessage = editingMessageId
      ? messages.find((item) => item.id === editingMessageId)
      : undefined;
    const response = editingMessageId
      ? await onEditMessage(
          editingMessageId,
          message,
          businessId.trim(),
          imageData ?? undefined,
        )
      : await sendMessage(message, businessId.trim(), imageData ?? undefined);
    if (!response) return;
    if (editingMessageId && conversationId) {
      try {
        await submitChatFeedback({
          conversationId,
          prompt: originalMessage?.content ?? message,
          response,
          rating: "edited",
          editedResponse: message,
        });
      } catch (reason: unknown) {
        setVoiceError(
          reason instanceof Error
            ? `Message updated, but the edit feedback could not be saved: ${reason.message}`
            : "Message updated, but the edit feedback could not be saved.",
        );
      }
    }
    if (response) await speakResponse(response);
    setDraft("");
    setImageData(null);
    setImageName("");
    setEditingMessageId(null);
  }

  async function decide(decision: "approved" | "rejected"): Promise<void> {
    if (!interrupt) return;
    setDecisionBusy(true);
    setDecisionError(null);
    try {
      await submitApprovalDecision(interrupt.approvalId, { decision });
      onInterruptResolved();
    } catch (reason: unknown) {
      setDecisionError(reason instanceof Error ? reason.message : "Could not submit the decision.");
    } finally {
      setDecisionBusy(false);
    }
  }

  function toggleSpeechTyping(): void {
    setVoiceError(null);
    if (speech.listening) {
      speech.stop();
      return;
    }
    speech.start(draft, setDraft);
  }

  async function sendMessageFeedback(
    messageIndex: number,
    rating: FeedbackRating,
  ): Promise<void> {
    const promptMessage = messages
      .slice(0, messageIndex)
      .reverse()
      .find((message) => message.role === "user");
    if (!conversationId || !promptMessage) {
      throw new Error("Feedback is only available for saved conversations.");
    }
    const response = messages[messageIndex]?.content;
    if (!response) throw new Error("The response is no longer available.");
    await submitChatFeedback({
      conversationId,
      prompt: promptMessage.content,
      response,
      rating,
    });
  }

  const latestAssistantMessage = [...messages]
    .reverse()
    .find((message) => message.role === "assistant");

  return (
    <Card className="relative flex min-h-[min(76vh,820px)] flex-col overflow-hidden border-white/[0.08] bg-slate-950/75 shadow-[0_24px_100px_-40px_rgba(20,184,166,0.2)] backdrop-blur-2xl">
      <div className="pointer-events-none absolute inset-0 z-0 opacity-40">
        <BhairavAvatar
          analyser={alwaysListeningVoice.analyser ?? analyser}
          audioElement={audioElement}
          className={`h-full w-full ${
            alwaysListeningVoice.status === "speaking"
              ? "drop-shadow-[0_0_22px_rgba(56,189,248,0.5)]"
              : ""
          }`}
        />
      </div>
      <div className="relative z-10 flex min-h-[min(76vh,820px)] flex-col">
      <div className="flex items-center justify-between border-b border-white/[0.07] bg-white/[0.025] px-5 py-4 sm:px-7">
        <div>
          <h2 className="text-sm font-semibold">Bhairav Assistant</h2>
          <p className="mt-1 text-xs text-muted-foreground">Supervisor · Memory-aware · Approval-governed</p>
        </div>
        <div className="flex items-center gap-3">
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-pressed={realtimeVoice.status !== "idle"}
            aria-label={
              realtimeVoice.status === "idle"
                ? "Start voice conversation"
                : "Stop voice conversation"
            }
            onClick={() => void toggleRealtimeVoice()}
            className={
              realtimeVoice.status !== "idle"
                ? "border-violet-300/40 bg-violet-300/[0.12] text-violet-100"
                : "border-white/[0.09] bg-white/[0.025] text-muted-foreground"
            }
          >
            {realtimeVoice.status === "idle" ? <Mic size={15} /> : <MicOff size={15} />}
            {realtimeVoice.status === "connecting"
              ? "Connecting…"
              : realtimeVoice.status === "speaking"
                ? "Speaking · Stop"
                : realtimeVoice.status === "listening"
                  ? "Listening · Stop"
                  : "Voice Conversation"}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            aria-pressed={voiceEnabled}
            aria-label={`Turn voice responses ${voiceEnabled ? "off" : "on"}`}
            onClick={() => void toggleVoice()}
            className={voiceEnabled
              ? "border-teal-300/30 bg-teal-300/[0.08] text-teal-100"
              : "border-white/[0.09] bg-white/[0.025] text-muted-foreground"}
          >
            {voiceEnabled ? <Volume2 size={15} /> : <VolumeX size={15} />}
            Voice {voiceEnabled ? "On" : "Off"}
          </Button>
          <span
            className={`rounded-full border px-2.5 py-1 text-[10px] ${
              realtimeVoice.status === "listening"
                ? "animate-pulse border-violet-400/30 bg-violet-500/[0.1] text-violet-200"
                : realtimeVoice.status === "speaking" || speaking
                  ? "border-emerald-500/20 bg-emerald-500/[0.07] text-emerald-300"
                  : "border-white/[0.08] bg-white/[0.03] text-muted-foreground"
            }`}
          >
            {realtimeVoice.status === "listening"
              ? "LISTENING"
              : realtimeVoice.status === "speaking" || speaking
                ? "SPEAKING"
                : realtimeVoice.status === "connecting"
                  ? "CONNECTING"
                  : "READY"}
          </span>
        </div>
      </div>

      <div className="border-b border-white/[0.07] px-4 py-3 sm:px-6">
        <AgentStatusGrid
          activeAgent={activeAgent}
          completedAgents={completedAgents}
          activeTool={activeTool}
        />
      </div>

      <div className="relative z-10 flex-1 space-y-6 overflow-y-auto bg-[radial-gradient(ellipse_at_top,rgba(20,184,166,0.035),transparent_58%)] p-5 sm:p-7">
        {(realtimeVoice.transcripts.length > 0 || realtimeVoice.liveTranscript) && (
          <section
            aria-label="Voice conversation transcript"
            className="space-y-2 rounded-xl border border-violet-400/15 bg-violet-400/[0.04] p-3"
          >
            <p className="text-[10px] font-semibold uppercase tracking-wider text-violet-200">
              Live voice transcript
            </p>
            {[...realtimeVoice.transcripts, ...(realtimeVoice.liveTranscript ? [realtimeVoice.liveTranscript] : [])]
              .slice(-8)
              .map((item, index) => (
                <p key={`${item.role}-${index}`} className="text-xs leading-relaxed text-foreground/90">
                  <span className="mr-2 font-semibold text-muted-foreground">
                    {item.role === "user" ? "You" : "Bhairav"}
                  </span>
                  {item.text}
                </p>
              ))}
          </section>
        )}
        {messages.length === 0 && (
          <div className="mx-auto mt-14 max-w-md text-center">
            <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl border border-teal-500/20 bg-teal-500/10 text-teal-300">
              <ShieldAlert size={22} />
            </div>
            <h3 className="text-lg font-medium">How can I help you today?</h3>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
              Ask about your operations or give Bhairav a task. Actions with external impact will wait for your approval.
            </p>
          </div>
        )}
        {messages.map((message, index) => (
          <div
            key={message.id}
            className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`max-w-[88%] rounded-2xl border px-4 py-3 text-sm leading-6 shadow-lg ${
                message.role === "user"
                  ? "whitespace-pre-wrap rounded-br-md border-teal-300/10 bg-teal-400/[0.11] text-foreground backdrop-blur-xl"
                  : "rounded-bl-md border-white/[0.07] bg-white/[0.035] text-foreground backdrop-blur-xl"
              }`}
            >
              <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                {message.role === "user" ? "You" : "Bhairav"}
              </p>
              {message.imageData && (
                <Image
                  src={message.imageData}
                  alt="Image attached to your message"
                  width={480}
                  height={360}
                  unoptimized
                  className="mb-2 max-h-72 w-auto rounded-lg border border-white/10 object-contain"
                />
              )}
              {message.role === "assistant" ? (
                <>
                  <MessageBubble
                    content={message.content}
                    isStreaming={streamingMessageId === message.id}
                    onFeedback={
                      conversationId
                        ? (rating) => sendMessageFeedback(index, rating)
                        : undefined
                    }
                  />
                </>
              ) : (
                <>
                  <div className="whitespace-pre-wrap">{message.content}</div>
                  {!busy && (
                    <button
                      type="button"
                      onClick={() => {
                        setDraft(message.content);
                        setEditingMessageId(message.id);
                        setImageData(message.imageData ?? null);
                        setImageName(message.imageData ? "Existing attachment" : "");
                      }}
                      className="mt-2 inline-flex items-center gap-1.5 text-xs text-muted-foreground transition hover:text-teal-200"
                      aria-label="Edit message"
                    >
                      <Pencil size={12} /> Edit
                    </button>
                  )}
                </>
              )}
              {speaking &&
                message.role === "assistant" &&
                message.id === latestAssistantMessage?.id && (
                  <AudioLines
                    aria-label="Bhairav is speaking"
                    className="ml-2 inline-block animate-pulse text-teal-300"
                    size={16}
                  />
                )}
            </div>
          </div>
        ))}
        {busy && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <LoaderCircle size={14} className="animate-spin" />
            {generatingImage ? "Generating image…" : "Bhairav is working…"}
          </div>
        )}
        {interrupt && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/[0.06] p-4">
            <div className="flex items-start gap-3">
              <ShieldAlert size={18} className="mt-0.5 shrink-0 text-amber-300" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-amber-100">
                  Bhairav needs your approval to execute {interrupt.action.replaceAll("_", " ")}
                </p>
                <p className="mt-2 break-words text-xs leading-relaxed text-muted-foreground">
                  {describeAction(interrupt)}
                </p>
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button size="sm" disabled={decisionBusy} onClick={() => void decide("approved")}>
                    <Check size={14} /> Approve
                  </Button>
                  <Button size="sm" variant="destructive" disabled={decisionBusy} onClick={() => void decide("rejected")}>
                    <X size={14} /> Reject
                  </Button>
                </div>
                {decisionError && <p role="alert" className="mt-3 text-xs text-red-300">{decisionError}</p>}
              </div>
            </div>
          </div>
        )}
        {error && <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">{error}</p>}
        {(voiceError || realtimeVoice.error || speech.error) && (
          <p
            role="alert"
            className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300"
          >
            {voiceError ?? realtimeVoice.error ?? speech.error}
          </p>
        )}
      </div>

      <div className="relative z-10 border-t border-white/[0.08] bg-black/20 p-4 sm:p-5">
        <div className="mb-3">
          <Input
            aria-label="Business ID for memory context"
            value={businessId}
            onChange={(event) => setBusinessId(event.target.value)}
            placeholder="Optional business ID for memory context"
            className="h-8 border-white/[0.07] bg-white/[0.025] px-3 text-xs focus-visible:ring-0"
          />
        </div>
        {imageData && (
          <div className="mb-3 flex items-center justify-between rounded-xl border border-teal-300/10 bg-teal-300/[0.05] px-3 py-2 text-xs text-teal-100">
            <span className="flex min-w-0 items-center gap-2">
              <ImagePlus size={14} />
              <span className="truncate">{imageName}</span>
            </span>
            <Button
              type="button"
              size="icon"
              variant="ghost"
              aria-label="Remove attached image"
              className="h-7 w-7"
              onClick={() => {
                setImageData(null);
                setImageName("");
              }}
            >
              <X size={14} />
            </Button>
          </div>
        )}
        <form onSubmit={(event) => void submitMessage(event)}>
          {editingMessageId && (
            <div className="mb-2 flex items-center justify-between text-xs text-teal-200">
              <span>Editing your message</span>
              <button
                type="button"
                onClick={() => {
                  setEditingMessageId(null);
                  setDraft("");
                  setImageData(null);
                  setImageName("");
                }}
                className="text-muted-foreground hover:text-foreground"
              >
                Cancel
              </button>
            </div>
          )}
          <label htmlFor="chat-message" className="sr-only">Message Bhairav</label>
          <textarea
            id="chat-message"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            rows={3}
            maxLength={20_000}
            placeholder="Type a command or ask Bhairav anything…"
            disabled={busy || Boolean(interrupt)}
            className="w-full resize-y rounded-xl border border-white/[0.09] bg-white/[0.035] px-4 py-3 text-sm text-foreground shadow-inner outline-none transition placeholder:text-muted-foreground/70 focus:border-teal-300/30 focus:ring-2 focus:ring-teal-300/10 disabled:opacity-60"
          />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <ChatInput
                disabled={busy || documentBusy || Boolean(interrupt)}
                documentStatus={documentStatus}
                onImageSelected={(file) => void handleImageSelected(file)}
                onDocumentSelected={(file) => void handleDocumentSelected(file)}
                onCreateArtifact={() => setDraft("Create a graph or presentation about ")}
              />
              <Button
                type="button"
                size="icon"
                variant="outline"
                aria-label={speech.listening ? "Stop live speech typing" : "Type by speaking"}
                aria-pressed={speech.listening}
                title={
                  speech.supported
                    ? speech.listening ? "Stop live speech typing" : "Type by speaking"
                    : "Live speech typing is not supported in this browser"
                }
                disabled={
                  busy ||
                  Boolean(interrupt) ||
                  !speech.supported ||
                  realtimeVoice.status !== "idle"
                }
                onClick={toggleSpeechTyping}
                className={
                  speech.listening
                    ? "animate-pulse border-red-300/30 bg-red-400/10 text-red-200"
                    : "border-white/[0.09] bg-white/[0.025] text-muted-foreground"
                }
              >
                {speech.listening ? <MicOff size={16} /> : <Mic size={16} />}
              </Button>
            </div>
            <Button
              type="submit"
              size="sm"
              disabled={
                busy ||
                Boolean(interrupt) ||
                speech.listening ||
                (!draft.trim() && !imageData)
              }
              className="min-w-28 shadow-lg shadow-teal-900/20"
            >
              {busy ? <LoaderCircle size={15} className="animate-spin" /> : <Send size={15} />}
              {busy ? "Working…" : editingMessageId ? "Update & resend" : "Send"}
            </Button>
          </div>
        </form>
        {(busy || Boolean(interrupt) || speech.listening) && (
          <p className="mt-2 text-center text-xs text-muted-foreground">
            {speech.listening
              ? "Listening · speech is transcribed into the message field."
              : interrupt
                ? "Resolve the approval above to continue."
                : "Bhairav is responding…"}
          </p>
        )}
        {artifacts.map((artifact, index) => (
          <ArtefactCard
            key={`${artifact.filename}-${index}`}
            artifact={artifact}
          />
        ))}
        <p className="mt-2 text-center text-[10px] text-muted-foreground">
          Enter to send · Shift + Enter for a new line · Images are sent securely for analysis.
        </p>
      </div>
      </div>
    </Card>
  );
}
