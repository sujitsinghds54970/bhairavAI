"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AudioLines,
  EyeOff,
  FileText,
  LoaderCircle,
  MessageSquare,
  Mic,
  MicOff,
  Paperclip,
  Plus,
  Send,
  Share2,
  X,
} from "lucide-react";

import { MessageBubble } from "@/components/chat/MessageBubble";
import { BhairavAvatar } from "@/components/avatar/BhairavAvatar";
import { BrandLogo } from "@/components/layout/BrandLogo";
import { PublicAccountMenu } from "@/components/public/PublicAccountMenu";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import { useVoiceChat } from "@/hooks/useVoiceChat";
import {
  apiFetch,
  authFetch,
  createSharedConversation,
  extractPublicDocument,
  fetchChatHistory,
  fetchChatHistoryThread,
  fetchPublicBranding,
  fetchSubscriptionPlans,
  createPlanCheckout,
  resolveActiveTenantId,
  responseError,
  submitChatFeedback,
  type PublicBranding,
  type FeedbackRating,
} from "@/lib/api";
import {
  DEFAULT_PUBLIC_CHAT_PREFERENCES,
  PUBLIC_CHAT_PREFERENCES_KEY,
  parsePublicChatPreferences,
  type PublicChatPreferences,
} from "@/lib/public-chat-preferences";
import type { ChatHistoryItem, SubscriptionPlan } from "@/lib/types";

interface PublicArtifact {
  filename: string;
  mime_type: string;
  data_base64: string;
}

interface PublicMessage {
  id: string;
  role: "assistant" | "user";
  content: string;
  image_data?: string;
  attachments?: string[];
  artifacts?: PublicArtifact[];
}

const SUGGESTIONS = [
  "Create an image of a futuristic lab",
  "Explain hypersensitivity",
  "Draft a professional email",
  "Compare two options in a table",
];
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_DOCUMENT_BYTES = 25 * 1024 * 1024;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function messageText(content: unknown): string | null {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return null;
  const text = content
    .flatMap((part: unknown) =>
      isRecord(part) && typeof part.text === "string" ? [part.text] : [],
    )
    .join("\n");
  return text || null;
}

function fileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") resolve(reader.result);
      else reject(new Error("Could not read the selected image."));
    };
    reader.onerror = () => reject(new Error("Could not read the selected image."));
    reader.readAsDataURL(file);
  });
}

function isImage(file: File): boolean {
  return ["image/jpeg", "image/png", "image/webp"].includes(file.type.toLowerCase());
}

function isDocument(file: File): boolean {
  return /\.(pdf|docx|txt)$/i.test(file.name);
}

