/**
 * The BFF.
 *
 * Two jobs: hold the API key server-side, and give the browser a session. It
 * is not an application — no business logic lives here, and anything that
 * looks like a decision belongs in Django where it can be audited.
 *
 * In production it also serves the built SPA, so the whole portal is one
 * origin and CORS never enters the picture.
 */

import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { serve } from "@hono/node-server";
import { serveStatic } from "@hono/node-server/serve-static";
import { Hono } from "hono";
import { logger } from "hono/logger";

import { authRoutes } from "./auth/routes.js";
import { readSession } from "./auth/session.js";
import { proxyRoutes } from "./proxy.js";
import { securityHeaders } from "./security.js";
import { apiBase, apiUrl, safeJson } from "./upstream.js";

const here = dirname(fileURLToPath(import.meta.url));
const distDir = resolve(here, "..", "dist");

/** The page shell, read once: it only changes with a new image. */
const shell = existsSync(distDir) ? readFileSync(join(distDir, "index.html"), "utf8") : "";

const app = new Hono();
app.use("*", logger());
app.use("*", securityHeaders(shell));

// --- health -----------------------------------------------------------
app.get("/bff/health", (c) => c.json({ status: "ok", upstream: apiBase() }));

// --- session ----------------------------------------------------------
app.route("/bff", authRoutes);

/**
 * Identity for the SPA.
 *
 * Proxied from /api/v1/me/, which the backend now implements. The 404 branch
 * remains for a backend predating it, but note what it costs: with no role and
 * no capabilities, `capabilitiesFor` returns an empty set and the portal hides
 * every control rather than showing them all. That is a deliberately visible
 * failure — an operator staring at an empty page asks why, where a portal that
 * quietly offered buttons which only 403 would waste more of their time.
 */
app.get("/bff/me", async (c) => {
  const session = await readSession(c);
  if (!session) {
    return c.json(
      { error: { code: "not_authenticated", message: "No session." } },
      401,
    );
  }

  const upstream = await fetch(apiUrl("me/"), {
    headers: { Authorization: `Bearer ${session.credential}`, Accept: "application/json" },
  });

  if (upstream.status === 404) {
    return c.json({
      user: null,
      api_key: null,
      organization: null,
      role: "",
      capabilities: [],
      ceilings: null,
      degraded: "backend has no /me endpoint (see docs/API-GAPS.md G-04)",
    });
  }
  const body = (await safeJson(upstream)) as Record<string, unknown> | null;
  return c.json(
    {
      ...(body ?? {}),
      // Which door they came in by. The administration area is rendered from
      // this rather than from a capability, because a platform administrator
      // has no organisation and therefore no capability list to read.
      session_kind: session.kind,
      session_username: session.username ?? null,
    },
    upstream.status as 200,
  );
});

/** The one thing a visitor may read before signing in: how to reach us. */
app.get("/bff/contact", async (c) => {
  const upstream = await fetch(apiUrl("support/contact/")).catch(() => null);
  if (!upstream?.ok) return c.json({ error: { code: "unavailable" } }, 503);
  return c.json((await safeJson(upstream)) as Record<string, string>);
});

// --- API passthrough --------------------------------------------------
app.route("/bff/api", proxyRoutes);

// --- SPA --------------------------------------------------------------
if (shell) {
  app.use(
    "/assets/*",
    serveStatic({
      root: "./dist",
      // Built files carry a fingerprint in their name, so a browser may keep
      // them for good. The icons and offline page in assets/pwa do not.
      onFound: (path, c) => {
        if (!path.includes("/pwa/")) {
          c.header("Cache-Control", "public, max-age=31536000, immutable");
        }
      },
    }),
  );
  app.use("/favicon.ico", serveStatic({ root: "./dist" }));

  // Client-side routing: anything not under /bff falls through to the shell.
  app.get("*", (c) => {
    if (/^\/(bff|assets)\//.test(c.req.path)) return c.notFound();
    // Always re-checked, so a new build is picked up at the next page load.
    c.header("Cache-Control", "no-cache");
    return c.html(shell);
  });
}

const port = Number(process.env.PORT ?? 8787);

serve({ fetch: app.fetch, port }, (info) => {
  console.log(`BFF listening on http://localhost:${info.port}`);
  console.log(`  upstream: ${apiBase()}`);
  console.log(`  spa:      ${existsSync(distDir) ? distDir : "dev (vite on :5173)"}`);
});

export default app;
