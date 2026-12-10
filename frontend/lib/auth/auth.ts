// Sign up and log in calls to Supabase Auth, with error messages mapped
// to workflow 2.1. The client is passed in so tests can use a mock.

export type AuthOutcome =
  | { status: "ok"; needsConfirmation: boolean }
  | { status: "error"; message: string };

// The subset of supabase.auth that this module uses.
export type AuthApi = {
  signUp: (credentials: {
    email: string;
    password: string;
    options?: { emailRedirectTo?: string };
  }) => Promise<{ data: { user: { identities?: unknown[] } | null; session: unknown }; error: AuthErrorLike | null }>;
  signInWithPassword: (credentials: {
    email: string;
    password: string;
  }) => Promise<{ data: unknown; error: AuthErrorLike | null }>;
};

export type AuthErrorLike = { code?: string; status?: number; message: string };

export const MESSAGES = {
  emailTaken: "This email is already used. Try logging in instead.",
  wrongCredentials: "Wrong email or password.",
  emailNotConfirmed: "Confirm your email first. Check your inbox for the link.",
  rateLimited: "Too many attempts. Wait a few minutes and try again.",
  serverError: "Server problem. Please try again.",
} as const;

// Maps a Supabase error to a user-facing message (workflow 2.1 edge cases).
export function mapAuthError(error: AuthErrorLike): { message: string; needsConfirmation: boolean } {
  const code = error.code ?? "";
  if (code === "user_already_exists" || error.status === 422) {
    return { message: MESSAGES.emailTaken, needsConfirmation: false };
  }
  if (code === "invalid_credentials") {
    return { message: MESSAGES.wrongCredentials, needsConfirmation: false };
  }
  if (code === "email_not_confirmed") {
    return { message: MESSAGES.emailNotConfirmed, needsConfirmation: true };
  }
  if (code.includes("rate_limit") || error.status === 429) {
    return { message: MESSAGES.rateLimited, needsConfirmation: false };
  }
  return { message: MESSAGES.serverError, needsConfirmation: false };
}

export async function signUpWithEmail(
  auth: AuthApi,
  email: string,
  password: string,
  redirectTo?: string,
): Promise<AuthOutcome> {
  try {
    const { data, error } = await auth.signUp({
      email,
      password,
      options: redirectTo ? { emailRedirectTo: redirectTo } : undefined,
    });
    if (error) {
      return { status: "error", message: mapAuthError(error).message };
    }
    // Supabase returns a user with no identities when the email is already registered.
    if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) {
      return { status: "error", message: MESSAGES.emailTaken };
    }
    // No session yet means the user must confirm their email first.
    return { status: "ok", needsConfirmation: data.session === null };
  } catch {
    return { status: "error", message: MESSAGES.serverError };
  }
}

export async function logInWithEmail(
  auth: AuthApi,
  email: string,
  password: string,
): Promise<AuthOutcome> {
  try {
    const { error } = await auth.signInWithPassword({ email, password });
    if (error) {
      const mapped = mapAuthError(error);
      return { status: "error", message: mapped.message };
    }
    return { status: "ok", needsConfirmation: false };
  } catch {
    return { status: "error", message: MESSAGES.serverError };
  }
}
