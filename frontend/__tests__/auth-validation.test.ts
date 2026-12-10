import { describe, expect, it } from "vitest";
import { MIN_PASSWORD_LENGTH, validateCredentials } from "@/lib/auth/validation";

describe("validateCredentials", () => {
  it("accepts a valid sign-up", () => {
    expect(
      validateCredentials({ email: "dev@example.com", password: "longenough" }, "signup"),
    ).toEqual({});
  });

  it("requires an email", () => {
    expect(validateCredentials({ email: "  ", password: "x" }, "login").email).toBe(
      "Enter your email.",
    );
  });

  it("rejects a malformed email", () => {
    expect(validateCredentials({ email: "dev@", password: "x" }, "login").email).toBe(
      "Enter a valid email address.",
    );
  });

  it("requires a password when logging in", () => {
    expect(validateCredentials({ email: "dev@example.com", password: "" }, "login").password).toBe(
      "Enter your password.",
    );
  });

  it("enforces the minimum length only on sign-up", () => {
    const short = "a".repeat(MIN_PASSWORD_LENGTH - 1);
    expect(validateCredentials({ email: "dev@example.com", password: short }, "signup").password)
      .toContain("at least");
    expect(validateCredentials({ email: "dev@example.com", password: short }, "login")).toEqual({});
  });
});
