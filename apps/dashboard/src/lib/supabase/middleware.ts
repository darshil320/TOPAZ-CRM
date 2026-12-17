/**
 * Supabase session refresh middleware helper.
 * Called from src/middleware.ts on every request to keep the auth session alive.
 */
import { createServerClient, type CookieOptions } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

export async function updateSession(request: NextRequest) {
  let supabaseResponse = NextResponse.next({ request });

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    {
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet: { name: string; value: string; options: CookieOptions }[]) {
          cookiesToSet.forEach(({ name, value }) =>
            request.cookies.set(name, value)
          );
          supabaseResponse = NextResponse.next({ request });
          cookiesToSet.forEach(({ name, value, options }) =>
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            supabaseResponse.cookies.set(name, value, options as any)
          );
        },
      },
    }
  );

  // Refresh the session cookie — must run on every request.
  //
  // `getClaims()`, not `getUser()`: this project signs access tokens with an asymmetric
  // key (ES256), so the token is verified locally against the cached JWKS — no network
  // call. `getUser()` made a round trip to Supabase Auth on EVERY request, and Next
  // prefetches every visible link through this middleware, so one screen of a list was
  // dozens of auth round trips. `getClaims()` still reads the session first, so an
  // expired access token is refreshed and the new cookies are set exactly as before.
  // (With a legacy HS256 key it falls back to `getUser()` itself — never less safe.)
  await supabase.auth.getClaims();

  return supabaseResponse;
}
