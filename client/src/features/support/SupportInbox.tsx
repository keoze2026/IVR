/** Where the company's team answers customers. */

import { useState } from "react";

import { Badge, EmptyState, ErrorState, PageHeader, Panel, PanelHeader, cx } from "@/components/ui";
import { formatDateTime } from "@/lib/format";
import { useSupportInbox } from "@/lib/queries/support";

import { ChatPanel } from "./ChatPanel";

export function SupportInbox() {
  const { data, error, refetch } = useSupportInbox();
  const [chosen, setChosen] = useState<string | null>(null);
  const people = data?.conversations ?? [];
  const open = people.find((p) => p.user === chosen);

  return (
    <div className="space-y-6">
      <PageHeader title="Support chat" subtitle="Messages from customers, newest first." />
      {error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {data && people.length === 0 && (
        <EmptyState title="No messages yet" description="Customers write to you from their Help page." />
      )}
      {people.length > 0 && (
        <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
          <Panel className="overflow-hidden">
            <PanelHeader title="Conversations" />
            <ul className="divide-y divide-edge">
              {people.map((p) => (
                <li key={p.user}>
                  <button
                    type="button"
                    aria-pressed={p.user === chosen}
                    onClick={() => setChosen(p.user)}
                    className={cx(
                      "flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-void",
                      p.user === chosen && "bg-raised",
                    )}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-bold text-chalk">{p.username}</span>
                      <span className="block truncate text-xs text-ash">
                        {p.organization ?? "No organisation"} · {formatDateTime(p.latest)}
                      </span>
                    </span>
                    {p.unread > 0 && <Badge tone="good">{p.unread} new</Badge>}
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
          {open ? (
            <ChatPanel key={open.user} user={open.user} title={open.username} />
          ) : (
            <p className="p-4 text-sm text-ash">Choose a conversation.</p>
          )}
        </div>
      )}
    </div>
  );
}
