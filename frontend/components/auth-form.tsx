"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import { logInWithEmail, signUpWithEmail, type AuthOutcome } from "@/lib/auth/auth";
import { validateCredentials, type FieldErrors } from "@/lib/auth/validation";

type Mode = "login" | "signup";

export function AuthForm() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [checkEmail, setCheckEmail] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  function switchMode(next: Mode) {
    setMode(next);
    setFieldErrors({});
    setFormError(null);
    setCheckEmail(false);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);

    const errors = validateCredentials({ email, password }, mode);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    setSubmitting(true);
    let outcome: AuthOutcome;
    try {
      const auth = createSupabaseBrowserClient().auth;
      const trimmed = email.trim();
      outcome =
        mode === "signup"
          ? await signUpWithEmail(auth, trimmed, password, `${window.location.origin}/login`)
          : await logInWithEmail(auth, trimmed, password);
    } catch {
      outcome = { status: "error", message: "Server problem. Please try again." };
    }
    setSubmitting(false);

    if (outcome.status === "error") {
      setFormError(outcome.message);
      return;
    }
    if (mode === "signup" && outcome.needsConfirmation) {
      setCheckEmail(true);
      return;
    }
    // Next step after login (project list) is not built yet; go to the home page.
    router.replace("/");
  }

  if (checkEmail) {
    return (
      <section>
        <h1>Check your email</h1>
        <p>We sent a confirmation link to {email.trim()}. Open it to finish signing up.</p>
        <button type="button" onClick={() => switchMode("login")}>
          Back to log in
        </button>
      </section>
    );
  }

  return (
    <section>
      <h1>{mode === "login" ? "Log in" : "Sign up"}</h1>
      <form onSubmit={handleSubmit} noValidate>
        <div>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={fieldErrors.email ? true : undefined}
            aria-describedby={fieldErrors.email ? "email-error" : undefined}
          />
          {fieldErrors.email && <p id="email-error" role="alert">{fieldErrors.email}</p>}
        </div>
        <div>
          <label htmlFor="password">Password</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-invalid={fieldErrors.password ? true : undefined}
            aria-describedby={fieldErrors.password ? "password-error" : undefined}
          />
          {fieldErrors.password && (
            <p id="password-error" role="alert">{fieldErrors.password}</p>
          )}
        </div>
        {formError && <p role="alert">{formError}</p>}
        <button type="submit" disabled={submitting}>
          {submitting ? "Please wait..." : mode === "login" ? "Log in" : "Sign up"}
        </button>
      </form>
      <p>
        {mode === "login" ? "No account yet? " : "Already have an account? "}
        <button type="button" onClick={() => switchMode(mode === "login" ? "signup" : "login")}>
          {mode === "login" ? "Sign up" : "Log in"}
        </button>
      </p>
    </section>
  );
}
