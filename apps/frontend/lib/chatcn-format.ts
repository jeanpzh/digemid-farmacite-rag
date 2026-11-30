const THIN = " ";
const currencyFormatterCache = new Map<string, Intl.NumberFormat>();

function getCurrencyFormatter(currency: string, locale: string | undefined, digits: number) {
  const key = `${locale ?? "default"}:${currency}:${digits}`;
  let formatter = currencyFormatterCache.get(key);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
    currencyFormatterCache.set(key, formatter);
  }
  return formatter;
}

/** Token count with thin-space grouping: 48 210. */
export function formatTokenCount(n: number) {
  return Math.round(n)
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, THIN);
}

/**
 * Money at the precision that matters: `$1.84`, `$0.042`, `$0.0031`, and `<$0.0001` for dust.
 * Small amounts keep two significant figures so per-message costs stay comparable.
 */
export function formatCost(value: number, currency = "USD", locale?: string) {
  if (value === 0) return getCurrencyFormatter(currency, locale, 2).format(0);
  if (Math.abs(value) < 0.0001) return `<${getCurrencyFormatter(currency, locale, 4).format(0.0001)}`;
  if (Math.abs(value) >= 1) return getCurrencyFormatter(currency, locale, 2).format(value);
  const digits = Math.min(4, Math.max(2, 1 - Math.floor(Math.log10(Math.abs(value)))));
  return getCurrencyFormatter(currency, locale, digits).format(value);
}
