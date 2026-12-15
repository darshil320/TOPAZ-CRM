import Link from "next/link";
import { redirect } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { getCurrentSalesperson } from "@/lib/auth";
import { canManageProducts } from "@/lib/roles";
import { listCategories, listLocations } from "@/lib/products/reads";
import { blankProductInput, kindFromParam } from "@/lib/products/formInput";
import { PRODUCT_KIND_LABEL, isDiningComponent } from "@/lib/products/types";
import PageHeader from "@/components/ui/PageHeader";
import ProductForm from "../ProductForm";

type Props = { searchParams: Promise<{ kind?: string }> };

export default async function NewProductPage({ searchParams }: Props) {
  const sp = await getCurrentSalesperson();
  if (!sp) redirect("/login");
  if (!canManageProducts(sp.role)) redirect("/dashboard/products");

  // `?kind=dining_base|dining_top` comes from the dining workspace's Add buttons.
  const kind = kindFromParam((await searchParams).kind);
  const backHref = isDiningComponent(kind) ? "/dashboard/dining" : "/dashboard/products";

  const supabase = await createServerSupabaseClient();
  const [locations, categories] = await Promise.all([listLocations(supabase), listCategories(supabase)]);

  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-8">
      <Link href={backHref} className="inline-flex items-center gap-1 text-caption text-t2 hover:text-t1">
        <ChevronLeft className="h-3.5 w-3.5" /> {isDiningComponent(kind) ? "Dining tables" : "Products"}
      </Link>
      <PageHeader title={kind === "standard" ? "New product" : `New ${PRODUCT_KIND_LABEL[kind].toLowerCase()}`} subtitle="A QR code is generated the moment you save." />
      <ProductForm productId={null} initial={blankProductInput(locations, kind)} locations={locations} categories={categories} />
    </div>
  );
}
