"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Bot, LoaderCircle } from "lucide-react";

import { MessageBubble } from "@/components/chat/MessageBubble";
import { fetchSharedConversation, type SharedConversation } from "@/lib/api";

export default function SharedConversationPage(): React.JSX.Element {
  const params = useParams<{ id: string }>();
  const [conversation, setConversation] = useState<SharedConversation | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchSharedConversation(params.id)
      .then((result) => {
        if (active) setConversation(result);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load this conversation.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [params.id]);

  return (
    <main className="min-h-screen bg-background px-4 py-8 text-foreground sm:px-8">
      <div className="mx-auto max-w-3xl">
        <header className="mb-10 flex items-center justify-between border-b border-border pb-5">
          <Link href="/landing" className="flex items-center gap-2 font-semibold">
            <Bot className="text-primary" size={20} />
            Bhairav
          </Link>
          <span className="text-xs text-muted-foreground">Read-only shared conversation</span>
        </header>
        {loading ? (
          <div className="flex items-center justify-center gap-2 py-24 text-muted-foreground">
            <LoaderCircle className="animate-spin" size={17} />
            Loading conversation…
          </div>
        ) : error ? (
          <p role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">
            {error}
          </p>
        ) : (
          <section aria-label="Shared conversation" className="space-y-7">
            {conversation?.messages.map((message, index) => (
              <article
                key={`${index}-${message.role}`}
                className={`rounded-2xl px-4 py-3 sm:px-5 ${
                  message.role === "user"
                    ? "ml-auto max-w-[90%] bg-primary/10"
                    : "text-foreground"
                }`}
              >
                {message.role === "assistant" ? (
                  <MessageBubble content={message.content} />
                ) : (
                  <p className="whitespace-pre-wrap text-sm leading-7">{message.content}</p>
                )}
              </article>
            ))}
            <p className="border-t border-border pt-4 text-center text-xs text-muted-foreground">
              This shared transcript is read-only.
            </p>
          </section>
        )}
      </div>
    </main>
  );
}
