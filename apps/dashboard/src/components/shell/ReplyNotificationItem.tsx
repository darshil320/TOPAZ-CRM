"use client";

import Link from "next/link";
import { MessageCircle, X } from "lucide-react";
import type { ReplyNotification } from "@/lib/inbox/actions";

type Props = {
  reply: ReplyNotification;
  /** The front desk assigns customers but cannot open their chats. */
  chatAccess: boolean;
  onClear: () => void;
  onOpen: () => void;
};

function hrefFor(reply: ReplyNotification, chatAccess: boolean): string {
  if (reply.lead_id) return `/dashboard/leads/${reply.lead_id}`;
  return chatAccess ? `/dashboard/customers/${reply.customer_id}/whatsapp` : "/frontdesk";
}

/** One WhatsApp conversation with an unread reply. Opening it clears it. */
export default function ReplyNotificationItem({ reply, chatAccess, onClear, onOpen }: Props) {
  return (
    <li className="flex items-start gap-2 px-2 py-2 rounded-sm hover:bg-sf2">
      <MessageCircle className="w-4 h-4 mt-0.5 shrink-0 text-pos" strokeWidth={1.7} />
      <Link href={hrefFor(reply, chatAccess)} onClick={onOpen} className="flex-1 min-w-0">
        <p className="text-ui font-560 text-t1 truncate">
          {reply.name || reply.phone || "Unknown"}
          {reply.lead_id && <span className="text-caption font-medium text-t3"> · new enquiry</span>}
        </p>
        <p className="text-caption text-t3 truncate">{reply.preview}</p>
      </Link>
      <button
        type="button"
        onClick={onClear}
        aria-label="Clear notification"
        className="shrink-0 w-6 h-6 flex items-center justify-center rounded-sm text-t3 hover:bg-sf3 hover:text-t1"
      >
        <X className="w-3.5 h-3.5" strokeWidth={2} />
      </button>
    </li>
  );
}
