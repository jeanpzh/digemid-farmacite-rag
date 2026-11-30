export const MIN_PDF_SCALE = 0.75;
export const MAX_PDF_SCALE = 1.75;

export function getAdjacentPdfPage(
  currentPage: number,
  offset: number,
  totalPages: number,
) {
  return Math.min(Math.max(currentPage + offset, 1), Math.max(totalPages, 1));
}

export function changePdfScale(currentScale: number, delta: number) {
  const nextScale = currentScale + delta;
  return Math.min(
    Math.max(Number(nextScale.toFixed(2)), MIN_PDF_SCALE),
    MAX_PDF_SCALE,
  );
}

export function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function findPdfPassageRanges(items: readonly string[], excerpt: string) {
  const passage = excerpt.replace(/\s+/g, "");
  const ranges = new Map<number, [number, number]>();
  if (!passage) return ranges;

  // PDF text items can split words and lines. Compare without whitespace, while
  // retaining the original offsets for rendering the mark in each text item.
  const words = items.map((item) => item.replace(/\s+/g, ""));
  const match = new RegExp(escapeRegExp(passage), "iu").exec(words.join(""));
  if (!match) return ranges;

  let offset = 0;
  const end = match.index + match[0].length;
  for (const [index, word] of words.entries()) {
    const startInItem = Math.max(0, match.index - offset);
    const endInItem = Math.min(word.length, end - offset);
    if (startInItem < endInItem) {
      const characters = Array.from(items[index].matchAll(/\S/g));
      ranges.set(index, [characters[startInItem].index, characters[endInItem - 1].index + 1]);
    }
    offset += word.length;
    if (offset >= end) break;
  }
  return ranges;
}
