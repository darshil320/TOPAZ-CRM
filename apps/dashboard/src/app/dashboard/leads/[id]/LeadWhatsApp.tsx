"use client";

/**
 * The WhatsApp conversation of somebody who is not a customer yet (0061). When the lead is
 * converted the thread moves to the customer's own chat.
 *
 * WhatsApp allows free-form replies only within 24 hours of their last message; the API
 * enforces that and `canReply` mirrors it here.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import Button from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { listLeadMessages, replyToLead, type LeadMessage } from "@/lib/inbox/actions";
import { failureReason } from "@/lib/waFailure";
import { FIELD } from "../LeadForm";

const POLL_MS = 20_000;

const timeOf = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", {
    day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
  });

function Bubble({ message }: { message: LeadMessage }) {
  const out = message.direction === "outbound";
  return (
    <li className={`flex flex-col ${out ? "items-end" : "items-start"}`}>
      <p className={`max-w-[85%] rounded-card px-3 py-2 text-body text-t1 whitespace-pre-wrap break-words ${out ? "bg-posS" : "bg-sf2"}`}>
        {message.content}
      </p>
      <span className="text-caption text-t3 mt-0.5">
        {out && message.sender_name ? `${message.sender_name} · ` : ""}
        <span className="font-mono tabular-nums">{timeOf(message.created_at)}</span>
        {out && message.status !== "failed" ? ` · ${message.status}` : ""}
      </span>
      {message.status === "failed" && (
        <span className="text-caption text-neg">
          Not delivered: {failureReason(message.error_code, message.error_detail)}
        </span>
      )}
    </li>
  );
}

export default function LeadWhatsApp({ leadId }: { leadId: string }) {
  const [messages, setMessages] = useState<LeadMessage[] | null>(null);
  const [canReply, setCanReply] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res = await listLeadMessages(leadId);
    setError(res.error);
    if (res.error) return;
    setMessages(res.messages);
    setCanReply(res.canReply);
  }, [leadId]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [load]);

  const listRef = useRef<HTMLUListElement>(null);
  const count = messages?.length ?? 0;
  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [count]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setSending(true);
    const res = await replyToLead(leadId, draft);
    setSending(false);
    if (res.error) {
      setError(res.error);
      return;
    }
    setDraft("");
    await load();
  }

  return (
    <Card className="space-y-3">
      {messages === null ? (
        !error && <p className="text-caption text-t3">Loading…</p>
      ) : messages.length === 0 ? (
        <p className="text-caption text-t3">They have not messaged on WhatsApp.</p>
      ) : (
        <ul ref={listRef} className="space-y-2.5 max-h-[420px] overflow-y-auto">
          {messages.map((m) => <Bubble key={m.id} message={m} />)}
        </ul>
      )}
      {error && <p className="text-caption text-neg">{error}</p>}
      {canReply ? (
        <form onSubmit={send} className="flex items-end gap-2">
          <textarea
            aria-label="Reply on WhatsApp"
            className={FIELD}
            rows={2}
            maxLength={4096}
            placeholder="Type a reply"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <Button type="submit" disabled={sending || !draft.trim()}>
            {sending ? "Sending…" : "Send"}
          </Button>
        </form>
      ) : (
        messages && messages.length > 0 && (
          <p className="text-caption text-t3">
            It has been over 24 hours since their last message, so WhatsApp won&apos;t allow a
            reply. Call them instead.
          </p>
        )
      )}
    </Card>
  );
}
