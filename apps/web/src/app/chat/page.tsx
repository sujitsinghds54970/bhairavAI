"use client";

import { useCallback, useRef, useState } from "react";

import { ChatWindow } from "@/components/chat/ChatWindow";
import { ChatHistory } from "@/components/chat/ChatHistory";
import { AlwaysListeningToggle } from "@/components/voice/AlwaysListeningToggle";
import {
  apiFetch,
  chatApiUrl,
  fetchChatHistoryThread,
} from "@/lib/api";
import type { ChatArtifact, ChatHistoryItem, ChatInterrupt, ChatMessage } from "@/lib/types";

const AGENT_IDS = [
  "personal_assistant",
  "finance_agent",
  "research_agent",
  "operations_agent",
  "tech_data_agent",
  "creative_agent",
  "business_ops_agent",
  "expert_agent",
  "erp_agent",
  "digital_life_agent",
  "verification_agent",
] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function getToolActivity(value: unknown): string | null {
  if (!isRecord(value) || !Array.isArray(value.messages)) return null;
  for (const message of value.messages) {
    if (!isRecord(message) || !Array.isArray(message.tool_calls)) continue;
    for (const rawCall of message.tool_calls) {
      if (!isRecord(rawCall) || typeof rawCall.name !== "string") continue;
      const args = isRecord(rawCall.args) ? rawCall.args : {};
      const details =
        typeof args.query === "string"
          ? args.query
          : typeof args.expression === "string"
            ? args.expression
            : "";
      const label =
        rawCall.name === "web_search"
          ? "Searching the web"
          : rawCall.name === "calculator"
            ? "Calculating"
            : rawCall.name.replaceAll("_", " ");
      return details ? `${label} for: ${details}` : `${label}…`;
    }
  }
  return null;
}

function getAssistantText(value: unknown): string[] {
  if (typeof value !== "object" || value === null || !("messages" in value)) return [];
  const messages = value.messages;
  if (!Array.isArray(messages)) return [];
  return messages.flatMap((message: unknown) => {
    if (typeof message !== "object" || message === null || !("content" in message)) return [];
    if ("type" in message && message.type !== "ai") return [];
    const content = message.content;
    if (typeof content === "string") return [content];
    if (Array.isArray(content)) {
      return content.flatMap((part: unknown) =>
        typeof part === "object" &&
        part !== null &&
        "text" in part &&
        typeof part.text === "string"
          ? [part.text]
          : [],
      );
    }
    return [];
  });
}

function parseInterrupt(value: unknown): ChatInterrupt | null {
  if (isRecord(value) && value.type === "approval_required") {
    if (typeof value.approval_id !== "string") return null;
    const action = isRecord(value.action) ? value.action : value;
    return {
      approvalId: value.approval_id,
      action:
        typeof action.tool_name === "string"
          ? action.tool_name
          : "requested action",
      payload: action,
    };
  }
  if (typeof value !== "object" || value === null || !("__interrupt__" in value)) return null;
  const interrupts = value.__interrupt__;
  if (!Array.isArray(interrupts)) return null;
  for (const item of interrupts) {
    if (typeof item !== "object" || item === null || !("value" in item)) continue;
    const payload = item.value;
    if (typeof payload !== "object" || payload === null) continue;
    const data = payload as Record<string, unknown>;
    if (typeof data.approval_id !== "string") continue;
    const action =
      typeof data.action === "object" && data.action !== null
        ? (data.action as Record<string, unknown>)
        : data;
    return {
      approvalId: data.approval_id,
      action:
        typeof action.tool_name === "string"
          ? action.tool_name
          : typeof data.type === "string"
            ? data.type
            : "requested action",
      payload: action,
    };
  }
  return null;
}

function getArtifacts(value: unknown): ChatArtifact[] {
  if (!isRecord(value) || !Array.isArray(value.artifacts)) return [];
  return value.artifacts.filter(
    (artifact): artifact is ChatArtifact =>
      isRecord(artifact) &&
      typeof artifact.filename === "string" &&
      typeof artifact.mime_type === "string" &&
      (typeof artifact.data_base64 === "string" ||
        (typeof artifact.file_url === "string" &&
          artifact.file_url.startsWith("https://"))),
  );
}

