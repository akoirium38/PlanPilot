// Input checks for workflow 2.1 (sign up / log in). Pure functions, no network.

export const MIN_PASSWORD_LENGTH = 8; // assumption: PRD does not set a rule

export type CredentialFields = { email: string; password: string };
export type FieldErrors = Partial<Record<keyof CredentialFields, string>>;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateCredentials(
  input: CredentialFields,
  mode: "signup" | "login",
): FieldErrors {
  const errors: FieldErrors = {};
  const email = input.email.trim();

  if (email === "") {
    errors.email = "Enter your email.";
  } else if (!EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  if (input.password === "") {
    errors.password = "Enter your password.";
  } else if (mode === "signup" && input.password.length < MIN_PASSWORD_LENGTH) {
    errors.password = `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  }

  return errors;
}
