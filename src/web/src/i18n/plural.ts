/** What a message can be filled with. */
export type Value = string | number | boolean | null | undefined;

const rules = new Intl.PluralRules("ar");

/** The Arabic form that goes with a count; "#" stands for the count itself. */
export function plural(count: Value, forms: Partial<Record<Intl.LDMLPluralRule, string>> & { other: string }) {
  const n = typeof count === "string" ? Number(count.replace(/,/g, "")) : Number(count);
  return (forms[rules.select(n)] ?? forms.other).replace("#", String(count));
}
