"use server";

/** WhatsApp inbox (0061): transport shims over `/api/inbox/…`. The API decides access. */

import { apiCall } from "@/lib/apiFetch";

// Ids go into the API path; anything but a UUID is refused first.
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface ReplyNotification {
  id: string;
  customer_id: string | null;
  lead_id: string | null;
  name: string | null;
  phone: string | null;
  preview: string;
  last_at: string;
}

export interface LeadMessage {
  id: string;
  direction: "inbound" | "outbound";
  content: string;
  status: string;
  error_code: number | null;
  error_detail: string | null;
  created_at: string;
  sender_name: string | null;
}

export async function listReplies(): Promise<{
  error: string | null;
  notifications: ReplyNotification[];
  unreadCount: number;
}> {
  const { data, error } = await apiCall<{ notifications: ReplyNotification[]; unread_count: number }>(
    "/api/inbox/notifications",
  );
  return { error, notifications: data?.notifications ?? [], unreadCount: data?.unread_count ?? 0 };
}

export async function clearReply(id: string): Promise<{ error: string | null }> {
  if (!UUID_RE.test(id)) return { error: "Invalid request" };
  const { error } = await apiCall(`/api/inbox/notifications/${id}/clear`, { method: "POST" });
  return { error };
}

export async function clearAllReplies(): Promise<{ error: string | null }> {
  const { error } = await apiCall("/api/inbox/notifications/clear-all", { method: "POST" });
  return { error };
}

export async function listLeadMessages(leadId: string): Promise<{
  error: string | null;
  messages: LeadMessage[];
  canReply: boolean;
}> {
  if (!UUID_RE.test(leadId)) return { error: "Invalid request", messages: [], canReply: false };
  const { data, error } = await apiCall<{ messages: LeadMessage[]; can_reply: boolean }>(
    `/api/inbox/leads/${leadId}/messages`,
  );
  return { error, messages: data?.messages ?? [], canReply: data?.can_reply ?? false };
}

export async function replyToLead(leadId: string, content: string): Promise<{ error: string | null }> {
  if (!UUID_RE.test(leadId)) return { error: "Invalid request" };
  if (!content.trim()) return { error: "Type a message first" };
  const { error } = await apiCall(`/api/inbox/leads/${leadId}/messages`, {
    method: "POST",
    body: { content },
  });
  return { error };
}
