"use client";

import { useCallback, useEffect, useState } from "react";
import { Bell } from "lucide-react";
import { IconButton } from "@/components/ui/Button";
import CountBadge from "@/components/ui/CountBadge";
import { Popover, PopoverPanel } from "@/components/ui/Popover";
import {
  clearAllNotifications,
  listNotifications,
  type LeadFollowUpNotification,
} from "@/app/dashboard/leads/notifications";
import NotificationListItem from "@/app/dashboard/leads/NotificationListItem";
import { clearAllReplies, clearReply, listReplies, type ReplyNotification } from "@/lib/inbox/actions";
import ReplyNotificationItem from "./ReplyNotificationItem";

// WhatsApp replies are checked this often while the tab is visible.
const REPLY_POLL_MS = 60_000;

type Props = {
  initialUnreadCount: number;
  chatAccess: boolean;
};

/**
 * WhatsApp replies (0061) and lead follow-up notifications: bell trigger + slide-out panel. Same
 * useState(false) + Popover/PopoverPanel pattern AccountMenu.tsx already uses
 * for this exact kind of trigger+panel in this file's sibling component —
 * owns its own trigger button rather than TopBar owning it externally, same
 * ownership shape AccountMenu already has.
 *
 * Replaces TopBar's previous inert bell (a plain dot indicator with no click
 * handler, sourced from the `alerts` table's unread count — see AppShell.tsx).
 */
export default function NotificationBell({ initialUnreadCount, chatAccess }: Props) {
  const [open, setOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(initialUnreadCount);
  const [notifications, setNotifications] = useState<LeadFollowUpNotification[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [clearingAll, setClearingAll] = useState(false);
  const [replies, setReplies] = useState<ReplyNotification[]>([]);
  const [replyCount, setReplyCount] = useState(0);
  const [replyError, setReplyError] = useState<string | null>(null);
  const total = unreadCount + replyCount;

  const refreshReplies = useCallback(async () => {
    const res = await listReplies();
    setReplyError(res.error);
    if (res.error) return; // keep what is on screen; the next check may succeed
    setReplies(res.notifications);
    setReplyCount(res.unreadCount);
  }, []);

  useEffect(() => {
    const check = () => {
      if (document.visibilityState === "visible") void refreshReplies();
    };
    check();
    const timer = setInterval(check, REPLY_POLL_MS);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [refreshReplies]);

  async function handleReplyCleared(id: string) {
    setReplies((prev) => prev.filter((r) => r.id !== id));
    setReplyCount((prev) => Math.max(0, prev - 1));
    const res = await clearReply(id);
    if (res.error) await refreshReplies();
  }

  async function refresh() {
    const res = await listNotifications();
    if (res.error) {
      setError(res.error);
      return;
    }
    setError(null);
    setNotifications(res.notifications ?? []);
    setUnreadCount(res.unreadCount ?? 0);
  }

  function toggle() {
    const next = !open;
    setOpen(next);
    // Always refetch on open — cheap indexed query, avoids any staleness
    // between this dashboard tab and a clear made elsewhere.
    if (next) {
      refresh();
      refreshReplies();
    }
  }

  function handleItemCleared(id: string) {
    // Optimistic local-state removal: this component already holds the list
    // in memory, so a single-row clear doesn't need a round-trip refetch —
    // Clear All (below) is the one action that refetches wholesale.
    setNotifications((prev) => (prev ? prev.filter((n) => n.id !== id) : prev));
    setUnreadCount((prev) => Math.max(0, prev - 1));
  }

  async function handleClearAll() {
    setClearingAll(true);
    setError(null);
    const [followUps, wa] = await Promise.all([clearAllNotifications(), clearAllReplies()]);
    setClearingAll(false);
    await Promise.all([refresh(), refreshReplies()]);
    const failed = followUps.error ?? wa.error;
    if (failed) setError(failed);
  }

  return (
    <Popover open={open} onClose={() => setOpen(false)} className="relative">
      <IconButton title="Notifications" className="relative" onClick={toggle}>
        <Bell className="w-4 h-4" strokeWidth={1.7} />
        {total > 0 && (
          <span className="absolute -top-1 -right-1">
            <CountBadge count={total} tone="warn" />
          </span>
        )}
      </IconButton>

      {open && (
        // right-0 with a fixed 340px width overflowed off the LEFT edge on
        // narrow screens — TopBar's header sits right up against the bell, so
        // there's no room to its left for a fixed width. Stays `absolute`
        // (not `fixed`: the header has backdrop-blur, which creates a new
        // containing block for fixed descendants in every major browser, so a
        // viewport-anchored fixed panel would actually still be positioned
        // relative to the header, not the screen). Instead the width itself
        // is clamped to the viewport via calc(100vw - ...): right-0 keeps the
        // panel's right edge at the bell regardless of screen size, and the
        // clamped width stops the left edge running off-screen.
        <PopoverPanel
          className="absolute right-0 top-9 w-[min(340px,calc(100vw-2rem))] max-h-[420px] flex flex-col"
        >
          <div className="flex items-center justify-between px-2.5 pt-1.5 pb-2.5 border-b border-ln2 mb-1">
            <span className="text-ui font-semibold text-t1">
              Notifications{total > 0 ? ` (${total})` : ""}
            </span>
            <button
              type="button"
              onClick={handleClearAll}
              disabled={total === 0 || clearingAll}
              className="text-caption font-medium text-t3 hover:text-t1 disabled:opacity-50 disabled:pointer-events-none"
            >
              {clearingAll ? "Clearing…" : "Clear All"}
            </button>
          </div>

          <div className="overflow-y-auto flex-1">
            {replyError && (
              <p className="px-2.5 py-2 text-caption text-neg">WhatsApp replies did not load: {replyError}</p>
            )}
            {replies.length > 0 && (
              <ul className="space-y-0.5">
                {replies.map((r) => (
                  <ReplyNotificationItem
                    key={r.id}
                    reply={r}
                    chatAccess={chatAccess}
                    onClear={() => handleReplyCleared(r.id)}
                    onOpen={() => {
                      setOpen(false);
                      void handleReplyCleared(r.id);
                    }}
                  />
                ))}
              </ul>
            )}
            {error ? (
              <p className="px-2.5 py-3 text-caption text-neg">{error}</p>
            ) : notifications === null ? (
              <p className="px-2.5 py-3 text-caption text-t3">Loading…</p>
            ) : notifications.length === 0 ? (
              replies.length === 0 && (
                <p className="px-2.5 py-3 text-caption text-t3">No notifications.</p>
              )
            ) : (
              <ul className="space-y-0.5">
                {notifications.map((n) => (
                  <NotificationListItem
                    key={n.id}
                    notification={n}
                    onCleared={() => handleItemCleared(n.id)}
                  />
                ))}
              </ul>
            )}
          </div>
        </PopoverPanel>
      )}
    </Popover>
  );
}
