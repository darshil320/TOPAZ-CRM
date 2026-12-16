import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { createServerSupabaseClient } from "@/lib/supabase/server";
import { getCurrentSalesperson } from "@/lib/auth";
import { canManageProducts, canViewPrices } from "@/lib/roles";
import { isUuid } from "@/lib/search";
import { getStaffProduct, listCategories, listLocations } from "@/lib/products/reads";
import { productInputFrom } from "@/lib/products/formInput";
import { candidateFromPart, getSetParts, listAllPartCandidates } from "@/lib/products/setReads";
import { isSet } from "@/lib/products/sets";
import PageHeader from "@/components/ui/PageHeader";
import ProductForm from "../../ProductForm";

type Props = { params: Promise<{ id: string }> };

export default async function EditProductPage({ params }: Props) {
  const { id } = await params;
  const sp = await getCurrentSalesperson();
  if (!sp) redirect("/login");
  if (!canManageProducts(sp.role)) redirect(`/dashboard/products/${id}`);
  if (!isUuid(id)) notFound();

  const supabase = await createServerSupabaseClient();
  const [product, locations, categories, parts] = await Promise.all([
    getStaffProduct(supabase, sp.role, { id }),
    listLocations(supabase),
    listCategories(supabase),
    listAllPartCandidates(supabase, sp.role),
  ]);
  if (!product) notFound();

  // A set opens with its saved parts. One that is no longer pickable (inactive) is added
  // back to the candidates so the form shows it instead of an empty slot.
  const saved = isSet(product.kind) ? ((await getSetParts(supabase, sp.role, [product.id])).bySet.get(product.id) ?? []) : [];
  const known = new Set(parts.candidates.map((c) => c.id));
  const candidates = [...parts.candidates, ...saved.filter((p) => !known.has(p.childId)).map(candidateFromPart)];

  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-8">
      <Link href={`/dashboard/products/${id}`} className="inline-flex items-center gap-1 text-caption text-t2 hover:text-t1">
        <ChevronLeft className="h-3.5 w-3.5" /> {product.name}
      </Link>
      <PageHeader title="Edit product" subtitle={`Sticker code ${product.code} stays the same — printed QR stickers keep working.`} />
      <ProductForm
        productId={product.id}
        initial={productInputFrom(product, locations, saved)}
        locations={locations}
        categories={categories}
        partCandidates={candidates}
        candidatesCapped={parts.capped}
        showPrices={canViewPrices(sp.role)}
        qrCode={product.code}
      />
    </div>
  );
}
