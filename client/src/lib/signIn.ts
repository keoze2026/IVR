/**
 * Signing in. Two steps: a name with a code or password, then the six digits
 * from an authenticator app. Used by both sign-in pages.
 */

import { ApiError } from "./errors";

export type Door = "admin" | "staff";

export interface SecondStep {
  /** `setup` the first time: the person has no authenticator app linked yet. */
  mfa: "setup" | "verify";
  challenge: string;
  secret?: string;
  otpauth_uri?: string;
}

async function post(path: string, body: object): Promise<SecondStep | null> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(
      503, null, "Could not reach the server. Check your connection and try again.",
    );
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, payload?.error ?? null, "Sign in failed.");
  }
  return payload?.mfa ? (payload as SecondStep) : null;
}

/** The second step to show, or null when already signed in. */
export const firstStep = (door: Door, username: string, secret: string) =>
  door === "admin"
    ? post("/bff/admin/login", { username, password: secret })
    : post("/bff/staff-login", { username, code: secret });

export const secondStep = (door: Door, challenge: string, code: string) =>
  post("/bff/mfa", { door, challenge, code });
