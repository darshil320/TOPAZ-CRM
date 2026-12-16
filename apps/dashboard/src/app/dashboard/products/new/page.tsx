import Link from "next/link";
import { redirect } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { getCurrentSalesperson } from "@/lib/auth";
import { canManageProducts, canViewPrices } from "@/lib/roles";
import { listCategories, listLocations } from "@/lib/products/reads";
import { listAllPartCandidates } from "@/lib/products/setReads";
import { blankProductInput, typeFromParams } from "@/lib/products/formInput";
import { prefillDiningComponents, typeById } from "@/lib/products/sets";
import PageHeader from "@/components/ui/PageHeader";
import ProductForm from "../ProductForm";

type Props = { searchParams: Promise<{ kind?: string; template?: string; top?: string; base?: string }> };

export default async function NewProductPage({ searchParams }: Props) {
  const sp = await getCurrentSalesperson();
  if (!sp) redirect("/login");
  if (!canManageProducts(sp.role)) redirect("/dashboard/products");

  // `?kind=dining_base|dining_top` / `?kind=set&template=dining&top=&base=` come from the
  // dining workspace; anything unknown opens a blank standard product.
  const params = await searchParams;
  const typeId = typeFromParams(params.kind, params.template);
  const type = typeById(typeId);
  const fromDining = typeId !== "standard" && typeId !== "custom_set";
  const backHref = fromDining ? "/dashboard/dining" : "/dashboard/products";

  const supabase = await createServerSupabaseClient();
  const [locations, categories, parts] = await Promise.all([
    listLocations(supabase),
    listCategories(supabase),
    listAllPartCandidates(supabase, sp.role),
  ]);
  // Picks from the dining workspace survive only if they are still real catalog products.
  const components = typeId === "dining_set" ? prefillDiningComponents(parts.candidates, params.top, params.base) : undefined;

  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-8">
      <Link href={backHref} className="inline-flex items-center gap-1 text-caption text-t2 hover:text-t1">
        <ChevronLeft className="h-3.5 w-3.5" /> {fromDining ? "Dining tables" : "Products"}
      </Link>
      <PageHeader
        title={typeId === "standard" ? "New product" : `New ${type.label.toLowerCase()}`}
        subtitle="A QR code is generated the moment you save."
      />
      <ProductForm
        productId={null}
        initial={blankProductInput(locations, typeId, components)}
        locations={locations}
        categories={categories}
        partCandidates={parts.candidates}
        candidatesCapped={parts.capped}
        showPrices={canViewPrices(sp.role)}
      />
    </div>
  );
}
