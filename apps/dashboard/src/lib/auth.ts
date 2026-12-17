/**
 * Per-request cached session helpers.
 *
 * Both the layout AND the page beneath it need the current user and their
 * salesperson record. Without deduplication each call hits Supabase over the
 * network (the salesperson lookup is a DB round-trip), so a single navigation
 * fired several serial round-trips before anything rendered — the dashboard's
 * main source of lag.
 *
 * React `cache()` memoises the result for the lifetime of one server render
 * pass, so layout + page share a single identity read and a single salesperson
 * query. The identity itself is read with `getClaims()` — a LOCAL signature check
 * against the project's cached signing keys, not an `auth.getUser()` network call to
 * Supabase Auth. Security is unchanged: the signature and expiry are still verified,
 * middleware still refreshes the session on every request, the salesperson lookup
 * below still requires an active, linked row, and RLS still guards every row.
 *
 * Server-only by construction: the underlying client reads `next/headers`
 * cookies, which throws if imported into a client component.
 */
import { cache } from "react";
import { createServerSupabaseClient } from "./supabase/server";
import { isOwnerLevel } from "./roles";

export type CurrentSalesperson = {
  id: string;
  name: string | null;
  role: string | null;
  available: boolean | null;
};

/** The identity fields pages actually read — taken from the verified token's claims. */
export type SessionUser = {
  id: string;
  email: string | null;
  phone: string | null;
};

function claimString(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

/** Authenticated user for this request, or null. Deduped per render. */
export const getSessionUser = cache(async (): Promise<SessionUser | null> => {
  const supabase = await createServerSupabaseClient();
  const { data, error } = await supabase.auth.getClaims();
  const claims = data?.claims;
  if (error || !claims?.sub) return null;
  return {
    id: claims.sub,
    email: claimString(claims.email),
    phone: claimString(claims.phone),
  };
});

/**
 * Active salesperson record linked to the current user, or null.
 * Selects a superset of every caller's needs so one query serves layout + page.
 */
export const getCurrentSalesperson = cache(
  async (): Promise<CurrentSalesperson | null> => {
    const user = await getSessionUser();
    if (!user) return null;

    const supabase = await createServerSupabaseClient();
    const { data } = await supabase
      .from("salespersons")
      .select("id, name, role, available")
      .eq("auth_uid", user.id)
      .eq("active", true)
      .single();

    return data;
  },
);

/** True when the current salesperson is owner-LEVEL (owner or super_admin, 0052). */
export function isOwnerRole(sp: CurrentSalesperson | null): boolean {
  return isOwnerLevel(sp?.role);
}
