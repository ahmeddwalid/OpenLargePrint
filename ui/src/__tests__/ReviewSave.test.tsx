import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

type Listener = (event: { payload: any }) => void;

/** A desktop shell that converts one scanned page and flags one section for review. */
function fakeShell() {
  const listeners: Record<string, Listener[]> = {};
  const emit = (name: string, payload: any) => (listeners[name] || []).slice().forEach((l) => l({ payload }));
  const invoke = vi.fn(async (cmd: string, args?: any) => {
    switch (cmd) {
      case 'get_cli_arg_file':
        return { path: '/books/contract-law.pdf', name: 'contract-law.pdf', size: 1000 };
      case 'get_system_paths':
        return { downloads: '/home/reader/Downloads', desktop: '', documents: '' };
      case 'start_conversion':
        queueMicrotask(() =>
          emit('sidecar-success', {
            output_path: '/books/contract-law-large.pdf',
            page_count: 1,
            document_ir: {
              blocks: [
                { id: 'p1_marker', type: 'page_marker', source_page: 1 },
                { id: 'p1_b1', type: 'paragraph', text: 'Tbe contrcat is void', source_page: 1 },
              ],
              pages: [{ page_number: 1 }],
            },
            review_items: [
              { page_number: 1, block_id: 'p1_b1', converted_text: 'Tbe contrcat is void', reason: 'Low confidence', confidence: 0.6 },
            ],
          })
        );
        return { job_id: 'job-1', status: 'started' };
      case 'export_from_ir':
        queueMicrotask(() => emit('sidecar-success', { output_path: args.settings.outputPath }));
        return { status: 'started' };
      default:
        return null;
    }
  });
  const listen = vi.fn(async (name: string, cb: Listener) => {
    (listeners[name] ||= []).push(cb);
    return () => {
      listeners[name] = listeners[name].filter((l) => l !== cb);
    };
  });
  return { invoke, listen };
}

afterEach(() => {
  delete (window as any).__TAURI__;
  localStorage.clear();
});

describe('Review corrections (UI-004)', () => {
  it('saves corrected text into the converted file when review ends', async () => {
    const shell = fakeShell();
    (window as any).__TAURI__ = { core: { invoke: shell.invoke }, event: { listen: shell.listen } };
    render(<App />);

    await userEvent.click(await screen.findByRole('button', { name: /make a 20 point large-print pdf/i }));
    const editor = await screen.findByRole('textbox');
    await userEvent.clear(editor);
    await userEvent.type(editor, 'The contract is void');
    await userEvent.click(screen.getAllByRole('button', { name: /accept all flagged sections/i })[0]);

    expect(await screen.findByText(/reviewed text is saved/i)).toBeInTheDocument();
    const exportCall = shell.invoke.mock.calls.find(([cmd]) => cmd === 'export_from_ir');
    expect(exportCall?.[1]).toMatchObject({
      filePath: '/books/contract-law.pdf',
      settings: { pageRange: '', textEdits: { p1_b1: 'The contract is void' } },
    });
  });

  it('saves an edit made on the last section with Accept as-is', async () => {
    const shell = fakeShell();
    (window as any).__TAURI__ = { core: { invoke: shell.invoke }, event: { listen: shell.listen } };
    render(<App />);

    await userEvent.click(await screen.findByRole('button', { name: /make a 20 point large-print pdf/i }));
    const editor = await screen.findByRole('textbox');
    await userEvent.clear(editor);
    await userEvent.type(editor, 'The contract is voidable');
    await userEvent.click(screen.getByRole('button', { name: /accept as-is/i }));

    expect(await screen.findByText(/reviewed text is saved/i)).toBeInTheDocument();
    const exportCall = shell.invoke.mock.calls.find(([cmd]) => cmd === 'export_from_ir');
    expect(exportCall?.[1]).toMatchObject({ settings: { textEdits: { p1_b1: 'The contract is voidable' } } });
  });

  it('does not rewrite the file when nothing was changed', async () => {
    const shell = fakeShell();
    (window as any).__TAURI__ = { core: { invoke: shell.invoke }, event: { listen: shell.listen } };
    render(<App />);

    await userEvent.click(await screen.findByRole('button', { name: /make a 20 point large-print pdf/i }));
    await screen.findByRole('textbox');
    await userEvent.click(screen.getAllByRole('button', { name: /accept all flagged sections/i })[0]);

    expect(shell.invoke.mock.calls.some(([cmd]) => cmd === 'export_from_ir')).toBe(false);
  });
});
