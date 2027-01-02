/**
 * Session endpoints.
 *
 * Signing in is two requests: a name with a code or password, then the six
 * digits from an authenticator app. Django decides both; no session exists
 * here until it has handed over a token. What goes back to the browser after
 * the first request is a challenge that opens nothing by itself.
 *
 * Access keys (`ivrk_`) are for machines calling the API and cannot open a
 * portal session, which would be a way in with no second step.
 */

import { Hono, type Context } from "hono";

import { forwardedFor } from "../address.js";
import { pwaRoutes } from "../pwa.js";
import { apiUrl, safeJson } from "../upstream.js";
import { getWebSocketToken } from "./provider.js";
import { createSession, destroySession, readSession } from "./session.js";

type Door = "admin" | "staff";

interface SignInAnswer {
  token?: string;
  user?: { username: string; is_superuser: boolean };
  mfa?: "setup" | "verify";
  challenge?: string;
  is_superuser?: boolean;
  secret?: string;
  otpauth_uri?: string;
  error?: { code?: string };
}

const problem = (
  c: Context,
  status: 401 | 403 | 429 | 502 | 503,
  code: string,
  message: string,
) => c.json({ error: { code, message } }, status);

/** Ask Django, then open a session, pass on the second step, or refuse. */
async function signIn(
  c: Context,
  door: Door,
  path: string,
  body: Record<string, string>,
  refusal: string,
) {
  let upstream: Response;
  try {
    upstream = await fetch(apiUrl(path), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Forwarded-For": forwardedFor(c),
      },
      body: JSON.stringify(body),
    });
  } catch {
    return problem(
      c, 502, "upstream_unreachable",
      "The service is not responding. Try again shortly.",
    );
  }

  const answer = (await safeJson(upstream)) as SignInAnswer | null;

  // Being locked out is the one failure a person can act on, so it is said.
  // Everything else is one vague refusal, which tells a guesser nothing.
  if (upstream.status === 429) {
    return problem(
      c, 429, "too_many_attempts",
      "Too many attempts. Wait 15 minutes, or ask your administrator for help.",
    );
  }
  if (upstream.status >= 500 || (upstream.ok && !answer)) {
    return problem(
      c, 503, "upstream_unavailable",
      "The service is unavailable. Try again shortly.",
    );
  }
  if (!upstream.ok) {
    return problem(c, 401, answer?.error?.code ?? "invalid_credentials", refusal);
  }

  // Only platform administrators may use the administration door. The server
  // would refuse everybody else every record behind it anyway.
  if (door === "admin" && !(answer?.user?.is_superuser ?? answer?.is_superuser)) {
    return problem(
      c, 403, "not_an_administrator",
      "That account is not a system administrator.",
    );
  }

  if (answer?.mfa) {
    const { mfa, challenge, secret, otpauth_uri } = answer;
    return c.json({ mfa, challenge, secret, otpauth_uri });
  }
  if (!answer?.token || !answer.user) {
    return problem(c, 503, "upstream_unavailable", "The service is unavailable.");
  }
  await createSession(
    c, answer.token, door === "admin" ? "admin" : "key", answer.user.username,
  );
  return c.json({ user: answer.user });
}

const text = (value: unknown) => (typeof value === "string" ? value : "");

async function fields(c: Context): Promise<Record<string, unknown>> {
  const body: unknown = await c.req.json().catch(() => null);
  return body && typeof body === "object" ? (body as Record<string, unknown>) : {};
}

export const authRoutes = new Hono();

// The service worker lives under /bff with the other server routes.
authRoutes.route("/", pwaRoutes);

/** Administrator: a username and a password. */
authRoutes.post("/admin/login", async (c) => {
  const body = await fields(c);
  const refusal = "That username and password were not accepted.";
  const username = text(body.username).trim();
  const password = text(body.password);
  if (!username || !password) return problem(c, 401, "invalid_credentials", refusal);
  return signIn(c, "admin", "auth/login/", { username, password }, refusal);
});

/** Employee: their name and the access code they were issued. */
authRoutes.post("/staff-login", async (c) => {
  const body = await fields(c);
  const refusal = "That name and code were not accepted.";
  const username = text(body.username).trim();
  const password = text(body.code).trim();
  if (!username || !password) return problem(c, 401, "invalid_credentials", refusal);
  return signIn(c, "staff", "auth/login/", { username, password }, refusal);
});

/** Step two, for both: the six digits. */
authRoutes.post("/mfa", async (c) => {
  const body = await fields(c);
  return signIn(
    c,
    body.door === "admin" ? "admin" : "staff",
    "auth/mfa/",
    { challenge: text(body.challenge), code: text(body.code) },
    "That six-digit code was not accepted.",
  );
});

authRoutes.post("/logout", async (c) => {
  await destroySession(c);
  return c.body(null, 204);
});

authRoutes.get("/ws-token", async (c) => {
  const session = await readSession(c);
  if (!session) {
    return c.json(
      { error: { code: "not_authenticated", message: "No session." } },
      401,
    );
  }
  return c.json(getWebSocketToken(session));
});
