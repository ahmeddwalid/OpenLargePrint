import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RECENT_DOCS_KEY, forgetHistory, keepsHistory, setKeepsHistory } from '../api/history';
import { loadReadingPage, saveReadingPage } from '../api/pages';
import { SettingsMenu } from '../components/SettingsMenu';

afterEach(() => localStorage.clear());

function keepSomeHistory() {
  localStorage.setItem(RECENT_DOCS_KEY, JSON.stringify([{ sourceName: 'contract.pdf' }]));
  saveReadingPage('contract.pdf', 40, 12);
  saveReadingPage('notes.pdf', 3, 2);
  localStorage.setItem('openlargeprint_theme', 'dark');
}

describe('remembering books on a shared computer', () => {
  it('remembers books unless the person turns it off', () => {
    expect(keepsHistory()).toBe(true);
    keepSomeHistory();
    expect(loadReadingPage('contract.pdf', 40)).toBe(12);
  });

  it('forgets recent books and reading positions, and nothing else', () => {
    keepSomeHistory();
    forgetHistory();
    expect(localStorage.getItem(RECENT_DOCS_KEY)).toBeNull();
    expect(loadReadingPage('contract.pdf', 40)).toBeNull();
    expect(loadReadingPage('notes.pdf', 3)).toBeNull();
    expect(localStorage.getItem('openlargeprint_theme')).toBe('dark');
  });

  it('keeps no reading position while turned off', () => {
    setKeepsHistory(false);
    saveReadingPage('contract.pdf', 40, 12);
    expect(loadReadingPage('contract.pdf', 40)).toBeNull();
  });

  it('turning it off in Settings forgets what was kept', async () => {
    keepSomeHistory();
    const forgotten = vi.fn();
    render(
      <SettingsMenu
        theme="sepia"
        onThemeChange={() => {}}
        interfaceSize={1}
        onInterfaceSizeChange={() => {}}
        onHistoryForgotten={forgotten}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: /settings/i }));
    const option = screen.getByRole('checkbox', { name: /remember recent books/i });
    expect(option).toBeChecked();
    expect(option).toHaveAccessibleDescription(/shared computer/i);

    await userEvent.click(option);
    expect(option).not.toBeChecked();
    expect(keepsHistory()).toBe(false);
    expect(localStorage.getItem(RECENT_DOCS_KEY)).toBeNull();
    expect(loadReadingPage('contract.pdf', 40)).toBeNull();
    expect(forgotten).toHaveBeenCalledOnce();
  });
});
