import { CheckCircle2, Loader2 } from "lucide-react";
import { Skeleton } from "@/components/Skeleton";

/**
 * Streamed the instant a scan opens /p/<code> — before the product is read — so the phone
 * shows "Scanned" feedback and the page's shape within a few hundred ms instead of a blank
 * screen. Same layout as the customer view, so nothing jumps when it arrives.
 */
export default function Loading() {
  return (
    <div className="min-h-screen bg-bg px-4 py-6">
      <div className="mx-auto max-w-lg space-y-4">
        <header className="text-center">
          <p className="text-section font-semibold tracking-wide text-t1">TOPAZ FURNITURE</p>
          <p className="text-meta text-t3">Fine furniture &amp; interiors</p>
        </header>

        <p
          role="status"
          aria-live="polite"
          className="mx-auto flex w-fit items-center gap-2 rounded-pill bg-posS px-3 py-1.5 text-caption font-semibold text-pos motion-safe:animate-popIn"
        >
          <CheckCircle2 className="h-4 w-4" aria-hidden />
          Scanned — loading product
          <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" aria-hidden />
        </p>

        <div className="space-y-4 rounded-card border border-ln bg-sf p-4 shadow-sh" aria-hidden>
          <div className="space-y-2">
            <Skeleton className="h-2.5 w-16" />
            <Skeleton className="h-6 w-3/4" />
          </div>
          <div className="space-y-2 rounded-card bg-sf2 px-3 py-3">
            <Skeleton className="h-2.5 w-10" />
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-2.5 w-1/3" />
          </div>
          <Skeleton className="h-11 w-full rounded-md" />
        </div>

        <div className="space-y-2" aria-hidden>
          <Skeleton className="h-2.5 w-14" />
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-28 w-full rounded-card" />
        </div>
      </div>
    </div>
  );
}
