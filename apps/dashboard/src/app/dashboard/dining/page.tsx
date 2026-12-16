import Link from "next/link";
import { redirect } from "next/navigation";
import { Plus } from "lucide-react";
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { getCurrentSalesperson } from "@/lib/auth";
import { canCreateQuote, canManageProducts, canViewPrices, canViewStock } from "@/lib/roles";
import { listDiningParts, listDiningSets } from "@/lib/products/dining";
import PageHeader from "@/components/ui/PageHeader";
import { buttonVariants } from "@/components/ui/Button";
import DiningSets from "./DiningSets";
import DiningWorkspace from "./DiningWorkspace";

const ADD_BASE = "/dashboard/products/new?kind=dining_base";
const ADD_TOP = "/dashboard/products/new?kind=dining_top";

export default async function DiningPage() {
  const sp = await getCurrentSalesperson();
  if (!sp) redirect("/login");
  if (!canViewStock(sp.role)) redirect("/dashboard");

  const supabase = await createServerSupabaseClient();
  const [{ bases, tops, capped, error }, savedSets] = await Promise.all([
    listDiningParts(supabase, sp.role),
    listDiningSets(supabase, sp.role),
  ]);
  const manage = canManageProducts(sp.role);

  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageHeader
          title="Dining Tables"
          subtitle="Bases and tops are stocked and priced separately. Pick any pair to see the combined price and how many tables you can make."
        />
        {manage && (
          <div className="flex items-center gap-2">
            <Link href={ADD_BASE} className={buttonVariants({ variant: "secondary" })}>
              <Plus className="h-3.5 w-3.5" strokeWidth={2} /> Add base
            </Link>
            <Link href={ADD_TOP} className={buttonVariants({ variant: "secondary" })}>
              <Plus className="h-3.5 w-3.5" strokeWidth={2} /> Add top
            </Link>
          </div>
        )}
      </div>

      {(error || savedSets.error) && (
        <div className="rounded-md border border-warn/20 bg-warnS px-4 py-3 text-caption font-semibold text-warn">
          Some dining data did not load — stock or prices may be incomplete. Refresh to retry.
        </div>
      )}
      {capped && (
        <div className="rounded-md border border-ln bg-sf2 px-4 py-3 text-caption text-t2">
          Showing the first part of a very long catalog — use the search boxes to find a specific part.
        </div>
      )}

      <DiningWorkspace
        bases={bases}
        tops={tops}
        showPrices={canViewPrices(sp.role)}
        canQuote={canCreateQuote(sp.role)}
        addBaseHref={manage ? ADD_BASE : null}
        addTopHref={manage ? ADD_TOP : null}
      />

      <DiningSets sets={savedSets.sets} />
    </div>
  );
}
