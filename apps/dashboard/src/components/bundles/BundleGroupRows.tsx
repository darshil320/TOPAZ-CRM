/**
 * A dining table inside a line-item table: a "Dining Table" heading row, the base and
 * top rows (each rendered by the page exactly like any other line — its own price, tax,
 * photo, production state), and a closing "Combined total" row.
 *
 * Presentation only. The two lines stay separate lines everywhere that matters; this
 * is how a quotation or order reads them back as one table (lib/bundles.ts groupLines).
 * Server-safe: no hooks, so a server page can pass its own row renderer in.
 */
import type { ReactNode } from "react";
import { formatINR } from "@/lib/format";
import { BUNDLE_TITLE, sumMoney } from "@/lib/bundles";

interface PartLike {
  id: string;
  line_total: number | string;
}

export default function BundleGroupRows<T extends PartLike>({
  colSpan,
  base,
  top,
  renderRow,
}: {
  /** Columns in the host table; the combined amount sits in the last one. */
  colSpan: number;
  base: T;
  top: T;
  renderRow: (line: T) => ReactNode;
}) {
  const combined = sumMoney(base.line_total, top.line_total);
  return (
    <>
      <tr className="bg-sf2/70">
        <td colSpan={colSpan} className="px-4 pb-1 pt-2.5 text-label-sm uppercase text-t3">
          {BUNDLE_TITLE} · base + top, priced individually
        </td>
      </tr>
      {renderRow(base)}
      {renderRow(top)}
      <tr className="bg-sf2/70">
        <td colSpan={colSpan - 1} className="px-4 py-2 text-right text-ui font-semibold text-t1">
          Combined total — final price <span className="font-normal text-t3">(before GST)</span>
        </td>
        <td className="px-4 py-2 text-right font-mono text-body font-bold tabular-nums text-t1">
          {formatINR(combined)}
        </td>
      </tr>
    </>
  );
}
