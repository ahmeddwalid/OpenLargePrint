import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ProgressScreen } from '../components/ProgressScreen';
import { UpdateNotification } from '../components/UpdateNotification';
import ar from '../i18n/ar';
import en from '../i18n/en';
import { describeEngineError, describeProgress } from '../i18n/engineText';
import { I18nProvider } from '../i18n/i18n';

const tEn = (key: string, vars?: Record<string, string | number>) => {
  let text = en[key] ?? key;
  for (const [name, value] of Object.entries(vars ?? {})) text = text.replace(`{${name}}`, String(value));
  return text;
};

function inArabic(ui: React.ReactElement) {
  localStorage.setItem('openlargeprint_locale', 'ar');
  return render(<I18nProvider>{ui}</I18nProvider>);
}

afterEach(() => localStorage.clear());

describe('string tables (LANG-001)', () => {
  it('has an Arabic string for every English one, with the same placeholders', () => {
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort().join(' ');
    const missing = Object.keys(en).filter((key) => !(key in ar));
    expect(missing).toEqual([]);
    const differing = Object.keys(en).filter((key) => placeholders(en[key]) !== placeholders(ar[key]));
    expect(differing).toEqual([]);
  });
});

describe('engine messages', () => {
  it('builds progress text from the stage and page counts', () => {
    const progress = { currentPage: 3, totalPages: 10, stage: 'ocr', percent: 30 };
    expect(describeProgress(tEn, progress)).toBe('Recognising scanned text, page 3 of 10');
    expect(describeProgress(tEn, { ...progress, stage: 'reading_slides' })).toBe('Reading slide 3 of 10');
    expect(describeProgress(tEn, { ...progress, stage: 'something_new' })).toBe('Working on page 3 of 10');
    expect(describeProgress(tEn, { ...progress, stage: 'preparing', currentPage: 0 })).toBe('Preparing conversion...');
  });

  it('turns an error code into text, and keeps the engine text for codes it does not know', () => {
    expect(describeEngineError(tEn, { code: 'FILE_TOO_LARGE', message: 'English from the engine' }))
      .toBe('The file is larger than the 500 MB limit.');
    expect(describeEngineError(tEn, { code: 'UNKNOWN_COMMAND', message: 'Unrecognized command: x' }))
      .toBe(en['error.code.ENGINE_REQUEST']);
    expect(describeEngineError(tEn, { code: 'SOMETHING_ELSE', message: 'Engine text' })).toBe('Engine text');
    expect(describeEngineError(tEn, {})).toBe(en['error.code.CONVERSION_FAILED']);
  });
});

describe('Arabic interface', () => {
  it('shows conversion progress in Arabic', () => {
    inArabic(
      <ProgressScreen
        progress={{ currentPage: 2, totalPages: 5, stage: 'extracting', percent: 40, elapsedSeconds: 75 }}
        fileName="book.pdf"
        onCancel={() => {}}
      />
    );
    expect(screen.getByRole('heading', { name: ar['progress.title'] })).toBeInTheDocument();
    expect(screen.getByText('قراءة الصفحة 2 من 5')).toBeInTheDocument();
    expect(screen.getByText('الوقت المنقضي: 1 دقيقة و15 ثانية')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: ar['progress.cancel_conversion'] })).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: ar['progress.bar_label'] })).toBeInTheDocument();
  });

  it('shows the update notice in Arabic', () => {
    inArabic(
      <UpdateNotification
        updateInfo={{ available: true, latestVersion: '0.7.0', currentVersion: '0.6.0', releaseUrl: 'https://example.invalid' }}
      />
    );
    expect(screen.getByRole('region', { name: ar['update.region_label'] })).toBeInTheDocument();
    expect(screen.getByText('الإصدار 0.7.0 من OpenLargePrint متاح')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: ar['update.dismiss'] })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: ar['update.view_downloads'] })).toBeInTheDocument();
  });
});