export default function ChatPage(): React.JSX.Element {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streamingMessageId, setStreamingMessageId] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [artifacts, setArtifacts] = useState<ChatArtifact[]>([]);
  const [historyRefreshToken, setHistoryRefreshToken] = useState(0);
  const [interrupt, setInterrupt] = useState<ChatInterrupt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeAgent, setActiveAgent] = useState<string | null>(null);
  const [completedAgents, setCompletedAgents] = useState<string[]>([]);
  const [activeTool, setActiveTool] = useState<string | null>(null);
  const activeAgentRef = useRef<string | null>(null);

  const markAgent = useCallback((agent: string): void => {
    if (!AGENT_IDS.includes(agent as (typeof AGENT_IDS)[number])) return;
    const previousAgent = activeAgentRef.current;
    if (previousAgent && previousAgent !== agent) {
      setCompletedAgents((current) =>
        current.includes(previousAgent) ? current : [...current, previousAgent],
      );
    }
    activeAgentRef.current = agent;
    setActiveAgent(agent);
  }, []);

  const send = useCallback(async (
    message: string,
    businessId: string,
    imageData?: string,
    signal?: AbortSignal,
    messageId?: string,
  ): Promise<string | null> => {
    setBusy(true);
    setError(null);
    setInterrupt(null);
    setCompletedAgents([]);
    setActiveTool(null);
    activeAgentRef.current = "supervisor";
    setActiveAgent("supervisor");
    const userMessageId = messageId ?? crypto.randomUUID();
    setMessages((current) => [
      ...current,
      {
        id: userMessageId,
        role: "user",
        content: message,
        ...(imageData ? { imageData } : {}),
      },
    ]);

    try {
      const response = await apiFetch(chatApiUrl(), {
        method: "POST",
        headers: {
          Accept: "text/event-stream",
          "Content-Type": "application/json",
        },
        signal,
        body: JSON.stringify({
          message,
          message_id: userMessageId,
          ...(conversationId ? { conversation_id: conversationId } : {}),
          ...(businessId ? { business_id: businessId } : {}),
          ...(imageData ? { image_data: imageData } : {}),
        }),
      });
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        const detail =
          typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string"
            ? body.detail
            : `Chat request failed (${response.status} ${response.statusText})`;
        throw new Error(detail);
      }
      if (!response.body) throw new Error("The chat response did not include a stream.");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let assistantContent = "";
      let hasStreamError = false;
      const assistantMessageId = crypto.randomUUID();
      setStreamingMessageId(assistantMessageId);

      function processEvent(eventText: string): void {
        const lines = eventText.split(/\r?\n/);
        const eventName = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        const data = lines.filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("\n");
        if (!data) return;
        if (eventName === "conversation") {
          const conversation: unknown = JSON.parse(data);
          if (typeof conversation === "object" && conversation !== null && "conversation_id" in conversation && typeof conversation.conversation_id === "string") {
            setConversationId(conversation.conversation_id);
          }
          if (typeof conversation === "object" && conversation !== null && "thread_id" in conversation && typeof conversation.thread_id === "string") {
            setSelectedThreadId(conversation.thread_id);
          }
          return;
        }
        const eventData: unknown = JSON.parse(data);
        if (eventName === "token" && isRecord(eventData) && typeof eventData.text === "string") {
          assistantContent += eventData.text;
          setMessages((current) => {
            const existing = current.some((item) => item.id === assistantMessageId);
            const assistantMessage: ChatMessage = {
              id: assistantMessageId,
              role: "assistant",
              content: assistantContent,
            };
            return existing
              ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
              : [...current, assistantMessage];
          });
          return;
        }
        if (eventName === "complete" && isRecord(eventData) && typeof eventData.message === "string") {
          assistantContent = eventData.message;
          setMessages((current) => {
            const existing = current.some((item) => item.id === assistantMessageId);
            const assistantMessage: ChatMessage = {
              id: assistantMessageId,
              role: "assistant",
              content: assistantContent,
            };
            return existing
              ? current.map((item) => item.id === assistantMessageId ? assistantMessage : item)
              : [...current, assistantMessage];
          });
          return;
        }
        if (eventName === "approval_required") {
          const approvalInterrupt = parseInterrupt(eventData);
          if (approvalInterrupt) setInterrupt(approvalInterrupt);
          return;
        }
        if (
          eventName === "error" ||
          (isRecord(eventData) && eventData.type === "error")
        ) {
          hasStreamError = true;
          if (isRecord(eventData)) {
            const detail =
              typeof eventData.content === "string"
                ? eventData.content
                : typeof eventData.message === "string"
                  ? eventData.message
                  : null;
            if (detail) {
              setError(detail);
            }
          }
          return;
        }
        if (eventName !== "update") return;
        const update = eventData;
        const pendingInterrupt = parseInterrupt(update);
        if (pendingInterrupt) setInterrupt(pendingInterrupt);
        if (typeof update === "object" && update !== null) {
          for (const nodeUpdate of Object.values(update)) {
            const newArtifacts = getArtifacts(nodeUpdate);
            if (newArtifacts.length > 0) {
              setArtifacts((current) => [
                ...current,
                ...newArtifacts.filter(
                  (artifact) =>
                    !current.some(
                      (existing) =>
                        existing.filename === artifact.filename &&
                        existing.data_base64 === artifact.data_base64,
                    ),
                ),
              ]);
            }
          }
          for (const agent of ["supervisor", ...AGENT_IDS]) {
            if (!(agent in update)) continue;
            const nodeUpdate = (update as Record<string, unknown>)[agent];
            if (agent === "supervisor" && isRecord(nodeUpdate)) {
              const nextAgent = nodeUpdate.next_agent;
              if (typeof nextAgent === "string" && AGENT_IDS.includes(nextAgent as (typeof AGENT_IDS)[number])) {
                markAgent(nextAgent);
              }
            } else {
              markAgent(agent);
            }
            const toolActivity = getToolActivity(nodeUpdate);
            if (toolActivity) setActiveTool(toolActivity);
          }
          const newText = Object.values(update).flatMap(getAssistantText).join("\n");
          if (newText) {
            assistantContent = newText;
            setMessages((current) => {
              const existing = current.find((item) => item.id === assistantMessageId);
              return existing
                ? current.map((item) =>
                    item.id === assistantMessageId ? { ...item, content: assistantContent } : item,
                  )
                : [...current, { id: assistantMessageId, role: "assistant", content: assistantContent }];
            });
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
      setHistoryRefreshToken((current) => current + 1);
      return hasStreamError ? null : assistantContent || null;
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Unable to complete the chat request.");
      return null;
    } finally {
      setBusy(false);
      setStreamingMessageId(null);
      if (activeAgentRef.current) {
        const lastAgent = activeAgentRef.current;
        if (AGENT_IDS.includes(lastAgent as (typeof AGENT_IDS)[number])) {
          setCompletedAgents((current) =>
            current.includes(lastAgent) ? current : [...current, lastAgent],
          );
        }
      }
      activeAgentRef.current = null;
      setActiveAgent(null);
      setActiveTool(null);
    }
  }, [conversationId, markAgent]);

  async function editMessage(
    messageId: string,
    message: string,
    businessId: string,
    imageData?: string,
  ): Promise<string | null> {
    setError(null);
    setBusy(true);
    try {
      if (!conversationId) {
        throw new Error("This message is not attached to a saved conversation.");
      }
      const messageIndex = messages.findIndex((item) => item.id === messageId);
      if (messageIndex < 0) throw new Error("The message is no longer available to edit.");
      const response = await apiFetch(
        `/api/v1/chat/message/${encodeURIComponent(messageId)}`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            conversation_id: conversationId,
            message,
            ...(imageData ? { image_data: imageData } : {}),
          }),
        },
      );
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        const detail =
          typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string"
            ? body.detail
            : typeof body === "object" &&
                body !== null &&
                "error" in body &&
                typeof body.error === "object" &&
                body.error !== null &&
                "message" in body.error &&
                typeof body.error.message === "string"
              ? body.error.message
              : `Message edit failed (${response.status} ${response.statusText})`;
        throw new Error(detail);
      }
      const result: unknown = await response.json();
      if (
        typeof result !== "object" ||
        result === null ||
        !("thread_id" in result) ||
        typeof result.thread_id !== "string"
      ) {
        throw new Error("The message edit API returned an invalid response.");
      }
      setMessages((current) => {
        const currentIndex = current.findIndex((item) => item.id === messageId);
        return currentIndex < 0 ? current : current.slice(0, currentIndex);
      });
      setSelectedThreadId(result.thread_id);
      return await send(message, businessId, imageData, undefined, messageId);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not edit this message.");
      return null;
    } finally {
      setBusy(false);
    }
  }

  function startNewChat(): void {
    setConversationId(null);
    setSelectedThreadId(null);
    setMessages([]);
    setArtifacts([]);
    setInterrupt(null);
    setError(null);
    setStreamingMessageId(null);
  }

  async function selectHistory(item: ChatHistoryItem): Promise<void> {
    setError(null);
    try {
      const history = await fetchChatHistoryThread(item.thread_id);
      setConversationId(history.conversation_id);
      setSelectedThreadId(history.thread_id);
      setMessages(
        history.messages.map((message) => ({
          ...message,
          ...(("image_data" in message && typeof message.image_data === "string")
            ? { imageData: message.image_data }
            : {}),
        })),
      );
      setArtifacts(history.artifacts);
      setInterrupt(null);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load this conversation.");
    }
  }

  function documentIndexed(nextConversationId: string, notice: string): void {
    setConversationId(nextConversationId);
    setMessages((current) => [
      ...current,
      { id: crypto.randomUUID(), role: "assistant", content: notice },
    ]);
    setHistoryRefreshToken((current) => current + 1);
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">Your AI command line</p>
        <h1 className="text-3xl font-semibold tracking-tight">Chat with Bhairav</h1>
        <p className="mt-2 text-sm text-muted-foreground">Ask, plan, and act—with human approval for consequential actions.</p>
      </div>
      <ChatHistory
        selectedThreadId={selectedThreadId}
        refreshToken={historyRefreshToken}
        onSelect={(item) => void selectHistory(item)}
        onNewChat={startNewChat}
      />
      <AlwaysListeningToggle />
      <ChatWindow
        messages={messages}
        streamingMessageId={streamingMessageId}
        busy={busy}
        error={error}
        interrupt={interrupt}
        activeAgent={activeAgent}
        completedAgents={completedAgents}
        activeTool={activeTool}
        conversationId={conversationId}
        artifacts={artifacts}
        onConversationIdChange={setConversationId}
        onDocumentIndexed={documentIndexed}
        onSend={send}
        onEditMessage={editMessage}
        onInterruptResolved={() => setInterrupt(null)}
      />
    </div>
  );
}
