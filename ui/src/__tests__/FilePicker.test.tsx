import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { FilePicker } from '../components/FilePicker';

describe('FilePicker', () => {
  it('opens the file dialog from one button, not only by drag-and-drop (A11Y-004)', async () => {
    render(<FilePicker selectedFile={null} onFileSelect={vi.fn()} onClear={vi.fn()} />);
    const input = screen.getByLabelText('Upload document file');
    const openDialog = vi.spyOn(input, 'click').mockImplementation(() => {});
    const zone = screen.getByRole('button', { name: /drop a file here/i });
    expect(zone.tagName).toBe('BUTTON');
    expect(zone).toHaveAccessibleDescription(/supported: pdf/i);
    await userEvent.click(zone);
    expect(openDialog).toHaveBeenCalledTimes(1);
  });

  it('has one tab stop for choosing a file', () => {
    render(<FilePicker selectedFile={null} onFileSelect={vi.fn()} onClear={vi.fn()} />);
    expect(screen.getAllByRole('button')).toHaveLength(1);
  });
});
