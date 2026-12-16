"use client";

/**
 * The dining workspace: pick any base, pick any top, see the table they make — combined
 * price, price of each part, and how many complete tables the stock allows — then start
 * a quotation with that exact pair. Selection is local state (nothing to persist: a
 * combination is not a stored product, it only becomes two linked lines on a quotation).
 */
import { useMemo, useState } from "react";
import type { DiningPart } from "@/lib/products/dining";
import DiningPartList from "./DiningPartList";
import DiningSummary from "./DiningSummary";

interface Props {
  bases: DiningPart[];
  tops: DiningPart[];
  showPrices: boolean;
  canQuote: boolean;
  /** Add-part links; null when the role may not manage products. */
  addBaseHref: string | null;
  addTopHref: string | null;
}

export default function DiningWorkspace({ bases, tops, showPrices, canQuote, addBaseHref, addTopHref }: Props) {
  const [baseId, setBaseId] = useState<string | null>(null);
  const [topId, setTopId] = useState<string | null>(null);
  const base = useMemo(() => bases.find((p) => p.id === baseId) ?? null, [bases, baseId]);
  const top = useMemo(() => tops.find((p) => p.id === topId) ?? null, [tops, topId]);

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,20rem)] lg:items-start">
      <DiningPartList
        role="dining_base"
        parts={bases}
        selectedId={baseId}
        onSelect={setBaseId}
        showPrices={showPrices}
        addHref={addBaseHref}
      />
      <DiningPartList
        role="dining_top"
        parts={tops}
        selectedId={topId}
        onSelect={setTopId}
        showPrices={showPrices}
        addHref={addTopHref}
      />
      <DiningSummary
        base={base}
        top={top}
        showPrices={showPrices}
        canQuote={canQuote}
        canSaveSet={addBaseHref !== null}
        onClear={() => {
          setBaseId(null);
          setTopId(null);
        }}
      />
    </div>
  );
}
