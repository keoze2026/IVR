/** Signing in: no session before the second step, whatever the first says. */

import { Hono } from "hono";
import { afterEach, describe, expect, it, vi } from "vitest";

import { inlineScriptHashes, securityHeaders } from "../security.js";
import { authRoutes } from "./routes.js";

const app = new Hono();
app.use("*", securityHeaders("<script>hi()</script><script src='/x.js'></script>"));
app.route("/bff", authRoutes);

const ENV = { incoming: { socket: { remoteAddress: "172.18.0.9" } } };
let sent: { url: string; init: RequestInit } | undefined;

function django(status: number, body: unknown) {
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    sent = { url, init };
    return new Response(JSON.stringify(body), { status });
  });
}

const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
  app.request(`/bff/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  }, ENV);

afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env.TRUST_PROXY_XFF;
  sent = undefined;
});

describe("signing in", () => {
  it("passes the second step on without opening a session", async () => {
    django(200, { mfa: "verify", challenge: "abc", is_superuser: false });
    const answer = await post("staff-login", { username: "jane", code: "ABCD2346" });
    expect(await answer.json()).toEqual({ mfa: "verify", challenge: "abc" });
    expect(answer.headers.get("set-cookie")).toBeNull();
  });

  it("opens a session after the six digits, and keeps the token here", async () => {
    django(200, { token: "ivrt_x", user: { username: "jane", is_superuser: false } });
    const answer = await post("mfa", { challenge: "abc", code: "123456" });
    expect(sent?.url).toContain("auth/mfa/");
    expect(answer.headers.get("set-cookie")).toContain("ivr_session=");
    expect(await answer.text()).not.toContain("ivrt_x");
  });

  it("keeps ordinary people out of the administration door at both steps", async () => {
    django(200, { mfa: "verify", challenge: "abc", is_superuser: false });
    expect((await post("admin/login", { username: "j", password: "p" })).status).toBe(403);
    django(200, { token: "ivrt_x", user: { username: "jane", is_superuser: false } });
    const answer = await post("mfa", { door: "admin", challenge: "abc", code: "123456" });
    expect(answer.status).toBe(403);
    expect(answer.headers.get("set-cookie")).toBeNull();
  });

  it("no longer accepts an access key", async () => {
    django(200, {});
    expect((await post("login", { apiKey: "ivrk_" + "a".repeat(40) })).status).toBe(404);
  });

  it("says when somebody is locked out, at either door", async () => {
    django(429, {});
    expect((await post("admin/login", { username: "a", password: "b" })).status).toBe(429);
    expect((await post("staff-login", { username: "a", code: "b" })).status).toBe(429);
  });

  it("survives a malformed body", async () => {
    for (const body of [null, [], { username: 1, code: {} }]) {
      expect((await post("staff-login", body)).status).toBe(401);
    }
  });

  it("counts attempts against the visitor, not the proxy in front", async () => {
    django(401, {});
    process.env.TRUST_PROXY_XFF = "1";
    await post("staff-login", { username: "a", code: "b" }, { "X-Forwarded-For": "203.0.113.7" });
    expect((sent?.init.headers as Record<string, string>)["X-Forwarded-For"])
      .toBe("203.0.113.7, 172.18.0.9");
  });
});

describe("security headers", () => {
  it("allow only the page's own inline script", async () => {
    django(401, {});
    const policy = (await post("staff-login", {})).headers.get("content-security-policy");
    const [hash] = inlineScriptHashes("<script>hi()</script>");
    expect(policy).toContain(`script-src 'self' ${hash};`);
    expect(policy).toContain("frame-ancestors 'none'");
  });
});
