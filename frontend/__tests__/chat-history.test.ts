import { describe, expect, it, vi } from "vitest";
import {
  HISTORY_ERROR_MESSAGE,
  PAGE_SIZE,
  loadHistoryPage,
  type ChatMessage,
  type ChatSource,
} from "@/lib/chat/history";
import type { MemberRole } from "@/lib/plan/types";

// Builds messages newest-first, as the source returns them. i = 0 is the newest.
function newestFirst(count: number): ChatMessage[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `c${i}`,
    role: "user" as const,
    author_id: "u1",
    content: `message ${i}`,
    tool_calls: null,
    created_at: new Date(Date.UTC(2027, 0, 1, 0, 0, 0) - i * 60_000).toISOString(),
  }));
}

function source(overrides: Partial<ChatSource> = {}, role: MemberRole | null = "leader"): ChatSource {
  return {
    currentUserId: vi.fn().mockResolvedValue("u1"),
    viewerRole: vi.fn().mockResolvedValue(role),
    messages: vi.fn().mockResolvedValue(newestFirst(3)),
    ...overrides,
  };
}

describe("loadHistoryPage", () => {
  it("returns messages oldest-first for a leader", async () => {
    const result = await loadHistoryPage(source(), "p1");
    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(result.messages.map((m) => m.content)).toEqual(["message 2", "message 1", "message 0"]);
    expect(result.hasMore).toBe(false);
  });

  it("allows co-leads", async () => {
    const result = await loadHistoryPage(source({}, "co_lead"), "p1");
    expect(result.status).toBe("ok");
  });

  it("gives members no access", async () => {
    expect(await loadHistoryPage(source({}, "member"), "p1")).toEqual({ status: "no_access" });
  });

  it("gives non-members no access", async () => {
    expect(await loadHistoryPage(source({}, null), "p1")).toEqual({ status: "no_access" });
  });

  it("returns unauthenticated when nobody is logged in", async () => {
    expect(
      await loadHistoryPage(source({ currentUserId: vi.fn().mockResolvedValue(null) }), "p1"),
    ).toEqual({ status: "unauthenticated" });
  });

  it("requests one extra row and reports hasMore when a full page plus one comes back", async () => {
    const messages = vi.fn().mockResolvedValue(newestFirst(PAGE_SIZE + 1));
    const result = await loadHistoryPage(source({ messages }), "p1");
    expect(messages).toHaveBeenCalledWith("p1", null, PAGE_SIZE + 1);
    expect(result.status === "ok" && result.messages.length).toBe(PAGE_SIZE);
    expect(result.status === "ok" && result.hasMore).toBe(true);
  });

  it("passes the cursor through for older pages", async () => {
    const messages = vi.fn().mockResolvedValue([]);
    await loadHistoryPage(source({ messages }), "p1", "2027-01-01T00:00:00.000Z");
    expect(messages).toHaveBeenCalledWith("p1", "2027-01-01T00:00:00.000Z", PAGE_SIZE + 1);
  });

  it("returns an empty history without error", async () => {
    const result = await loadHistoryPage(source({ messages: vi.fn().mockResolvedValue([]) }), "p1");
    expect(result).toEqual({ status: "ok", messages: [], hasMore: false });
  });

  it("returns a generic error when the request throws", async () => {
    const result = await loadHistoryPage(
      source({ messages: vi.fn().mockRejectedValue(new Error("timeout")) }),
      "p1",
    );
    expect(result).toEqual({ status: "error", message: HISTORY_ERROR_MESSAGE });
  });
});
