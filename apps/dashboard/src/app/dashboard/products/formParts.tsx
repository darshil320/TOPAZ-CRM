/** Small layout pieces shared by the product form and its sections. */
import type { ReactNode } from "react";

export const INPUT =
  "w-full rounded-md border border-ln bg-sf2 px-3 py-2 text-ui text-t1 placeholder-t3 focus:border-acc focus:bg-sf focus:outline-none";

export function Section({ title, note, children }: { title?: string; note?: string; children: ReactNode }) {
  return (
    <section className="space-y-3 rounded-card border border-ln bg-sf p-4 shadow-sh">
      {title && (
        <div>
          <h2 className="text-section text-t1">{title}</h2>
          {note && <p className="text-meta text-t3">{note}</p>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-caption font-semibold text-t2">{label}</span>
      {children}
    </label>
  );
}
