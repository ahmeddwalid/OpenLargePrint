import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ReaderView } from '../components/ReaderView';
import { loadReadingPage, parsePageList, saveReadingPage } from '../api/pages';
import type { DocumentBlock, DocumentIR } from '../types';

function book(pageCount: number): DocumentIR {
  const blocks: DocumentBlock[] = [];
  for (let page = 1; page <= pageCount; page++) {
    blocks.push({ id: `p${page}_marker`, block_type: 'page_marker', source_page: page });
    blocks.push({ id: `p${page}_b1`, block_type: 'paragraph', text: `Text of page ${page}`, source_page: page });
  }
  return { schema_version: '1.1.0', source_file: '/books/contract-law.pdf', source_mime: 'application/pdf', page_count: pageCount, blocks };
}

function renderReader(doc: DocumentIR, onExport = vi.fn()) {
  render(
    <ReaderView documentIR={doc} initialSize={20} currentTheme="light" onThemeChange={vi.fn()} onBack={vi.fn()} onExport={onExport} />
  );
  return onExport;
}

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe('parsePageList (OUT-010)', () => {
  const pages = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
  it('reads single pages, ranges and lists', () => {
    expect(parsePageList('4', pages)).toEqual([4]);
    expect(parsePageList('3-6', pages)).toEqual([3, 4, 5, 6]);
    expect(parsePageList('9, 2–3, 2', pages)).toEqual([2, 3, 9]);
    expect(parsePageList('1، 2', pages)).toEqual([1, 2]);
  });
  it('refuses text that is not a page list or names a missing page', () => {
    for (const text of ['', 'abc', '7-3', '0', '11', '2-12', '1,,x']) {
      expect(parsePageList(text, pages)).toBeNull();
    }
  });
});

describe('Moving around a long book (OUT-010)', () => {
  it('goes to an original page', async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    renderReader(book(40));

    await userEvent.type(screen.getByLabelText(/go to original page/i), '27');
    await userEvent.click(screen.getByRole('button', { name: /^go$/i }));
    expect(scroll.mock.contexts.at(-1)).toHaveAttribute('id', 'p27_marker');
    expect(document.activeElement).toHaveAttribute('id', 'p27_marker');
    // A screen reader reads the marker's own text; a focusable separator would
    // be announced as a splitter control with a value.
    expect(document.activeElement).not.toHaveAttribute('role');
    expect(document.activeElement).toHaveTextContent(/27/);

    await userEvent.clear(screen.getByLabelText(/go to original page/i));
    await userEvent.type(screen.getByLabelText(/go to original page/i), '90');
    await userEvent.click(screen.getByRole('button', { name: /^go$/i }));
    expect(screen.getByRole('status')).toHaveTextContent('This book has no original page 90. Its pages run from 1 to 40.');
  });

  it('saves a range of pages, or the whole book when no pages are given', async () => {
    const onExport = renderReader(book(40));
    await userEvent.click(screen.getByRole('button', { name: /save document/i }));
    expect(onExport).toHaveBeenLastCalledWith({ pages: undefined, fontPt: 20, lineSpacing: 1.6 });

    await userEvent.type(screen.getByLabelText(/pages to save/i), '12-14, 30');
    await userEvent.click(screen.getByRole('button', { name: /save pages 12-14, 30/i }));
    expect(onExport).toHaveBeenLastCalledWith({ pages: [12, 13, 14, 30], fontPt: 20, lineSpacing: 1.6 });

    await userEvent.clear(screen.getByLabelText(/pages to save/i));
    await userEvent.type(screen.getByLabelText(/pages to save/i), '35-50');
    await userEvent.click(screen.getByRole('button', { name: /save document/i }));
    expect(onExport).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('status')).toHaveTextContent(/from 1 to 40/);
  });

  it('remembers the page reached and opens the book there next time', () => {
    let notify: (entries: Partial<IntersectionObserverEntry>[]) => void = () => {};
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback: typeof notify) { notify = callback; }
      observe() {}
      disconnect() {}
    });
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;

    renderReader(book(40));
    notify([{ isIntersecting: true, target: document.getElementById('p18_marker')! }]);
    expect(loadReadingPage('/books/contract-law.pdf', 40)).toBe(18);

    saveReadingPage('/books/contract-law.pdf', 40, 18);
    document.body.innerHTML = '';
    renderReader(book(40));
    expect(scroll.mock.contexts.at(-1)).toHaveAttribute('id', 'p18_marker');
    expect(screen.getByRole('status')).toHaveTextContent('Opened at original page 18');
  });
});
