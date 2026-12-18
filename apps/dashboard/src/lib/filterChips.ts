/**
 * Pure helpers behind `ListFilterBar`: which dropdowns render, and which of them are
 * currently applied (shown as removable chips on phones). No React, no router — the bar
 * passes in a param reader, so this stays unit-testable.
 */

export interface FilterOptionLike {
  id: string;
  label: string;
}

export interface FilterLike {
  param: string;
  allLabel: string;
  options: readonly FilterOptionLike[];
}

export interface AppliedFilter {
  param: string;
  label: string;
}

/** Dropdowns that will actually render, in order: a dropdown with fewer than two options
 *  has nothing to choose between, so it is hidden. Returns a new array. */
export function visibleFilters<T extends FilterLike>(primary: T, extras: readonly T[]): T[] {
  return [primary, ...extras].filter((f) => f.options.length > 1);
}

/** The filters that currently have a value, labelled for display. A value no option
 *  matches (an old link, a hand-edited URL) falls back to the raw value, never hides. */
export function appliedFilters(
  filters: readonly FilterLike[],
  read: (param: string) => string | null,
): AppliedFilter[] {
  return filters.flatMap((f) => {
    const value = read(f.param);
    if (!value) return [];
    return [{ param: f.param, label: f.options.find((o) => o.id === value)?.label ?? value }];
  });
}
