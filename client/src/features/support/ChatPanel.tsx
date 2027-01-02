/** A support conversation, seen from either side. */

import { useEffect, useRef, useState } from "react";

import { Button, ErrorState, Panel, PanelHeader, Textarea, cx } from "@/components/ui";
import { formatDateTime } from "@/lib/format";
import { useChat } from "@/lib/queries/support";

export function ChatPanel({ user, title }: { user?: string; title: string }) {
  const { chat, send } = useChat(user);
  const [draft, setDraft] = useState("");
  const messages = chat.data?.messages ?? [];
  const list = useRef<HTMLDivElement>(null);
  const last = messages.at(-1)?.id;

  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [last]);

  const submit = async () => {
    const body = draft.trim();
    if (!body || send.isPending) return;
    await send.mutateAsync(body).then(() => setDraft(""), () => undefined);
  };

  return (
    <Panel className="flex flex-col overflow-hidden">
      <PanelHeader title={title} />
      <div ref={list} role="log" aria-label="Messages" className="h-80 space-y-3 overflow-y-auto p-4">
        {chat.error && <ErrorState error={chat.error} onRetry={() => void chat.refetch()} />}
        {chat.isSuccess && messages.length === 0 && (
          <p className="text-sm text-ash">
            No messages yet. Write below and our team will answer here.
          </p>
        )}
        {messages.map((m) => {
          const mine = m.from_staff === Boolean(user);
          return (
            <div key={m.id} className={cx("flex", mine && "justify-end")}>
              <div
                className={cx(
                  "max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm",
                  mine ? "btn-solid" : "bg-raised text-chalk",
                )}
              >
                <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{m.body}</p>
                <p className="mt-1 text-xs opacity-75">
                  {mine ? "You" : m.from_staff ? "Support" : "Customer"} ·{" "}
                  {formatDateTime(m.created_at)}
                </p>
              </div>
            </div>
          );
        })}
      </div>
      <form
        className="space-y-2 border-t border-edge p-4"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {send.error && <p role="alert" className="text-sm text-rust">{send.error.message}</p>}
        <div className="flex items-end gap-2">
          <Textarea
            aria-label="Your message"
            placeholder="Write a message"
            rows={2}
            maxLength={4000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void submit();
              }
            }}
          />
          <Button type="submit" variant="primary" loading={send.isPending} disabled={!draft.trim()}>
            Send
          </Button>
        </div>
      </form>
    </Panel>
  );
}
