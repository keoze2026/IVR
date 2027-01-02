/** Customer service: the Help page, and a contact page that needs no sign-in. */

import { Link } from "react-router-dom";

import { PageHeader, Panel, PanelHeader } from "@/components/ui";
import { useContactDetails } from "@/lib/queries/support";

import { ChatPanel } from "./ChatPanel";

const ANSWERS: [string, string][] = [
  [
    "How do I make calls?",
    "Open Jobs and press Create Job. Enter the numbers, choose a sound or type a message, choose the number to call from, then start it.",
  ],
  [
    "Why did my job stop?",
    "The reason is shown under the job's name. The usual ones are an empty wallet, calling hours that have ended, or too many failed calls in a row.",
  ],
  [
    "Why was a number not called?",
    "It may be on the do-not-call list, outside calling hours where that person lives, or not a valid number.",
  ],
  [
    "I lost my access code or my phone.",
    "Ask your administrator. They can issue a new code or reset two-step sign-in.",
  ],
];

function ContactCard() {
  const { data, isLoading, error } = useContactDetails();
  const nothing = data && !data.email && !data.phone;
  return (
    <Panel>
      <PanelHeader title="Contact us" />
      <div className="space-y-3 p-4 text-sm text-ash">
        {isLoading && <p>Loading…</p>}
        {(error || nothing) && (
          <p>Contact details are not available right now. Ask the person who gave you access.</p>
        )}
        {data?.email && (
          <p>
            Email:{" "}
            <a className="font-semibold text-signal underline" href={`mailto:${data.email}`}>
              {data.email}
            </a>
          </p>
        )}
        {data?.phone && (
          <p>
            Phone:{" "}
            <a className="font-semibold text-signal underline" href={`tel:${data.phone.replace(/[^\d+]/g, "")}`}>
              {data.phone}
            </a>
          </p>
        )}
        {data?.hours && <p>Hours: {data.hours}</p>}
      </div>
    </Panel>
  );
}

export function HelpPage() {
  return (
    <div className="space-y-6">
      <PageHeader title="Help" subtitle="Ask us anything. Answers appear here." />
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <ChatPanel title="Chat with support" />
        <ContactCard />
      </div>
      <Panel>
        <PanelHeader title="Common questions" />
        <dl className="divide-y divide-edge">
          {ANSWERS.map(([question, answer]) => (
            <div key={question} className="p-4">
              <dt className="text-sm font-bold text-chalk">{question}</dt>
              <dd className="mt-1 text-sm text-ash">{answer}</dd>
            </div>
          ))}
        </dl>
      </Panel>
    </div>
  );
}

export function ContactPage() {
  return (
    <main className="mx-auto w-full max-w-md space-y-6 p-5 pt-16">
      <PageHeader title="Need help?" />
      <ContactCard />
      <p className="text-sm text-ash">
        Already have an account? <Link to="/login" className="font-semibold text-signal underline">Sign in</Link>{" "}
        to chat with us.
      </p>
    </main>
  );
}
