/**
 * Shown the instant this screen is opened. The page below waits on the API before it can
 * render — on a phone that is long enough to look frozen without it. Dark blocks to match
 * this route's slate layout (which already supplies the padded container).
 */
export default function Loading() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading">
      <div className="h-20 animate-pulse rounded-xl border border-slate-800 bg-slate-900" />
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="h-28 animate-pulse rounded-xl border border-slate-800 bg-slate-900" />
      ))}
    </div>
  );
}
