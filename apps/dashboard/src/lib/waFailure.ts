/**
 * Meta's failure codes in words a salesperson can act on (0061). Unlisted codes fall back
 * to Meta's own text, so a new one is never hidden.
 */
const REASONS: Record<number, string> = {
  130472: "WhatsApp held this marketing message back for this person.",
  131026: "This number can't receive it. It may not be on WhatsApp.",
  131047: "More than 24 hours since they last wrote. Call them instead.",
  131049: "WhatsApp limits how many marketing messages a person gets. Try again another day.",
  131050: "They have opted out of marketing messages from you.",
  131042: "WhatsApp billing problem. Check the payment method in Meta Business settings.",
};

export function failureReason(code?: number | null, detail?: string | null): string {
  const known = code ? REASONS[code] : undefined;
  if (known) return known;
  if (detail) return code ? `${detail} (code ${code})` : detail;
  return "WhatsApp gave no reason.";
}
