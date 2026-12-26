import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ReviewScreen } from '../components/ReviewScreen';
import type { ReviewItem } from '../types';

const items: ReviewItem[] = [
  { id: 'rev-1', block_id: 'p1_b1', source_page: 1, reason: 'low confidence', original_snippet: '', converted_text: 'Tbe contrcat is void', status: 'pending' },
  { id: 'rev-2', block_id: 'p2_b1', source_page: 2, reason: 'low confidence', original_snippet: '', converted_text: 'Secnod page', status: 'pending' },
];

const noop = () => {};

describe('review editor (UI-004)', () => {
  it('keeps what the person typed when the list is copied', async () => {
    const { rerender } = render(
      <ReviewScreen reviewItems={items} onAccept={noop} onRetry={async () => {}} onFinish={noop} />
    );
    const editor = screen.getByRole('textbox');
    await userEvent.clear(editor);
    await userEvent.type(editor, 'The contract is void');

    // The app copies the list when anything about a section changes.
    rerender(
      <ReviewScreen reviewItems={items.map((item) => ({ ...item }))} onAccept={noop} onRetry={async () => {}} onFinish={noop} />
    );
    expect(screen.getByRole('textbox')).toHaveValue('The contract is void');
  });
});
