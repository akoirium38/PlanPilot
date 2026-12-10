import { describe, expect, it, vi } from "vitest";
import {
  MESSAGES,
  logInWithEmail,
  signUpWithEmail,
  type AuthApi,
} from "@/lib/auth/auth";

function mockAuth(overrides: Partial<AuthApi> = {}): AuthApi {
  return {
    signUp: vi.fn().mockResolvedValue({
      data: { user: { identities: [{}] }, session: null },
      error: null,
    }),
    signInWithPassword: vi.fn().mockResolvedValue({ data: {}, error: null }),
    ...overrides,
  };
}

describe("signUpWithEmail", () => {
  it("asks the user to confirm email when no session is returned", async () => {
    const result = await signUpWithEmail(mockAuth(), "dev@example.com", "longenough");
    expect(result).toEqual({ status: "ok", needsConfirmation: true });
  });

  it("returns ok without confirmation when a session is returned", async () => {
    const auth = mockAuth({
      signUp: vi.fn().mockResolvedValue({
        data: { user: { identities: [{}] }, session: {} },
        error: null,
      }),
    });
    expect(await signUpWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "ok",
      needsConfirmation: false,
    });
  });

  it("reports an already-used email (error code)", async () => {
    const auth = mockAuth({
      signUp: vi.fn().mockResolvedValue({
        data: { user: null, session: null },
        error: { code: "user_already_exists", message: "User already registered" },
      }),
    });
    expect(await signUpWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.emailTaken,
    });
  });

  it("reports an already-used email when Supabase returns no identities", async () => {
    const auth = mockAuth({
      signUp: vi.fn().mockResolvedValue({
        data: { user: { identities: [] }, session: null },
        error: null,
      }),
    });
    expect(await signUpWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.emailTaken,
    });
  });

  it("reports a server error when the request throws (timeout / network)", async () => {
    const auth = mockAuth({
      signUp: vi.fn().mockRejectedValue(new Error("timeout")),
    });
    expect(await signUpWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.serverError,
    });
  });
});

describe("logInWithEmail", () => {
  it("returns ok on valid credentials", async () => {
    expect(await logInWithEmail(mockAuth(), "dev@example.com", "longenough")).toEqual({
      status: "ok",
      needsConfirmation: false,
    });
  });

  it("uses the generic wrong-credentials message", async () => {
    const auth = mockAuth({
      signInWithPassword: vi.fn().mockResolvedValue({
        data: null,
        error: { code: "invalid_credentials", message: "Invalid login credentials" },
      }),
    });
    expect(await logInWithEmail(auth, "dev@example.com", "wrong")).toEqual({
      status: "error",
      message: MESSAGES.wrongCredentials,
    });
  });

  it("asks for confirmation when the email is not confirmed", async () => {
    const auth = mockAuth({
      signInWithPassword: vi.fn().mockResolvedValue({
        data: null,
        error: { code: "email_not_confirmed", message: "Email not confirmed" },
      }),
    });
    expect(await logInWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.emailNotConfirmed,
    });
  });

  it("shows the rate-limit message on too many attempts", async () => {
    const auth = mockAuth({
      signInWithPassword: vi.fn().mockResolvedValue({
        data: null,
        error: { code: "over_request_rate_limit", status: 429, message: "Too many requests" },
      }),
    });
    expect(await logInWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.rateLimited,
    });
  });

  it("reports a server error on a thrown exception", async () => {
    const auth = mockAuth({
      signInWithPassword: vi.fn().mockRejectedValue(new Error("network down")),
    });
    expect(await logInWithEmail(auth, "dev@example.com", "longenough")).toEqual({
      status: "error",
      message: MESSAGES.serverError,
    });
  });
});
