/**
 * What the app remembers about the books someone has read.
 *
 * Recent documents keep each book's text in the webview's storage, and the
 * Reader keeps the last page reached in each book. On a shared computer, such
 * as one in a university library, the next person can see both, so the person
 * can turn this off. Turning it off also forgets what is already kept.
 */

const KEEP_KEY = 'openlargeprint_keep_history';
export const RECENT_DOCS_KEY = 'openlargeprint_recent_docs';
export const POSITION_PREFIX = 'openlargeprint_position:';

export function keepsHistory(): boolean {
  try {
    return localStorage.getItem(KEEP_KEY) !== 'false';
  } catch {
    return true;
  }
}

/** Remove the recent books and every saved reading position. */
export function forgetHistory(): void {
  try {
    localStorage.removeItem(RECENT_DOCS_KEY);
    const positions: string[] = [];
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i);
      if (key?.startsWith(POSITION_PREFIX)) positions.push(key);
    }
    positions.forEach((key) => localStorage.removeItem(key));
  } catch {
    // Storage disabled: there is nothing kept to forget.
  }
}

export function setKeepsHistory(keep: boolean): void {
  try {
    localStorage.setItem(KEEP_KEY, keep ? 'true' : 'false');
  } catch {
    // Storage disabled: nothing is kept either way.
  }
  if (!keep) forgetHistory();
}
