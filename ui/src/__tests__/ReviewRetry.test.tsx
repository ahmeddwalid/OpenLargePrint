import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { sidecar } from '../api/sidecarClient';
import { ReviewScreen } from '../components/ReviewScreen';
import type { ReviewItem } from '../types';

const flagged: ReviewItem[] = [
  {
    id: 'rev-1',
    source_page: 4,
    block_id: 'p4_b1',
    reason: 'Low recognition confidence',
    original_snippet: '',
    converted_text: 'Tbe contrcat is void',
    status: 'pending',
  },
];

afterEach(() => {
  delete (window as any).__TAURI__;
});

describe('Recognising a flagged page again (UI-004)', () => {
  it('asks the desktop shell for the page only and maps the new blocks', async () => {
    const invoke = vi.fn().mockResolvedValue({
      type: 'review_data',
      page_number: 4,
      page_blocks: [
        { id: 'p4_marker', type: 'page_marker', source_page: 4 },
        { id: 'p4_b1', type: 'paragraph', text: 'The contract is void', source_page: 4, confidence: 0.93 },
      ],
      flagged_pages: [
        { page_number: 2, block_id: 'p2_b1', converted_text: 'Other page', reason: 'Low confidence', confidence: 0.6 },
        { page_number: 4, block_id: 'p4_b1', converted_text: 'The contract is void', reason: 'Page recognised again.', confidence: 0.93 },
      ],
    });
    (window as any).__TAURI__ = { core: { invoke } };

    const result = await sidecar.retryPage(4);

    expect(invoke).toHaveBeenCalledWith('retry_page', { pageNumber: 4 });
    expect(result.blocks.map((b) => b.block_type)).toEqual(['page_marker', 'paragraph']);
    expect(result.items).toHaveLength(1);
    expect(result.items[0]).toMatchObject({ source_page: 4, block_id: 'p4_b1', converted_text: 'The contract is void' });
  });

  it('passes on the engine message when the page cannot be recognised again', async () => {
    const invoke = vi.fn().mockRejectedValue('The original document is unavailable. Reopen it to retry this page.');
    (window as any).__TAURI__ = { core: { invoke } };

    await expect(sidecar.retryPage(4)).rejects.toThrow('The original document is unavailable');
  });

  it('shows the new text after a retry, and the reason when it fails', async () => {
    let fail = false;
    const Harness = () => {
      const [items, setItems] = useState(flagged);
      return (
        <ReviewScreen
          reviewItems={items}
          onAccept={vi.fn()}
          onFinish={vi.fn()}
          onRetry={async () => {
            if (fail) throw new Error('Recognising the page again took too long.');
            setItems([{ ...flagged[0], id: 'rev-p4-1', converted_text: 'The contract is void' }]);
          }}
        />
      );
    };
    render(<Harness />);
    const editor = screen.getByRole('textbox');
    expect(editor).toHaveValue('Tbe contrcat is void');

    await userEvent.click(screen.getByRole('button', { name: /recognize this page again/i }));
    expect(await screen.findByText(/page recognised again/i)).toBeInTheDocument();
    expect(editor).toHaveValue('The contract is void');

    fail = true;
    await userEvent.click(screen.getByRole('button', { name: /recognize this page again/i }));
    expect(await screen.findByText(/took too long/i)).toBeInTheDocument();
    expect(editor).toHaveValue('The contract is void');
  });
});
