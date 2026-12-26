import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { loadInterfaceSize } from '../api/interfaceSize';

function desktopShell() {
  const setZoom = vi.fn().mockResolvedValue(undefined);
  (window as any).__TAURI__ = {
    core: { invoke: vi.fn().mockResolvedValue(null) },
    event: { listen: vi.fn().mockResolvedValue(() => {}) },
    webview: { getCurrentWebview: () => ({ setZoom }) },
  };
  return setZoom;
}

afterEach(() => {
  delete (window as any).__TAURI__;
  localStorage.clear();
  document.documentElement.style.removeProperty('zoom');
});

describe('Interface size (A11Y-002)', () => {
  it('zooms the window to the chosen size and keeps it for the next start', async () => {
    const setZoom = desktopShell();
    const { unmount } = render(<App />);
    expect(setZoom).toHaveBeenLastCalledWith(1);

    await userEvent.click(screen.getByRole('button', { name: /settings/i }));
    await userEvent.selectOptions(screen.getByLabelText(/interface size/i), '150%');
    expect(setZoom).toHaveBeenLastCalledWith(1.5);
    unmount();

    const nextStart = desktopShell();
    render(<App />);
    expect(nextStart).toHaveBeenLastCalledWith(1.5);
  });

  it('zooms the page itself outside the desktop app', async () => {
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /settings/i }));
    await userEvent.selectOptions(screen.getByLabelText(/interface size/i), '200%');
    await vi.waitFor(() => expect(document.documentElement.style.getPropertyValue('zoom')).toBe('2'));
  });

  it('ignores a saved size it does not offer', () => {
    localStorage.setItem('openlargeprint_interface_size', '7');
    expect(loadInterfaceSize()).toBe(1);
  });
});

describe('High-contrast themes (A11Y-004)', () => {
  it('offers yellow on black and white on black, and remembers the choice', async () => {
    render(<App />);
    await userEvent.click(screen.getByRole('button', { name: /settings/i }));
    const colours = screen.getByLabelText(/colours/i);
    expect(screen.getByRole('option', { name: /white on black/i })).toBeInTheDocument();
    await userEvent.selectOptions(colours, 'contrast-yellow');
    expect(document.documentElement.getAttribute('data-theme')).toBe('contrast-yellow');
    expect(localStorage.getItem('openlargeprint_theme')).toBe('contrast-yellow');
  });
});
