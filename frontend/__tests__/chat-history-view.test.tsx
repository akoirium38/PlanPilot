import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatHistory } from "@/components/chat-history";
import { PAGE_SIZE, type ChatMessage, type ChatSource } from "@/lib/chat/history";
import type { MemberRole } from "@/lib/plan/types";

function message(i: number): ChatMessage {
  return {
    id: `c${i}`,
    role: "user",
    author_id: "u1",
    content: `message ${i}`,
    tool_calls: null,
    created_at: new Date(Date.UTC(2027, 0, 1) - i * 60_000).toISOString(),
  };
}

function fakeSource(
  opts: { role?: MemberRole | null; messages?: ChatMessage[]; failMessages?: boolean } = {},
): ChatSource {
  const role = opts.role === undefined ? "leader" : opts.role;
  return {
    currentUserId: async () => "u1",
    viewerRole: async () => role,
    messages: opts.failMessages
      ? async () => {
          throw new Error("down");
        }
      : async () => opts.messages ?? [],
  };
}

describe("ChatHistory", () => {
  // Without globals, Testing Library does not clean up between tests on its own.
  afterEach(() => cleanup());

  it("shows the empty state when there are no messages", async () => {
    render(<ChatHistory projectId="p1" source={fakeSource()} />);
    expect(await screen.findByText("Describe a change to your plan.")).toBeTruthy();
  });

  it("shows messages oldest-first", async () => {
    // Source returns newest-first; the panel should show message 1 above message 0.
    render(<ChatHistory projectId="p1" source={fakeSource({ messages: [message(0), message(1)] })} />);
    const items = await screen.findAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("message 1"),
      expect.stringContaining("message 0"),
    ]);
  });

  it("says 'No access' for members", async () => {
    render(<ChatHistory projectId="p1" source={fakeSource({ role: "member" })} />);
    expect(await screen.findByText("No access to the chat.")).toBeTruthy();
  });

  it("shows a retry button when loading fails", async () => {
    render(<ChatHistory projectId="p1" source={fakeSource({ failMessages: true })} />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("offers 'Load older messages' when a full page plus one exists", async () => {
    const full = Array.from({ length: PAGE_SIZE + 1 }, (_, i) => message(i));
    render(<ChatHistory projectId="p1" source={fakeSource({ messages: full })} />);
    expect(await screen.findByRole("button", { name: "Load older messages" })).toBeTruthy();
  });

  it("loads older messages when the button is pressed", async () => {
    const newest = Array.from({ length: PAGE_SIZE + 1 }, (_, i) => message(i));
    const older = [message(PAGE_SIZE + 1)];
    const messagesFn = vi
      .fn()
      .mockResolvedValueOnce(newest)
      .mockResolvedValueOnce(older);
    const source: ChatSource = {
      currentUserId: async () => "u1",
      viewerRole: async () => "leader",
      messages: messagesFn,
    };
    render(<ChatHistory projectId="p1" source={source} />);
    fireEvent.click(await screen.findByRole("button", { name: "Load older messages" }));
    expect(await screen.findByText(`message ${PAGE_SIZE + 1}`)).toBeTruthy();
    // The first page showed messages 0..49, so the oldest shown (49) is the cursor.
    expect(messagesFn.mock.calls[1][1]).toBe(newest[PAGE_SIZE - 1].created_at);
  });
});
