"use client";

import { useEffect, useState } from "react";
import {
  loadHistoryPage,
  type ChatMessage,
  type ChatSource,
} from "@/lib/chat/history";
import { createSupabaseChatSource } from "@/lib/chat/supabase-source";

type Props = {
  projectId: string;
  // Injected in tests; the app uses the Supabase source.
  source?: ChatSource;
};

type State =
  | { phase: "loading" }
  | { phase: "no_access" }
  | { phase: "unauthenticated" }
  | { phase: "error"; message: string }
  | {
      phase: "ready";
      messages: ChatMessage[];
      hasMore: boolean;
      olderError: boolean;
      loadingOlder: boolean;
    };

const ROLE_LABEL: Record<ChatMessage["role"], string> = {
  user: "Plan editor",
  assistant: "PlanPilot",
  system: "System",
};

export function ChatHistory({ projectId, source }: Props) {
  const [state, setState] = useState<State>({ phase: "loading" });

  useEffect(() => {
    let cancelled = false;
    const chatSource = source ?? createSupabaseChatSource();
    loadHistoryPage(chatSource, projectId).then((page) => {
      if (cancelled) return;
      setState(toState(page));
    });
    return () => {
      cancelled = true;
    };
  }, [projectId, source]);

  async function loadOlder(current: Extract<State, { phase: "ready" }>) {
    const oldest = current.messages[0];
    if (!oldest) return;
    setState({ ...current, loadingOlder: true, olderError: false });
    const page = await loadHistoryPage(source ?? createSupabaseChatSource(), projectId, oldest.created_at);
    if (page.status === "ok") {
      setState({
        phase: "ready",
        messages: [...page.messages, ...current.messages],
        hasMore: page.hasMore,
        olderError: false,
        loadingOlder: false,
      });
    } else {
      setState({ ...current, loadingOlder: false, olderError: true });
    }
  }

  function retryInitial() {
    setState({ phase: "loading" });
    loadHistoryPage(source ?? createSupabaseChatSource(), projectId).then((page) => {
      setState(toState(page));
    });
  }

  if (state.phase === "loading") return <p>Loading chat...</p>;
  if (state.phase === "unauthenticated") return null;
  if (state.phase === "no_access") return <p>No access to the chat.</p>;
  if (state.phase === "error") {
    return (
      <section aria-label="Chat">
        <p role="alert">{state.message}</p>
        <button type="button" onClick={retryInitial}>
          Retry
        </button>
      </section>
    );
  }

  return (
    <section aria-label="Chat">
      <h2>Chat</h2>
      {state.olderError && (
        <p role="alert">
          Could not load older messages. <button type="button" onClick={() => loadOlder(state)}>Retry</button>
        </p>
      )}
      {state.hasMore && (
        <button type="button" onClick={() => loadOlder(state)} disabled={state.loadingOlder}>
          {state.loadingOlder ? "Loading..." : "Load older messages"}
        </button>
      )}
      {state.messages.length === 0 ? (
        <p>Describe a change to your plan.</p>
      ) : (
        <ul>
          {state.messages.map((message) => (
            <li key={message.id}>
              <strong>{ROLE_LABEL[message.role]}</strong>{" "}
              <time dateTime={message.created_at}>{formatTime(message.created_at)}</time>
              <p>{message.content}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function toState(page: Awaited<ReturnType<typeof loadHistoryPage>>): State {
  switch (page.status) {
    case "ok":
      return {
        phase: "ready",
        messages: page.messages,
        hasMore: page.hasMore,
        olderError: false,
        loadingOlder: false,
      };
    case "no_access":
      return { phase: "no_access" };
    case "unauthenticated":
      return { phase: "unauthenticated" };
    case "error":
      return { phase: "error", message: page.message };
  }
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}
