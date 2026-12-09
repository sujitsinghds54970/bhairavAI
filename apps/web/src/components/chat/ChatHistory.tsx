"use client";

import { useEffect, useState } from "react";
import { MessageSquare, Plus, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { deleteChatHistoryThread, fetchChatHistory } from "@/lib/api";
import type { ChatHistoryItem } from "@/lib/types";

interface ChatHistoryProps {
  selectedThreadId: string | null;
  refreshToken: number;
  onSelect: (item: ChatHistoryItem) => void;
  onNewChat: () => void;
}

export function ChatHistory({
  selectedThreadId,
  refreshToken,
  onSelect,
  onNewChat,
}: ChatHistoryProps): React.JSX.Element {
  const [history, setHistory] = useState<ChatHistoryItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [deletingThread, setDeletingThread] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchChatHistory()
      .then((items) => {
        if (active) {
          setHistory(items);
          setError(null);
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load chat history.");
        }
      });
    return () => {
      active = false;
    };
  }, [refreshToken]);

  async function deleteThread(item: ChatHistoryItem): Promise<void> {
    setDeletingThread(item.thread_id);
    setError(null);
    try {
      await deleteChatHistoryThread(item.thread_id);
      setHistory((items) => items.filter((entry) => entry.thread_id !== item.thread_id));
      if (item.thread_id === selectedThreadId) onNewChat();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not delete this conversation.");
    } finally {
      setDeletingThread(null);
    }
  }

  return (
    <section className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-3">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Chat history
        </h2>
        <Button type="button" size="sm" variant="outline" onClick={onNewChat}>
          <Plus size={14} /> New Chat
        </Button>
      </div>
      {error && <p role="alert" className="mb-2 text-xs text-red-300">{error}</p>}
      <div className="flex gap-2 overflow-x-auto pb-1">
        {history.map((item) => (
          <div
            key={item.thread_id}
            className={`flex min-w-48 max-w-64 items-center gap-2 rounded-lg border px-3 py-2 ${
              selectedThreadId === item.thread_id
                ? "border-teal-300/30 bg-teal-300/[0.06]"
                : "border-white/[0.07] bg-black/10"
            }`}
          >
            <button
              type="button"
              onClick={() => onSelect(item)}
              className="min-w-0 flex-1 text-left"
              title={item.title}
            >
              <span className="flex items-center gap-2 truncate text-xs">
                <MessageSquare size={13} className="shrink-0 text-teal-300" />
                {item.title}
              </span>
              <time className="mt-1 block pl-5 text-[10px] text-muted-foreground">
                {new Date(item.created_at).toLocaleDateString()}
              </time>
            </button>
            <button
              type="button"
              aria-label={`Delete ${item.title}`}
              disabled={deletingThread === item.thread_id}
              onClick={() => void deleteThread(item)}
              className="rounded p-1 text-muted-foreground hover:bg-red-400/10 hover:text-red-200 disabled:opacity-50"
            >
              <Trash2 size={13} />
            </button>
          </div>
        ))}
        {history.length === 0 && !error && (
          <p className="px-2 py-3 text-xs text-muted-foreground">No saved chats yet.</p>
        )}
      </div>
    </section>
  );
}
