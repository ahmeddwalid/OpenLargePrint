/**
 * Type definitions for OpenLargePrint Web/Desktop UI.
 * Adheres to SPEC.md (UI-001..006, A11Y-001..005, OUT-002..011) and DESIGN.md §2, §9.
 */

export type TextSize = 18 | 20 | 24 | 28;
export type PaperSize = 'A4' | 'A3';
export type OutputFormat = 'pdf' | 'docx' | 'html' | 'searchable_pdf';
/** Colour themes, in the order they are offered. The two high-contrast themes are for readers who need the most contrast (A11Y-004). */
export const APP_THEMES = ['sepia', 'light', 'dark', 'contrast-yellow', 'contrast-white', 'auto'] as const;
export type AppTheme = (typeof APP_THEMES)[number];

export interface ImageAsset {
  asset_id?: string;
  file_path?: string;
  data_url?: string;
  mime_type?: string;
  width?: number;
  height?: number;
  alt_text?: string;
}

/** Bold / italic / underline over [start, end) of a block's text (IR schema 1.1). */
export interface InlineStyle {
  start: number;
  end: number;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
}

export interface DocumentBlock {
  id: string;
  block_type: 'heading' | 'paragraph' | 'list_item' | 'table' | 'figure' | 'caption' | 'quote' | 'page_marker' | 'code' | 'page_header' | 'page_footer' | 'footnote' | 'marginalia' | 'toc_entry' | 'decorative' | 'aside';
  text?: string;
  source_page?: number;
  bbox?: [number, number, number, number];
  heading_level?: number;
  table_data?: string[][];
  caption?: string;
  image_asset?: ImageAsset;
  warnings?: string[];
  reading_order_index?: number;
  confidence?: number;
  /** The source's own marker at the start of text ("1", "a)", "A:"). */
  list_marker?: string | null;
  indent_level?: number;
  /** Finer meaning: "figure_text", "dialogue", "page_note", "contents", ... */
  role?: string | null;
  styles?: InlineStyle[];
  /** The block's own language and direction, kept from extraction (LANG-001). */
  language?: string;
  text_direction?: 'ltr' | 'rtl';
}

export interface PageInfo {
  page_number: number;
  /** Page number printed in the book, when it differs from the file's page order. */
  printed_page?: string;
}

export interface DocumentIR {
  schema_version: string;
  source_file: string;
  source_mime: string;
  page_count: number;
  blocks: DocumentBlock[];
  pages?: PageInfo[];
  warnings?: string[];
  reading_order?: string[];
}

export interface ReviewItem {
  id: string;
  source_page: number;
  block_id?: string;
  reason: string;
  original_snippet: string;
  original_preview?: string;
  converted_text: string;
  status: 'pending' | 'accepted' | 'retried';
}

export interface ConversionSettings {
  textSize: TextSize;
  customBodyPt?: number | null;
  customLineSpacing?: number;
  textEdits?: Record<string, string>;
  paperSize: PaperSize;
  outputFormat: OutputFormat;
  pageRange: string;
  outputPath?: string;
  monochrome?: boolean;
  pageBreakOnSourcePage?: boolean;
}

export interface ProgressInfo {
  elapsedSeconds?: number;
  currentPage: number;
  totalPages: number;
  stage: string;
  humanMessage: string;
  percent: number;
}

export interface InspectResult {
  filePath: string;
  mimeType: string;
  pageCount: number;
  detectedType: 'native_pdf' | 'scanned_pdf' | 'docx' | 'pptx' | 'unknown';
  estimatedDurationSeconds?: number;
}
