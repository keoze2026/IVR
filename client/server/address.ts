/**
 * Who is calling, for the `X-Forwarded-For` sent to Django.
 *
 * Django locks out an address after too many failed sign-ins, and checks
 * `APIKey.allowed_cidrs`, against the first entry. The address is the socket's
 * own peer: a browser is free to put anything in the header. Set
 * TRUST_PROXY_XFF=1 only behind a proxy that overwrites the header (nginx in
 * production); then what it says comes first and this hop is appended.
 */

import type { Context } from "hono";

export function forwardedFor(c: Context): string {
  // Typed loosely: the adapter's env shape is not part of Hono's contract.
  const incoming = (c.env as { incoming?: { socket?: { remoteAddress?: string } } })
    ?.incoming;
  const inbound =
    process.env.TRUST_PROXY_XFF === "1" ? c.req.header("x-forwarded-for") : undefined;
  return [inbound, incoming?.socket?.remoteAddress].filter(Boolean).join(", ");
}
