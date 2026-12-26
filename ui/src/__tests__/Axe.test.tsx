import { render } from '@testing-library/react';
import axe from 'axe-core';
import type { ReactElement } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { AdvancedOptions } from '../components/AdvancedOptions';
import { DocumentTypeSelector } from '../components/DocumentTypeSelector';
import { FilePicker } from '../components/FilePicker';
import { PaperSizeSelector } from '../components/PaperSizeSelector';
import { ProgressScreen } from '../components/ProgressScreen';
import { ReaderView } from '../components/ReaderView';
import { ReviewScreen } from '../components/ReviewScreen';
import { TextSizeSelector } from '../components/TextSizeSelector';
import type { DocumentIR } from '../types';

// Automated WCAG checks on each screen (A11Y-001, A11Y-003). jsdom has no
// layout, so colour contrast is checked by the theme tests, not here.
async function violations(ui: ReactElement): Promise<string[]> {
  const { container } = render(ui);
  const result = await axe.run(container, { rules: { 'color-contrast': { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`);
}

const book: DocumentIR = {
  schema_version: '1.0.0',
  source_file: 'contract.pdf',
  source_mime: 'application/pdf',
  page_count: 2,
  blocks: [
    { id: 'm1', block_type: 'page_marker', text: '', source_page: 1 },
    { id: 'h1', block_type: 'heading', heading_level: 1, text: 'Contract law', source_page: 1 },
    { id: 'p1', block_type: 'paragraph', text: 'An offer must be accepted.', source_page: 1 },
    { id: 'm2', block_type: 'page_marker', text: '', source_page: 2 },
    { id: 'p2', block_type: 'paragraph', text: 'عقد بيع ابتدائي', source_page: 2 },
  ],
};

describe('axe finds no accessibility violations', () => {
  it.each([
    ['file picker', <FilePicker selectedFile={null} onFileSelect={vi.fn()} onClear={vi.fn()} />],
    ['text size', <TextSizeSelector value={20} onChange={vi.fn()} customBodyPt={null} onCustomBodyPtChange={vi.fn()} />],
    ['paper size', <PaperSizeSelector value="A4" onChange={vi.fn()} />],
    ['format', <DocumentTypeSelector value="pdf" onChange={vi.fn()} />],
    ['advanced options', (
      <AdvancedOptions
        pageRange="" onPageRangeChange={vi.fn()} monochrome={false} onMonochromeChange={vi.fn()}
        pageBreakOnSourcePage={false} onPageBreakOnSourcePageChange={vi.fn()}
        searchableOriginal={false} onSearchableOriginalChange={vi.fn()}
      />
    )],
    ['progress', (
      <ProgressScreen
        fileName="contract.pdf" onCancel={vi.fn()}
        progress={{ currentPage: 3, totalPages: 10, stage: 'ocr', humanMessage: 'Reading page 3 of 10', percent: 30 }}
      />
    )],
    ['review', (
      <ReviewScreen
        reviewItems={[{
          id: '1', source_page: 2, reason: 'Low recognition confidence', original_snippet: '',
          converted_text: 'An ofer must be acepted.', status: 'pending',
        }]}
        onAccept={vi.fn()} onRetry={vi.fn()} onFinish={vi.fn()}
      />
    )],
    ['reader', (
      <ReaderView
        documentIR={book} initialSize={20} currentTheme="sepia"
        onThemeChange={vi.fn()} onBack={vi.fn()} onExport={vi.fn()}
      />
    )],
  ])('%s', async (_name, ui) => {
    expect(await violations(ui)).toEqual([]);
  });
});
