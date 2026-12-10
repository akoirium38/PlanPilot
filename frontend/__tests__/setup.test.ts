import { describe, expect, it } from "vitest";

// Smoke test: confirms the test runner works. Feature tests start with task 3.1.
describe("test setup", () => {
  it("runs", () => {
    expect(1 + 1).toBe(2);
  });
});
