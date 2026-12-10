// Chat history loading (workflow 2.8). Pages are newest-first from the source;
// the result is returned oldest-first so the panel reads top to bottom.

import { canEditPlan } from "@/lib/plan/access";
import type { MemberRole } from "@/lib/plan/types";

export const PAGE_SIZE = 50; // assumption from workflow 2.8

export type ChatRole = "user" | "assistant" | "system";

export type ChatMessage = {
  id: string;
  role: ChatRole;
  author_id: string | null;
  content: string;
  tool_calls: unknown | null;
  created_at: string; // ISO timestamp
};

export interface ChatSource {
  currentUserId(): Promise<string | null>;
  // The viewer's role in the project, or null if they are not a member.
  viewerRole(projectId: string): Promise<MemberRole | null>;
  // Messages older than `before` (or the newest if null), newest first.
  messages(projectId: string, before: string | null, limit: number): Promise<ChatMessage[]>;
}

export type HistoryPage =
  | { status: "ok"; messages: ChatMessage[]; hasMore: boolean }
  | { status: "unauthenticated" }
  | { status: "no_access" }
  | { status: "error"; message: string };

export const HISTORY_ERROR_MESSAGE = "Could not load chat history. Please try again.";

export async function loadHistoryPage(
  source: ChatSource,
  projectId: string,
  before: string | null = null,
): Promise<HistoryPage> {
  try {
    const userId = await source.currentUserId();
    if (!userId) return { status: "unauthenticated" };

    // Only leader and co-lead see the chat; members and non-members get no access.
    const role = await source.viewerRole(projectId);
    if (!role || !canEditPlan(role)) return { status: "no_access" };

    // Ask for one extra row to know whether older messages exist.
    const rows = await source.messages(projectId, before, PAGE_SIZE + 1);
    const hasMore = rows.length > PAGE_SIZE;
    const messages = rows.slice(0, PAGE_SIZE).reverse();
    return { status: "ok", messages, hasMore };
  } catch {
    return { status: "error", message: HISTORY_ERROR_MESSAGE };
  }
}
