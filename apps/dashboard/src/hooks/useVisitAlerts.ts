"use client";

import { useEffect, useRef, useState } from "react";
import { createClient } from "@/lib/supabase/client";

export type VisitAlert = {
  id: string;
  customer_id: string | null;
  match_band: string;
  occurred_at: string;
};

/** Longest the alert channel waits for an idle moment before opening anyway. */
const SUBSCRIBE_DEFER_MS = 2_000;

export function useVisitAlerts(salespersonId: string) {
  const [alerts, setAlerts] = useState<VisitAlert[]>([]);
  // Stable client — must not re-create on every render
  const supabaseRef = useRef(createClient());

  useEffect(() => {
    if (!salespersonId) return;
    const supabase = supabaseRef.current;
    let channel: ReturnType<typeof supabase.channel> | null = null;

    const subscribe = () => {
      channel = supabase
        .channel(`visits-alerts-${salespersonId}`)
        .on(
          "postgres_changes",
          {
            event: "INSERT",
            schema: "public",
            table: "visits",
            filter: `salesperson_id=eq.${salespersonId}`,
          },
          (payload) => {
            const alert = payload.new as VisitAlert;
            setAlerts((prev) => [alert, ...prev].slice(0, 5));
          },
        )
        .subscribe();
    };

    // This banner is mounted by the shell on EVERY screen. Opening its websocket (TLS +
    // handshake + subscribe) during first paint competes with the page's own render on a
    // phone's single, slow connection. Nothing here is needed to render, so wait for the
    // browser to be idle — with a timeout so the alert channel is still up within seconds.
    // Safari has no requestIdleCallback, hence the optional shape (cast: lib.dom types it
    // as always present, which would make the fallback branch look unreachable).
    const idle = window as unknown as {
      requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
      cancelIdleCallback?: (handle: number) => void;
    };
    const handle = idle.requestIdleCallback
      ? idle.requestIdleCallback(subscribe, { timeout: SUBSCRIBE_DEFER_MS })
      : window.setTimeout(subscribe, SUBSCRIBE_DEFER_MS);

    return () => {
      if (idle.requestIdleCallback) idle.cancelIdleCallback?.(handle);
      else window.clearTimeout(handle);
      if (channel) supabase.removeChannel(channel);
    };
  }, [salespersonId]);

  function dismissAlert(id: string) {
    setAlerts((prev) => prev.filter((a) => a.id !== id));
  }

  return { alerts, dismissAlert };
}
