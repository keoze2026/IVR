/**
 * Security headers for every page the portal serves.
 *
 * The content policy is the one that matters: a script that did not come from
 * this site does not run, so text typed by a customer cannot become code in an
 * administrator's browser. index.html carries one small inline script, which is
 * allowed by its exact contents rather than by allowing inline scripts.
 */

import { createHash } from "node:crypto";

import type { MiddlewareHandler } from "hono";

/** `'sha256-…'` for each inline script in a page. */
export function inlineScriptHashes(html: string): string[] {
  return [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
    (match) =>
      `'sha256-${createHash("sha256").update(match[1] ?? "").digest("base64")}'`,
  );
}

export function securityHeaders(html: string): MiddlewareHandler {
  const policy = [
    "default-src 'self'",
    ["script-src 'self'", ...inlineScriptHashes(html)].join(" "),
    // styled-components writes its rules into <style> tags.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    // Recordings and uploads may use signed addresses at the file store.
    "media-src 'self' blob: data: https:",
    "connect-src 'self' https: wss: ws:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  return async (c, next) => {
    await next();
    c.header("Content-Security-Policy", policy);
    c.header("X-Content-Type-Options", "nosniff");
    c.header("X-Frame-Options", "DENY");
    c.header("Referrer-Policy", "strict-origin-when-cross-origin");
    c.header("X-Robots-Tag", "noindex, nofollow");
    c.header("Permissions-Policy", "camera=(), geolocation=(), payment=()");
    if (c.req.header("x-forwarded-proto") === "https") {
      c.header("Strict-Transport-Security", "max-age=31536000");
    }
  };
}