export function PublicChat(): React.JSX.Element {
  const searchParams = useSearchParams();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const speech = useSpeechRecognition();
  const realtimeVoice = useVoiceChat();
  const stopRealtimeVoice = realtimeVoice.stop;
  const [incognito, setIncognito] = useState(false);
  const [messages, setMessages] = useState<PublicMessage[]>([]);
  const [streamingMessageId, setStreamingMessageId] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [selectedDocument, setSelectedDocument] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState<string | null>(null);
  const [savedAccount, setSavedAccount] = useState(false);
  const [accountChecked, setAccountChecked] = useState(false);
  const [history, setHistory] = useState<ChatHistoryItem[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [statusText, setStatusText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [upgradeBusy, setUpgradeBusy] = useState(false);
  const [planPickerOpen, setPlanPickerOpen] = useState(false);
  const [subscriptionPlans, setSubscriptionPlans] = useState<SubscriptionPlan[]>([]);
  const [shareBusy, setShareBusy] = useState(false);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [branding, setBranding] = useState<PublicBranding | null>(null);
  const [publicAccount, setPublicAccount] = useState<{
    name: string;
    email: string | null;
  } | null>(null);
  const [chatPreferences, setChatPreferences] = useState<PublicChatPreferences>(
    DEFAULT_PUBLIC_CHAT_PREFERENCES,
  );

  useEffect(() => {
    const initialPrompt = searchParams.get("prompt");
    if (initialPrompt) setPrompt(initialPrompt.slice(0, 4000));
  }, [searchParams]);

  useEffect(() => {
    let active = true;
    const loadBranding = (): void => {
      void fetchPublicBranding()
        .then((current) => {
          if (active) setBranding(current);
        })
        .catch((reason: unknown) => {
          console.error("Could not load the public assistant identity.", reason);
        });
    };
    loadBranding();
    window.addEventListener("brand-settings-updated", loadBranding);
    return () => {
      active = false;
      window.removeEventListener("brand-settings-updated", loadBranding);
    };
  }, []);

  useEffect(() => {
    const loadPreferences = (): void => {
      try {
        setChatPreferences(
          parsePublicChatPreferences(window.localStorage.getItem(PUBLIC_CHAT_PREFERENCES_KEY)),
        );
      } catch (reason: unknown) {
        console.error("Could not load public chat preferences.", reason);
      }
    };
    loadPreferences();
    window.addEventListener("public-chat-preferences-updated", loadPreferences);
    return () => {
      window.removeEventListener("public-chat-preferences-updated", loadPreferences);
    };
  }, []);

  useEffect(() => {
    let active = true;
    void authFetch("/me", { cache: "no-store" })
      .then(async (response) => {
        if (response.status === 401) return;
        if (!response.ok) throw new Error(await responseError(response));
        const user: unknown = await response.json();
        if (active && isRecord(user)) {
          const isPublicAccount = user.role === "MEMBER" || user.role === "PUBLIC";
          setSavedAccount(isPublicAccount);
          if (isPublicAccount) {
            setPublicAccount({
              name: typeof user.full_name === "string" ? user.full_name : "Public account",
              email: typeof user.email === "string" ? user.email : null,
            });
          }
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not check your account.");
        }
      })
      .finally(() => {
        if (active) setAccountChecked(true);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!savedAccount || incognito) return;
    let active = true;
    void fetchChatHistory(false)
      .then((items) => {
        if (active) setHistory(items);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load saved history.");
        }
      });
    return () => {
      active = false;
    };
  }, [savedAccount, incognito]);

  useEffect(() => {
    if (!selectedImage) {
      setImagePreview(null);
      return;
    }
    const objectUrl = URL.createObjectURL(selectedImage);
    setImagePreview(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [selectedImage]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 192)}px`;
  }, [prompt]);

  useEffect(() => {
    return () => {
      stopRealtimeVoice();
    };
  }, [stopRealtimeVoice]);

  function chooseFile(file: File): void {
    setError(null);
    if (isImage(file)) {
      if (file.size > MAX_IMAGE_BYTES) {
        setError("Images must be 8 MB or smaller.");
        return;
      }
      setSelectedImage(file);
      setSelectedDocument(null);
      return;
    }
    if (isDocument(file)) {
      if (file.size > MAX_DOCUMENT_BYTES) {
        setError("Documents must be 25 MB or smaller.");
        return;
      }
      setSelectedDocument(file);
      setSelectedImage(null);
      return;
    }
    setError("Choose a JPG, PNG, WEBP, PDF, DOCX, or TXT file.");
  }

  function dropFile(event: DragEvent<HTMLElement>): void {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file) chooseFile(file);
  }

  async function sendMessage(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const text = prompt.trim();
    if ((!text && !selectedImage && !selectedDocument) || busy || !accountChecked) return;
    setError(null);
    setBusy(true);
    setStatusText(null);

    try {
      let imageData: string | undefined;
      let effectiveMessage = text || (selectedImage ? "Please analyze this image." : "Please summarize this document.");
      const attachmentNames: string[] = [];
      if (selectedImage) {
        imageData = await fileAsDataUrl(selectedImage);
        attachmentNames.push(selectedImage.name);
      }
      if (selectedDocument) {
        setStatusText(`Reading ${selectedDocument.name}…`);
        const document = await extractPublicDocument(selectedDocument);
        effectiveMessage = `${effectiveMessage}\n\nAttached document (${document.filename}):\n${document.text}`;
        attachmentNames.push(document.filename);
      }
      const displayedMessage = text || effectiveMessage.split("\n\nAttached document")[0];
      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "user",
          content: displayedMessage,
          ...(imageData ? { image_data: imageData } : {}),
          ...(attachmentNames.length ? { attachments: attachmentNames } : {}),
        },
      ]);
      setPrompt("");
      setSelectedImage(null);
      setSelectedDocument(null);
      setShareUrl(null);
      setStatusText("Thinking…");

      if (savedAccount && !incognito) {
        await sendSavedMessage(effectiveMessage, imageData);
      } else {
        const assistantMessageId = crypto.randomUUID();
        let answer = "";
        let artifacts: PublicArtifact[] = [];
        setStreamingMessageId(assistantMessageId);
        const response = await apiFetch(
          "/api/v1/public/chat",
          {
            method: "POST",
            headers: {
              Accept: "text/event-stream",
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              message: effectiveMessage,
              ...(imageData ? { image_data: imageData } : {}),
            }),
          },
          false,
          false,
        );
        if (!response.ok) throw new Error(await responseError(response));
        if (!response.body) throw new Error("The public chat did not return a stream.");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        function showAnswer(): void {
          setMessages((current) => {
            const existing = current.find((item) => item.id === assistantMessageId);
            const message: PublicMessage = {
              id: assistantMessageId,
              role: "assistant",
              content: answer,
              artifacts,
            };
            return existing
              ? current.map((item) => item.id === assistantMessageId ? message : item)
              : [...current, message];
          });
        }

        function processEvent(eventText: string): void {
          const lines = eventText.split(/\r?\n/);
          const eventName = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
          const data = lines
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trim())
            .join("\n");
          if (!data) return;
          const value: unknown = JSON.parse(data);
          if (eventName === "token" && isRecord(value) && typeof value.text === "string") {
            answer += value.text;
            setStatusText("Streaming response…");
            showAnswer();
          } else if (eventName === "complete" && isRecord(value)) {
            if (typeof value.message !== "string") {
              throw new Error("The public chat returned an unexpected completion event.");
            }
            answer = value.message;
            artifacts = Array.isArray(value.artifacts)
              ? value.artifacts.filter(isArtifact)
              : [];
            showAnswer();
          } else if (eventName === "error") {
            throw new Error(
              isRecord(value) && typeof value.content === "string"
                ? value.content
                : "The public chat request failed.",
            );
          }
        }

        while (true) {
          const { done, value } = await reader.read();
          buffer += decoder.decode(value, { stream: !done });
          const events = buffer.split(/\r?\n\r?\n/);
          buffer = events.pop() ?? "";
          for (const eventText of events) processEvent(eventText);
          if (done) break;
        }
        if (buffer.trim()) processEvent(buffer);
        if (!answer) throw new Error("The public chat did not return a response.");
      }
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not complete the chat request.");
    } finally {
      setBusy(false);
      setStatusText(null);
      setStreamingMessageId(null);
    }
  }

  async function sendSavedMessage(message: string, imageData?: string): Promise<void> {
    const assistantMessageId = crypto.randomUUID();
    const response = await apiFetch(
      "/api/v1/chat",
      {
        method: "POST",
        headers: {
          Accept: "text/event-stream",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message,
          ...(conversationId ? { conversation_id: conversationId } : {}),
          ...(imageData ? { image_data: imageData } : {}),
        }),
      },
      false,
      false,
    );
    if (!response.ok) {
      if (response.status === 429 && savedAccount && !incognito) {
        void openUpgradeOptions();
      }
      throw new Error(await responseError(response));
    }
    if (!response.body) throw new Error("The chat response did not include a stream.");

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let answer = "";
    setStreamingMessageId(assistantMessageId);

    function processEvent(eventText: string): void {
      const lines = eventText.split(/\r?\n/);
      const eventName = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
      const data = lines
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim())
        .join("\n");
      if (!data) return;
      const value: unknown = JSON.parse(data);
      if (eventName === "token" && isRecord(value) && typeof value.text === "string") {
        answer += value.text;
        setStatusText("Streaming response…");
        setMessages((current) => {
          const existing = current.some((item) => item.id === assistantMessageId);
          const assistantMessage: PublicMessage = {
            id: assistantMessageId,
            role: "assistant",
            content: answer,
          };
          return existing
            ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
            : [...current, assistantMessage];
        });
        return;
      }
      if (eventName === "complete" && isRecord(value) && typeof value.message === "string") {
        answer = value.message;
        setMessages((current) => {
          const existing = current.some((item) => item.id === assistantMessageId);
          const assistantMessage: PublicMessage = {
            id: assistantMessageId,
            role: "assistant",
            content: answer,
          };
          return existing
            ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
            : [...current, assistantMessage];
        });
        return;
      }
      if (eventName === "conversation" && isRecord(value)) {
        if (typeof value.conversation_id === "string") {
          setConversationId(value.conversation_id);
        }
        return;
      }
      if (eventName === "error") {
        throw new Error(
          isRecord(value) && typeof value.content === "string"
            ? value.content
            : "The saved chat request failed.",
        );
      }
      if (eventName !== "update" || !isRecord(value)) return;
      for (const nodeUpdate of Object.values(value)) {
        if (!isRecord(nodeUpdate) || !Array.isArray(nodeUpdate.messages)) continue;
        for (const rawMessage of [...nodeUpdate.messages].reverse()) {
          if (
            !isRecord(rawMessage) ||
            rawMessage.type !== "ai" ||
            (Array.isArray(rawMessage.tool_calls) && rawMessage.tool_calls.length > 0)
          ) {
            continue;
          }
          const text = messageText(rawMessage.content);
          if (text) {
            answer = text;
            setMessages((current) => {
              const existing = current.some((item) => item.id === assistantMessageId);
              const assistantMessage: PublicMessage = {
                id: assistantMessageId,
                role: "assistant",
                content: answer,
              };
              return existing
                ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
                : [...current, assistantMessage];
            });
            break;
          }
        }
      }
    }

    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const events = buffer.split(/\r?\n\r?\n/);
      buffer = events.pop() ?? "";
      for (const eventText of events) processEvent(eventText);
      if (done) break;
    }
    if (buffer.trim()) processEvent(buffer);
    if (!answer) throw new Error("The saved chat did not return a response.");
    setMessages((current) => {
      const assistantMessage: PublicMessage = {
        id: assistantMessageId,
        role: "assistant",
        content: answer,
      };
      return current.some((item) => item.id === assistantMessageId)
        ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
        : [...current, assistantMessage];
    });
    setHistory(await fetchChatHistory(false));
  }

  async function loadSavedConversation(item: ChatHistoryItem): Promise<void> {
    setError(null);
    setShareUrl(null);
    try {
      const conversation = await fetchChatHistoryThread(item.thread_id, false);
      setConversationId(conversation.conversation_id);
      setSelectedThread(item.thread_id);
      setMessages(
        conversation.messages.map((message, index) => ({
          id: `${item.thread_id}-${index}`,
          role: message.role,
          content: message.content,
        })),
      );
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load saved conversation.");
    }
  }

  function startNewChat(): void {
    setSelectedThread(null);
    setConversationId(null);
    setMessages([]);
    setSelectedImage(null);
    setSelectedDocument(null);
    setShareUrl(null);
    setError(null);
  }

  async function shareConversation(): Promise<void> {
    if (!messages.length || shareBusy || incognito) return;
    setShareBusy(true);
    setError(null);
    try {
      const id = await createSharedConversation(
        messages.map(({ role, content }) => ({ role, content })),
      );
      const url = `${window.location.origin}/shared/${id}`;
      setShareUrl(url);
      try {
        await navigator.clipboard.writeText(url);
      } catch {
        setError("Share link created. Copy it from the link field below.");
      }
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not create a share link.");
    } finally {
      setShareBusy(false);
    }
  }

  async function openUpgradeOptions(): Promise<void> {
    setUpgradeBusy(true);
    setError(null);
    try {
      const plans = await fetchSubscriptionPlans();
      if (plans.length > 0) {
        setSubscriptionPlans(plans);
        setPlanPickerOpen(true);
        return;
      }
      const response = await apiFetch(
        "/api/v1/billing/checkout",
        { method: "POST" },
        false,
        false,
      );
      if (!response.ok) throw new Error(await responseError(response));
      const result: unknown = await response.json();
      if (
        !isRecord(result) ||
        typeof result.checkout_url !== "string" ||
        !result.checkout_url.startsWith("https://checkout.stripe.com/")
      ) {
        throw new Error("The billing service returned an invalid checkout URL.");
      }
      window.location.assign(result.checkout_url);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not start Pro checkout.");
    } finally {
      setUpgradeBusy(false);
    }
  }

  async function startPlanCheckout(planId: string): Promise<void> {
    setUpgradeBusy(true);
    setError(null);
    try {
      const checkoutUrl = await createPlanCheckout(planId);
      window.location.assign(checkoutUrl);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not start plan checkout.");
    } finally {
      setUpgradeBusy(false);
    }
  }

  async function sendMessageFeedback(
    messageIndex: number,
    rating: FeedbackRating,
  ): Promise<void> {
    const promptMessage = messages
      .slice(0, messageIndex)
      .reverse()
      .find((message) => message.role === "user");
    if (!savedAccount || incognito || !conversationId || !promptMessage) {
      throw new Error("Feedback is only available for saved conversations.");
    }
    await submitChatFeedback({
      conversationId,
      prompt: promptMessage.content,
      response: messages[messageIndex]?.content ?? "",
      rating,
    });
  }

  function toggleSpeechTyping(): void {
    setError(null);
    if (speech.listening) {
      speech.stop();
      return;
    }
    speech.start(prompt, (transcript) => setPrompt(transcript.slice(0, 4000)));
  }

  function toggleIncognito(): void {
    if (speech.listening) speech.stop();
    stopRealtimeVoice();
    setIncognito((current) => !current);
    setMessages([]);
    setConversationId(null);
    setSelectedThread(null);
    setHistory([]);
    setShareUrl(null);
    setError(null);
  }

  async function toggleRealtimeVoice(): Promise<void> {
    if (realtimeVoice.status !== "idle") {
      realtimeVoice.stop();
      return;
    }
    if (!savedAccount || !branding?.allow_public_voice) return;
    if (speech.listening) speech.stop();
    setError(null);
    setVoiceBusy(true);
    try {
      const tenantId = await resolveActiveTenantId();
      await realtimeVoice.start(tenantId);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not start voice conversation.");
    } finally {
      setVoiceBusy(false);
    }
  }

  const assistantName = branding?.agent_name || "Bhairav";

  return (
    <div
      className={`flex min-h-screen bg-slate-950 text-foreground ${
        chatPreferences.reduceMotion ? "public-chat-reduced-motion" : ""
      }`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (event.currentTarget === event.target) setDragging(false);
      }}
      onDrop={dropFile}
    >
      <input
        ref={fileInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,.pdf,.docx,.txt"
        className="sr-only"
        aria-label="Attach an image or document"
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          if (file) chooseFile(file);
          event.currentTarget.value = "";
        }}
      />
      <aside className="hidden w-72 shrink-0 flex-col border-r border-white/[0.08] bg-black/20 p-4 md:flex">
        <Link href="/landing" className="mb-6 flex items-center gap-3 px-2 py-1">
          <BrandLogo
            logoUrl={branding?.logo_url}
            name={assistantName}
            className="h-9 w-9 rounded-xl bg-[var(--brand-primary)] text-slate-950"
            iconSize={19}
          />
          <span className="truncate font-semibold tracking-tight">{assistantName}</span>
        </Link>
        <button
          type="button"
          onClick={startNewChat}
          className="flex items-center gap-2 rounded-xl border border-white/10 px-3 py-2.5 text-left text-sm transition hover:bg-white/[0.06]"
        >
          <Plus size={16} />
          New chat
        </button>
        <section aria-label="Chat history" className="mt-7 min-h-0 flex-1">
          <h2 className="mb-3 px-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Recent
          </h2>
          {savedAccount && !incognito ? (
            <div className="space-y-1 overflow-y-auto">
              {history.map((item) => (
                <button
                  key={item.thread_id}
                  type="button"
                  aria-current={selectedThread === item.thread_id ? "true" : undefined}
                  onClick={() => void loadSavedConversation(item)}
                  className={`flex w-full items-center gap-2 truncate rounded-lg px-2.5 py-2 text-left text-sm transition ${
                    selectedThread === item.thread_id
                      ? "bg-teal-300/10 text-teal-100"
                      : "text-muted-foreground hover:bg-white/[0.05] hover:text-foreground"
                  }`}
                  title={item.title}
                >
                  <MessageSquare size={14} className="shrink-0" />
                  <span className="truncate">{item.title}</span>
                </button>
              ))}
              {history.length === 0 && (
                <p className="px-2.5 py-2 text-xs text-muted-foreground">
                  Your saved conversations will appear here.
                </p>
              )}
            </div>
          ) : incognito ? (
            <p className="px-2 text-xs leading-relaxed text-muted-foreground">
              Incognito conversations are not saved to history.
            </p>
          ) : (
            <p className="px-2.5 py-2 text-xs leading-5 text-muted-foreground">
              Sign in to save and revisit your conversations.
            </p>
          )}
        </section>
        <div className="border-t border-white/[0.08] pt-4">
          <p className="mb-3 text-xs leading-5 text-muted-foreground">
            {savedAccount
              ? "Your conversations are saved to your workspace."
              : "Anonymous conversations are temporary."}
          </p>
          {!savedAccount && (
            <Link
              href="/public-login"
              className="block rounded-xl bg-[var(--brand-primary)] px-3 py-2.5 text-center text-sm font-semibold text-slate-950 transition hover:brightness-110"
            >
              Sign in
            </Link>
          )}
          {savedAccount ? (
            <PublicAccountMenu
              account={publicAccount}
              onUpgrade={() => void openUpgradeOptions()}
            />
          ) : null}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-white/[0.07] px-4 sm:px-7">
          <div className="flex items-center gap-2 md:hidden">
            <button
              type="button"
              onClick={startNewChat}
              className="grid h-9 w-9 place-items-center rounded-lg border border-white/10"
              aria-label="New chat"
            >
              <Plus size={17} />
            </button>
            <Link href="/landing" className="flex min-w-0 items-center gap-2 font-semibold">
              <BrandLogo
                logoUrl={branding?.logo_url}
                name={assistantName}
                className="h-8 w-8 rounded-lg bg-[var(--brand-primary)] text-slate-950"
                iconSize={17}
              />
              <span className="truncate">{assistantName}</span>
            </Link>
          </div>
          <div className="hidden items-center gap-2 text-sm font-medium md:flex">
            <BrandLogo
              logoUrl={branding?.logo_url}
              name={assistantName}
              className="h-8 w-8 rounded-lg bg-[var(--brand-primary)] text-slate-950"
              iconSize={17}
            />
            Public chat
          </div>
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            <button
              type="button"
              onClick={() => void shareConversation()}
              disabled={!messages.length || busy || shareBusy || incognito}
              className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-3 py-2 text-sm font-medium transition hover:bg-white/[0.06] disabled:cursor-not-allowed disabled:opacity-40"
            >
              {shareBusy ? <LoaderCircle className="animate-spin" size={15} /> : <Share2 size={15} />}
              <span className="hidden sm:inline">Share</span>
            </button>
            {savedAccount ? (
              <>
                <span className="hidden text-xs text-teal-200 sm:inline">
                  {incognito ? "Incognito · not saved" : "History saving enabled"}
                </span>
                <span className="md:hidden">
                  <PublicAccountMenu
                    account={publicAccount}
                    onUpgrade={() => void openUpgradeOptions()}
                    placement="down"
                  />
                </span>
              </>
            ) : (
              <span className="md:hidden">
                <PublicAccountMenu account={null} placement="down" />
              </span>
            )}
          </div>
        </header>

        {shareUrl && (
          <div className="mx-auto mt-3 flex w-full max-w-4xl items-center gap-2 px-4 sm:px-8">
            <label htmlFor="shared-chat-link" className="sr-only">Read-only share link</label>
            <input
              id="shared-chat-link"
              readOnly
              value={shareUrl}
              className="min-w-0 flex-1 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2 text-xs"
            />
            <button
              type="button"
              onClick={() => void navigator.clipboard.writeText(shareUrl).catch(() => setError("Could not copy the share link. Select and copy the URL."))}
              className="rounded-lg border border-white/10 px-3 py-2 text-xs hover:bg-white/[0.06]"
            >
              Copy
            </button>
          </div>
        )}

        <main className="flex min-h-0 flex-1 flex-col">
          <div
            className={`mx-auto flex w-full max-w-4xl flex-1 flex-col overflow-y-auto px-4 sm:px-8 ${
              dragging ? "ring-2 ring-inset ring-primary/60" : ""
            }`}
            aria-live="polite"
          >
            <div className={`flex flex-1 flex-col justify-end py-8 ${chatPreferences.compactSpacing ? "gap-3" : "gap-6"}`}>
              {messages.length === 0 ? (
                    <section className="my-auto animate-[fade-in-up_450ms_ease-out_both]">
                  {branding?.show_public_orb ? (
                    <BhairavAvatar className="mx-auto mb-4 h-32 w-32" />
                  ) : null}
                      <BrandLogo
                        logoUrl={branding?.logo_url}
                        name={assistantName}
                        className="mx-auto mb-5 h-16 w-16 rounded-2xl border border-primary/20 bg-primary/10 text-primary shadow-[0_0_48px_rgba(45,212,191,0.12)]"
                        iconSize={30}
                      />
                  <h1 className="text-center text-3xl font-semibold tracking-tight sm:text-4xl">
                    Hello, I am {assistantName}. How can I help you today?
                  </h1>
                  <p className="mx-auto mt-4 max-w-xl text-center text-sm leading-6 text-muted-foreground">
                    {branding?.agent_description ||
                      "Ask a question, explore an idea, or start creating. Public chat stays separate from private workspaces and personal integrations."}
                  </p>
                  <div className="mt-8 grid gap-3 sm:grid-cols-2">
                    {SUGGESTIONS.map((suggestion) => (
                      <button
                        key={suggestion}
                        type="button"
                        onClick={() => setPrompt(suggestion)}
                        className="rounded-2xl border border-white/[0.09] bg-white/[0.025] p-4 text-left text-sm leading-6 transition duration-200 hover:-translate-y-0.5 hover:border-primary/40 hover:bg-primary/[0.05]"
                      >
                        {suggestion}
                      </button>
                    ))}
                  </div>
                </section>
              ) : (
                <div
                  aria-label="Public chat transcript"
                  className={chatPreferences.compactSpacing ? "space-y-3" : "space-y-6"}
                  role="log"
                >
                  {messages.map((item, index) => (
                    <article
                      key={item.id}
                      className={`${chatPreferences.reduceMotion ? "" : "animate-[fade-in-up_250ms_ease-out_both]"} rounded-2xl ${
                        chatPreferences.compactSpacing ? "px-3 py-2 sm:px-4" : "px-4 py-3 sm:px-5"
                      } ${
                        item.role === "user"
                          ? "ml-auto max-w-[90%] bg-teal-300/10 text-teal-50"
                            : "w-full border border-white/[0.07] bg-white/[0.025] text-foreground"
                      }`}
                    >
                      {item.role === "assistant" ? (
                        <MessageBubble
                          content={item.content}
                          isStreaming={streamingMessageId === item.id}
                          variant="public"
                          canSpeak={savedAccount}
                          onFeedback={
                            savedAccount && !incognito && conversationId
                              ? (rating) => sendMessageFeedback(index, rating)
                              : undefined
                          }
                        />
                      ) : (
                        <>
                          <div className="whitespace-pre-wrap text-sm leading-7">{item.content}</div>
                          {item.image_data ? (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img
                              src={item.image_data}
                              alt={item.attachments?.[0] || "Attached image"}
                              className="mt-3 max-h-72 max-w-full rounded-xl object-contain"
                            />
                          ) : null}
                          {item.attachments?.length ? (
                            <p className="mt-2 flex items-center gap-1.5 text-xs text-teal-100/70">
                              <FileText size={13} />
                              {item.attachments.join(", ")}
                            </p>
                          ) : null}
                        </>
                      )}
                      {item.artifacts?.map((artifact) => (
                        <div key={`${item.id}-${artifact.filename}`} className="mt-3">
                          {artifact.mime_type.startsWith("image/") ? (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img
                              alt={artifact.filename}
                              className="max-h-96 rounded-lg"
                              src={`data:${artifact.mime_type};base64,${artifact.data_base64}`}
                            />
                          ) : artifact.mime_type === "video/mp4" ? (
                            <video
                              className="max-h-96 rounded-lg"
                              controls
                              src={`data:${artifact.mime_type};base64,${artifact.data_base64}`}
                            />
                          ) : (
                            <a
                              className="text-primary underline"
                              download={artifact.filename}
                              href={`data:${artifact.mime_type};base64,${artifact.data_base64}`}
                            >
                              Download {artifact.filename}
                            </a>
                          )}
                        </div>
                      ))}
                    </article>
                  ))}
                  {busy && (
                    <p className="animate-pulse text-sm text-muted-foreground" role="status">
                      {statusText || `${assistantName} is thinking…`}
                    </p>
                  )}
                </div>
              )}
              {realtimeVoice.transcripts.length > 0 || realtimeVoice.liveTranscript ? (
                <section
                  aria-label="Live voice conversation transcript"
                  className="mb-4 space-y-2 rounded-xl border border-primary/20 bg-primary/[0.04] p-3"
                >
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-primary">
                    Live voice conversation
                  </p>
                  {[
                    ...realtimeVoice.transcripts,
                    ...(realtimeVoice.liveTranscript ? [realtimeVoice.liveTranscript] : []),
                  ]
                    .slice(-6)
                    .map((item, index) => (
                      <p key={`${item.role}-${index}`} className="text-xs leading-relaxed">
                        <strong className="mr-2 text-muted-foreground">
                          {item.role === "user" ? "You" : assistantName}
                        </strong>
                        {item.text}
                      </p>
                    ))}
                </section>
              ) : null}
            </div>
          </div>

          <form
            onSubmit={(event) => void sendMessage(event)}
            className="w-full shrink-0 px-4 pb-5 sm:px-8 sm:pb-7"
          >
            <div className="mx-auto max-w-4xl rounded-2xl border border-white/10 bg-white/[0.035] p-2 shadow-xl shadow-black/20 transition focus-within:border-primary/40">
              {selectedImage || selectedDocument ? (
                <div className="mb-2 flex items-center gap-3 rounded-xl bg-white/[0.04] p-2">
                  {imagePreview ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={imagePreview} alt="Selected image preview" className="h-12 w-12 rounded-lg object-cover" />
                  ) : (
                    <span className="grid h-12 w-12 place-items-center rounded-lg bg-white/5 text-primary">
                      <FileText size={20} />
                    </span>
                  )}
                  <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
                    {selectedImage?.name || selectedDocument?.name}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedImage(null);
                      setSelectedDocument(null);
                    }}
                    aria-label="Remove attachment"
                    className="grid h-8 w-8 place-items-center rounded-lg hover:bg-white/10"
                  >
                    <X size={15} />
                  </button>
                </div>
              ) : null}
              <label className="sr-only" htmlFor="public-chat-message">
                Message {assistantName}
              </label>
              <textarea
                ref={textareaRef}
                id="public-chat-message"
                className="max-h-48 min-h-12 w-full resize-none overflow-y-auto bg-transparent px-3 py-2 text-sm outline-none placeholder:text-muted-foreground"
                maxLength={4000}
                onChange={(event) => setPrompt(event.target.value)}
                onKeyDown={(event) => {
                  if (chatPreferences.enterToSend && event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }}
                placeholder={`Ask ${assistantName} anything…`}
                rows={1}
                value={prompt}
              />
              <div className="flex items-center justify-between px-1 pb-1">
                <div className="flex min-w-0 items-center gap-1">
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={busy || !accountChecked}
                    aria-label="Attach an image or document"
                    title="Attach JPG, PNG, WEBP, PDF, DOCX, or TXT"
                    className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-muted-foreground transition hover:bg-white/10 hover:text-foreground disabled:opacity-40"
                  >
                    <Paperclip size={17} />
                  </button>
                  <button
                    type="button"
                    disabled={
                      busy ||
                      voiceBusy ||
                      !accountChecked ||
                      !speech.supported ||
                      realtimeVoice.status !== "idle"
                    }
                    aria-label={speech.listening ? "Stop live speech typing" : "Start live speech typing"}
                    aria-pressed={speech.listening}
                    title={
                      speech.supported
                        ? speech.listening ? "Stop live speech typing" : "Type by speaking"
                        : "Live speech typing is not supported in this browser"
                    }
                    onClick={toggleSpeechTyping}
                    className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl transition disabled:opacity-40 ${
                      speech.listening
                        ? "animate-pulse bg-red-500/20 text-red-200"
                        : "text-muted-foreground hover:bg-white/10 hover:text-foreground"
                    }`}
                  >
                    {voiceBusy ? (
                      <LoaderCircle className="animate-spin" size={17} />
                    ) : speech.listening ? (
                      <MicOff size={17} />
                    ) : (
                      <Mic size={17} />
                    )}
                  </button>
                  {savedAccount && branding?.allow_public_voice ? (
                    <button
                      type="button"
                      disabled={voiceBusy || !accountChecked}
                      onClick={() => void toggleRealtimeVoice()}
                      aria-label={
                        realtimeVoice.status === "idle"
                          ? "Start real-time voice conversation"
                          : "Stop real-time voice conversation"
                      }
                      aria-pressed={realtimeVoice.status !== "idle"}
                      className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl transition disabled:opacity-40 ${
                        realtimeVoice.status !== "idle"
                          ? "animate-pulse bg-violet-500/20 text-violet-200"
                          : "text-muted-foreground hover:bg-white/10 hover:text-foreground"
                      }`}
                    >
                      {realtimeVoice.status === "idle" ? <AudioLines size={17} /> : <MicOff size={17} />}
                    </button>
                  ) : null}
                  {savedAccount ? (
                    <button
                      type="button"
                      onClick={toggleIncognito}
                      aria-pressed={incognito}
                      title={incognito ? "Turn off incognito chat" : "Start an incognito chat"}
                      className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl transition ${
                        incognito
                          ? "bg-violet-500/20 text-violet-200"
                          : "text-muted-foreground hover:bg-white/10 hover:text-foreground"
                      }`}
                    >
                      <EyeOff size={17} />
                    </button>
                  ) : null}
                  <p className="hidden truncate text-[11px] text-muted-foreground sm:block">
                    {statusText ||
                      (speech.listening
                        ? "Listening · speech appears here as you speak."
                        : incognito
                          ? "Incognito · this conversation won't be saved."
                          : savedAccount
                            ? "Saved to your workspace."
                            : "Anonymous chats are temporary.")}
                  </p>
                </div>
                <button
                  aria-label="Send message"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary text-[color:var(--brand-primary-foreground)] transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
                  disabled={
                  busy ||
                  voiceBusy ||
                  speech.listening ||
                  !accountChecked ||
                  (!prompt.trim() && !selectedImage && !selectedDocument)
                  }
                  type="submit"
                >
                  {busy ? <LoaderCircle className="animate-spin" size={17} /> : <Send size={17} />}
                </button>
              </div>
            </div>
            {dragging && (
              <p className="mx-auto mt-2 max-w-4xl text-center text-xs text-primary" role="status">
                Drop an image or document to attach it
              </p>
            )}
            {error && (
              <p className="mx-auto mt-3 max-w-4xl text-sm text-red-300" role="alert">
                {error}
              </p>
            )}
            {speech.error && (
              <p className="mx-auto mt-3 max-w-4xl text-sm text-red-300" role="alert">
                {speech.error}
              </p>
            )}
            {realtimeVoice.error && (
              <p className="mx-auto mt-3 max-w-4xl text-sm text-red-300" role="alert">
                {realtimeVoice.error}
              </p>
            )}
            {savedAccount && (
              <div className="mx-auto mt-2 max-w-4xl text-right">
                <button
                  type="button"
                  onClick={() => void openUpgradeOptions()}
                  disabled={upgradeBusy}
                  className="rounded-lg px-3 py-1.5 text-xs font-medium text-teal-100 transition hover:bg-teal-300/10 disabled:opacity-50"
                >
                  {upgradeBusy ? "Opening secure checkout…" : "Upgrade to Pro"}
                </button>
              </div>
            )}
          </form>
        </main>
      </div>
      {planPickerOpen && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-black/70 p-4 backdrop-blur-sm"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !upgradeBusy) {
              setPlanPickerOpen(false);
            }
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="subscription-plans-title"
            className="max-h-[85vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-white/10 bg-slate-950 p-5 shadow-2xl sm:p-7"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.18em] text-primary">
                  Plans
                </p>
                <h2 id="subscription-plans-title" className="mt-2 text-2xl font-semibold">
                  Choose the right plan
                </h2>
                <p className="mt-2 text-sm text-muted-foreground">
                  Payments are processed securely by Stripe.
                </p>
              </div>
              <button
                type="button"
                aria-label="Close plans"
                disabled={upgradeBusy}
                onClick={() => setPlanPickerOpen(false)}
                className="rounded-lg p-2 text-muted-foreground hover:bg-white/10 hover:text-foreground disabled:opacity-50"
              >
                <X size={18} />
              </button>
            </div>
            {error && (
              <p role="alert" className="mt-4 rounded-lg bg-red-400/10 p-3 text-sm text-red-200">
                {error}
              </p>
            )}
            <div className="mt-6 grid gap-4 sm:grid-cols-2">
              {subscriptionPlans.map((plan) => (
                <article
                  key={plan.id}
                  className="flex flex-col rounded-xl border border-white/10 bg-white/[0.03] p-4"
                >
                  <h3 className="font-semibold">{plan.name}</h3>
                  {plan.description && (
                    <p className="mt-2 text-sm text-muted-foreground">{plan.description}</p>
                  )}
                  <p className="mt-4 text-2xl font-semibold">
                    {new Intl.NumberFormat(undefined, {
                      style: "currency",
                      currency: plan.currency.toUpperCase(),
                    }).format(plan.price_cents / 100)}
                    <span className="text-sm font-normal text-muted-foreground">
                      {" "}/ {plan.billing_interval}
                    </span>
                  </p>
                  {plan.features.length > 0 && (
                    <ul className="mt-4 flex-1 space-y-2 text-sm text-muted-foreground">
                      {plan.features.map((feature) => (
                        <li key={feature} className="flex gap-2">
                          <span aria-hidden="true" className="text-primary">✓</span>
                          {feature}
                        </li>
                      ))}
                    </ul>
                  )}
                  <button
                    type="button"
                    disabled={upgradeBusy || plan.price_cents === 0}
                    onClick={() => void startPlanCheckout(plan.id)}
                    className="mt-5 rounded-xl bg-primary px-4 py-2.5 text-sm font-medium text-slate-950 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {plan.price_cents === 0
                      ? "Current free tier"
                      : upgradeBusy ? "Opening secure checkout…" : `Choose ${plan.name}`}
                  </button>
                </article>
              ))}
            </div>
            <p className="mt-5 text-xs leading-relaxed text-muted-foreground">
              Subscription changes are confirmed by Stripe webhooks. Access updates after payment
              confirmation.
            </p>
          </section>
        </div>
      )}
    </div>
  );
}

function isArtifact(value: unknown): value is PublicArtifact {
  return (
    isRecord(value) &&
    typeof value.filename === "string" &&
    typeof value.mime_type === "string" &&
    typeof value.data_base64 === "string"
  );
}
