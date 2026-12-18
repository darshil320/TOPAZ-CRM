"use client";

import { useCallback, useEffect, useId, useState, useTransition } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Search, SlidersHorizontal, X } from "lucide-react";
import { appliedFilters, visibleFilters } from "@/lib/filterChips";
import CountBadge from "./CountBadge";

/**
 * Search + single-select filter bar for a server-rendered list.
 *
 * State lives in the URL, never in this component: the page is a Server
 * Component that reads `searchParams`, so a committed keystroke re-runs the
 * query server-side. That keeps search consistent with pagination (both are
 * query params), makes a filtered list linkable, and keeps RLS in charge of
 * what a search can reach.
 *
 * Phones: search gets its own full-width row; with two or more dropdowns they fold
 * behind a "Filters" button (the bar used to push the list a full screen down). What
 * is applied stays visible as removable chips beside that button, so collapsing never
 * hides state. From `sm` up nothing folds and the bar lays out as one wrapping row.
 */

const DEBOUNCE_MS = 350;

/** Phones: 16px keeps iOS Safari from zooming the page when a field is focused, and 44px is
 *  the minimum touch target. Both relax at `sm`, where the desktop sizes apply unchanged. */
const CONTROL_CLASS =
  "min-h-11 sm:min-h-0 py-2 sm:py-1.5 text-base sm:text-ui bg-sf2 border border-ln rounded-md text-t1 focus:outline-none focus:border-acc transition-all";
const SELECT_CLASS = `w-full sm:w-auto pl-3 pr-9 sm:pr-8 font-medium ${CONTROL_CLASS}`;

export interface FilterOption {
  id: string;
  label: string;
}

/** A further dropdown, each bound to its own query param (e.g. the product list's
 *  category / location / stock-status filters). */
export interface ExtraFilter {
  param: string;
  allLabel: string;
  options: FilterOption[];
}

interface Props {
  searchPlaceholder: string;
  /** Options for the dropdown. Fewer than two ⇒ the dropdown is hidden. */
  options: FilterOption[];
  /** Label of the "no filter" choice, e.g. "All salespersons". */
  allOptionLabel: string;
  /** Query-param names. Defaults match the list pages. */
  searchParam?: string;
  filterParam?: string;
  /** Additional dropdowns after the first. Each hides itself below two options. */
  extraFilters?: ExtraFilter[];
}

export default function ListFilterBar({
  searchPlaceholder,
  options,
  allOptionLabel,
  searchParam = "q",
  filterParam = "sp",
  extraFilters = [],
}: Props) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [isPending, startTransition] = useTransition();
  const [open, setOpen] = useState(false);
  const panelId = useId();

  const urlQuery = searchParams.get(searchParam) ?? "";

  const [query, setQuery] = useState(urlQuery);

  // Re-sync when the URL moves under us (back/forward, Clear, a link).
  useEffect(() => setQuery(urlQuery), [urlQuery]);

  const commit = useCallback(
    (next: Record<string, string>) => {
      const params = new URLSearchParams(searchParams.toString());
      for (const [key, value] of Object.entries(next)) {
        if (value) params.set(key, value);
        else params.delete(key);
      }
      // Any change to the result set invalidates the current page number.
      params.delete("page");

      const qs = params.toString();
      startTransition(() => router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false }));
    },
    [pathname, router, searchParams],
  );

  // Debounce typing; the effect no-ops once the URL catches up.
  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed === urlQuery) return;
    const timer = setTimeout(() => commit({ [searchParam]: trimmed }), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query, urlQuery, commit, searchParam]);

  const filters = visibleFilters({ param: filterParam, allLabel: allOptionLabel, options }, extraFilters);
  const collapsible = filters.length > 1;
  const active = appliedFilters(filters, (param) => searchParams.get(param));

  const hasFilters =
    urlQuery !== "" || Boolean(searchParams.get(filterParam)) || extraFilters.some((f) => searchParams.get(f.param));

  const clearAll = () => {
    setQuery("");
    commit({
      [searchParam]: "",
      [filterParam]: "",
      ...Object.fromEntries(extraFilters.map((f) => [f.param, ""])),
    });
  };

  return (
    <div className="bg-sf rounded-card p-3 border border-ln shadow-sh flex flex-col sm:flex-row sm:flex-wrap items-stretch sm:items-center gap-2.5 sm:gap-3">
      <div className="relative min-w-0 sm:grow sm:basis-56 sm:max-w-md">
        <Search
          className={`pointer-events-none w-4 h-4 text-t3 absolute left-3 top-1/2 -translate-y-1/2 ${isPending ? "animate-pulse" : ""}`}
          strokeWidth={1.8}
        />
        <input
          type="search"
          value={query}
          placeholder={searchPlaceholder}
          aria-label={searchPlaceholder}
          aria-busy={isPending}
          onChange={(e) => setQuery(e.target.value)}
          className={`w-full pl-9 pr-3 placeholder-t3 placeholder:text-sm sm:placeholder:text-ui focus:bg-sf ${CONTROL_CLASS}`}
        />
      </div>

      {/* Phones: the Filters button, what is applied, and Clear. Shown whenever there is
          something to open or clear, so typing never makes it jump. From `sm` it moves to
          the end of the row and holds only "Searching…" and Clear. */}
      <div
        className={`${collapsible || hasFilters ? "flex" : "hidden sm:flex"} flex-wrap items-center gap-1.5 sm:gap-2 sm:order-last sm:ml-auto`}
      >
        {collapsible && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-controls={panelId}
            className={`sm:hidden inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-md border px-3 text-ui font-semibold transition-colors ${
              open ? "border-acc bg-sf text-t1" : "border-ln bg-sf2 text-t2"
            }`}
          >
            <SlidersHorizontal className="h-4 w-4" strokeWidth={1.8} />
            Filters
            {active.length > 0 && <CountBadge count={active.length} tone="accent" />}
          </button>
        )}
        {isPending && <span className="hidden sm:inline text-caption text-t3">Searching…</span>}
        {collapsible &&
          !open &&
          active.map((a) => (
            <button
              key={a.param}
              type="button"
              onClick={() => commit({ [a.param]: "" })}
              aria-label={`Remove filter ${a.label}`}
              className="sm:hidden inline-flex min-h-9 max-w-full items-center gap-1 rounded-pill bg-accS pl-3 pr-2 text-caption font-semibold text-acc"
            >
              <span className="truncate">{a.label}</span>
              <X className="h-3.5 w-3.5 shrink-0" strokeWidth={2} />
            </button>
          ))}
        {hasFilters && (
          <button
            type="button"
            onClick={clearAll}
            className="flex min-h-9 sm:min-h-0 items-center gap-1 py-1.5 px-2.5 rounded-md border border-ln bg-sf2 text-caption font-semibold text-t2 hover:border-accL hover:text-t1 transition-colors"
          >
            <X className="w-3.5 h-3.5" strokeWidth={2} />
            Clear
          </button>
        )}
      </div>

      {filters.length > 0 && (
        <div id={panelId} className={`${collapsible && !open ? "hidden" : "grid"} grid-cols-1 gap-2 sm:contents`}>
          {filters.map((f) => (
            <select
              key={f.param}
              value={searchParams.get(f.param) ?? ""}
              aria-label={f.allLabel}
              onChange={(e) => commit({ [f.param]: e.target.value })}
              className={SELECT_CLASS}
            >
              <option value="">{f.allLabel}</option>
              {f.options.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
            </select>
          ))}
        </div>
      )}
    </div>
  );
}
