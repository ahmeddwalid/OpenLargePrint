/**
 * Page lists typed by the reader, and where they stopped reading (OUT-010).
 */
import { POSITION_PREFIX, keepsHistory } from './history';

/**
 * Parse "5", "3-7" or "1, 4, 10-12" into sorted original page numbers.
 * Returns null when the text is not a page list or names a page the document lacks.
 */
export function parsePageList(text: string, available: number[]): number[] | null {
  const known = new Set(available);
  const pages = new Set<number>();
  const parts = text.split(/[,،]/).map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) return null;
  for (const part of parts) {
    const match = /^(\d+)\s*[-–]\s*(\d+)$/.exec(part) ?? /^(\d+)$/.exec(part);
    if (!match) return null;
    const first = Number(match[1]);
    const last = Number(match[2] ?? match[1]);
    if (last < first || last - first > 5000) return null;
    for (let page = first; page <= last; page++) {
      if (!known.has(page)) return null;
      pages.add(page);
    }
  }
  return Array.from(pages).sort((a, b) => a - b);
}


function positionKey(sourceFile: string, pageCount: number): string {
  return `${POSITION_PREFIX}${sourceFile}:${pageCount}`;
}

/** The original page the reader last reached in this document, if any. */
export function loadReadingPage(sourceFile: string, pageCount: number): number | null {
  const page = Number(localStorage.getItem(positionKey(sourceFile, pageCount)));
  return Number.isInteger(page) && page > 0 ? page : null;
}

export function saveReadingPage(sourceFile: string, pageCount: number, page: number): void {
  if (!keepsHistory()) return;
  try {
    localStorage.setItem(positionKey(sourceFile, pageCount), String(page));
  } catch {
    // Storage can be full or disabled; the book then opens at the start.
  }
}
