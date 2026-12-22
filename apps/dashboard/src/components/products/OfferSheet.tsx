"use client";

/**
 * "View offer" on the customer QR page: a button and a bottom sheet (a centred card on
 * wider screens). Built on the native <dialog> — showModal() gives the focus trap, Esc,
 * Android back and an inert page behind it for free, so this ships almost no JavaScript.
 *
 * Takes only the numbers it shows (computed server-side by lib/products/customerPrice).
 */
import { useRef } from "react";
import { BadgePercent, UserRound, X } from "lucide-react";
import { formatRupees } from "@/lib/format";

export interface OfferSheetProps {
  productName: string;
  /** GST-inclusive; null = no offer set — the sheet asks the customer to see a salesperson. */
  offer: number | null;
  /** Regular price incl. GST, for the struck-through comparison. */
  regular: number | null;
  saving: { amount: number; percent: number } | null;
}

export default function OfferSheet({ productName, offer, regular, saving }: OfferSheetProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const close = () => ref.current?.close();

  return (
    <>
      <button
        type="button"
        onClick={() => ref.current?.showModal()}
        className="flex h-11 w-full items-center justify-center gap-2 rounded-md bg-acc text-section text-white transition-[filter,transform] hover:brightness-[1.08] active:scale-[.98]"
      >
        <BadgePercent className="h-4 w-4" strokeWidth={2.2} aria-hidden />
        View offer
      </button>

      <dialog
        ref={ref}
        aria-labelledby="offer-title"
        // A tap on the dimmed backdrop lands on the <dialog> itself — close on that.
        onClick={(e) => e.target === e.currentTarget && close()}
        className="bottom-0 top-auto m-0 w-full max-w-none rounded-t-shell bg-sf p-0 text-t1 shadow-shp backdrop:bg-black/50 open:motion-safe:animate-popIn sm:top-0 sm:m-auto sm:max-w-sm sm:rounded-pop"
      >
        <div className="relative space-y-4 px-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] pt-5">
          <div className="mx-auto h-1 w-10 rounded-pill bg-ln sm:hidden" aria-hidden />
          <button
            type="button"
            onClick={close}
            aria-label="Close"
            className="absolute right-3 top-3 flex h-9 w-9 items-center justify-center rounded-pill text-t3 hover:bg-sf2"
          >
            <X className="h-4 w-4" />
          </button>

          {offer != null ? (
            <OfferBody productName={productName} offer={offer} regular={regular} saving={saving} />
          ) : (
            <AskBody productName={productName} />
          )}

          <p className="flex items-start gap-2.5 rounded-card bg-sf2 px-3 py-2.5 text-caption text-t2">
            <UserRound className="mt-px h-4 w-4 shrink-0 text-acc" aria-hidden />
            For more details, contact the nearest salesperson for the offer price.
          </p>
          <button
            type="button"
            onClick={close}
            className="flex h-11 w-full items-center justify-center rounded-md border border-ln bg-sf text-section text-t1 hover:bg-sf2"
          >
            Got it
          </button>
        </div>
      </dialog>
    </>
  );
}

function OfferBody({ productName, offer, regular, saving }: Required<OfferSheetProps> & { offer: number }) {
  return (
    <div className="space-y-1 pr-8">
      <p className="text-label uppercase text-pos">Special offer</p>
      <h2 id="offer-title" className="text-section text-t2">{productName}</h2>
      <p className="pt-1">
        <span className="font-mono text-title tabular-nums text-t1">{formatRupees(offer)}</span>
        <span className="ml-1.5 text-meta text-t3">incl. GST</span>
      </p>
      {saving && regular != null && (
        <p className="flex flex-wrap items-center gap-2 text-caption">
          <span className="font-mono tabular-nums text-t3 line-through">{formatRupees(regular)}</span>
          <span className="rounded-pill bg-posS px-2 py-0.5 font-semibold text-pos">
            You save <span className="font-mono tabular-nums">{formatRupees(saving.amount)}</span>
            {" · "}
            <span className="font-mono tabular-nums">{saving.percent}%</span>
          </span>
        </p>
      )}
    </div>
  );
}

function AskBody({ productName }: { productName: string }) {
  return (
    <div className="space-y-1 pr-8">
      <p className="text-label uppercase text-pos">Offer price</p>
      <h2 id="offer-title" className="text-section text-t1">Ask for today’s offer</h2>
      <p className="text-caption text-t2">
        A special showroom price is available on {productName}.
      </p>
    </div>
  );
}
