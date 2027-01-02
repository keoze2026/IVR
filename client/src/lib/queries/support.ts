/** The support chat and the company's contact details. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { request } from "../api";
import type { ApiError } from "../errors";
import { LIVE_REFRESH_MS } from "../live";

export interface ContactDetails {
  email: string;
  phone: string;
  hours: string;
}

export interface ChatMessage {
  id: string;
  from_staff: boolean;
  body: string;
  created_at: string;
}

export interface Conversation {
  user: string;
  username: string;
  organization: string | null;
  latest: string;
  unread: number;
}

/** Readable without signing in, so it has its own route on the portal server. */
export function useContactDetails() {
  return useQuery<ContactDetails>({
    queryKey: ["support", "contact"],
    staleTime: 5 * 60_000,
    queryFn: async () => {
      const response = await fetch("/bff/contact");
      if (!response.ok) throw new Error("Could not load the contact details.");
      return (await response.json()) as ContactDetails;
    },
  });
}

/** One conversation: your own, or `user`'s for an administrator. */
export function useChat(user?: string) {
  const qc = useQueryClient();
  const path = user ? `platform/support/${user}/` : "support/messages/";
  const queryKey = ["support", "chat", user ?? "mine"];

  const chat = useQuery<{ username?: string; messages: ChatMessage[] }, ApiError>({
    queryKey,
    queryFn: () => request(path),
    refetchInterval: LIVE_REFRESH_MS,
  });
  const send = useMutation<ChatMessage, ApiError, string>({
    mutationFn: (body) => request(path, { method: "POST", body: { body } }),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  });
  return { chat, send };
}

export function useSupportInbox() {
  return useQuery<{ conversations: Conversation[] }, ApiError>({
    queryKey: ["support", "inbox"],
    queryFn: () => request("platform/support/"),
    refetchInterval: LIVE_REFRESH_MS,
  });
}
