/**
 * Step two of signing in: the six digits from an authenticator app.
 *
 * The first time, it also shows the QR code that links the app. That is the
 * only time the code is shown; a lost phone is reset by an administrator.
 */

import qrcode from "qrcode-generator";
import { useMemo, useState, type FormEvent } from "react";

import { Button, Field, Input } from "@/components/ui";
import { ApiError } from "@/lib/errors";
import { secondStep, type Door, type SecondStep } from "@/lib/signIn";

/** One SVG path: crisp at any size, and no image request. */
function QrCode({ value }: { value: string }) {
  const { size, path } = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(value);
    qr.make();
    const count = qr.getModuleCount();
    let d = "";
    for (let y = 0; y < count; y += 1) {
      for (let x = 0; x < count; x += 1) if (qr.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
    }
    return { size: count, path: d };
  }, [value]);

  return (
    <svg
      role="img"
      aria-label="QR code for your authenticator app"
      viewBox={`-4 -4 ${size + 8} ${size + 8}`}
      shapeRendering="crispEdges"
      className="mx-auto size-48 rounded-lg border border-edge bg-[#fff]"
    >
      <path d={path} fill="#000" />
    </svg>
  );
}

export function TwoStepForm({
  door,
  step,
  onDone,
  onRestart,
}: {
  door: Door;
  step: SecondStep;
  onDone: () => void;
  onRestart: (message?: string) => void;
}) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await secondStep(door, step.challenge, code);
      onDone();
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "challenge_expired") {
        onRestart("That took too long. Sign in again.");
        return;
      }
      setCode("");
      setError(cause instanceof Error ? cause.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5" noValidate>
      {step.mfa === "setup" && step.otpauth_uri ? (
        <div className="space-y-4">
          <h2 className="display text-2xl text-chalk">Set up two-step sign-in</h2>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-ash">
            <li>Install Google Authenticator (or a similar app) on your phone.</li>
            <li>In the app, add an account and scan this code.</li>
            <li>Type the six digits it shows below.</li>
          </ol>
          <QrCode value={step.otpauth_uri} />
          <div className="text-center text-xs text-ash">
            <a href={step.otpauth_uri} className="font-semibold text-signal underline">
              On this phone? Open the app
            </a>
            <p className="mt-2">Or type this key into the app:</p>
            <code className="break-all font-mono text-chalk">
              {step.secret?.match(/.{1,4}/g)?.join(" ")}
            </code>
          </div>
        </div>
      ) : (
        <div>
          <h2 className="display text-2xl text-chalk">Enter your six-digit code</h2>
          <p className="mt-1 text-sm text-ash">
            Open your authenticator app. Lost your phone? Ask your administrator
            to reset two-step sign-in.
          </p>
        </div>
      )}

      <Field label="Six-digit code" htmlFor="mfa-code" error={error ?? undefined}>
        <Input
          id="mfa-code"
          inputMode="numeric"
          autoComplete="one-time-code"
          autoFocus
          maxLength={6}
          className="font-mono text-lg tracking-[0.4em]"
          value={code}
          invalid={Boolean(error)}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        />
      </Field>
      <Button
        type="submit"
        variant="primary"
        loading={busy}
        disabled={code.length !== 6}
        className="w-full"
      >
        {busy ? "Checking…" : "Sign in"}
      </Button>
      <Button type="button" variant="ghost" className="w-full" onClick={() => onRestart()}>
        Back
      </Button>
    </form>
  );
}
