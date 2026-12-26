/**
 * Text for what the engine reports, in the interface language (LANG-001, UI-005).
 *
 * The engine sends a stage name, page counts and an error code with every
 * message; its own sentences are English only. The interface builds the
 * sentence the person reads from those fields instead, so a conversion in
 * Arabic shows Arabic progress and errors.
 */
import type { ProgressInfo } from '../types';

type Translate = (key: string, vars?: Record<string, string | number>) => string;

/** An error from the engine or the desktop bridge. */
export interface EngineError {
  code?: string;
  /** The engine's own English text, shown only when the code is not known here. */
  message?: string;
}

// Requests the engine could not parse: a fault in the app, not in the document.
const REQUEST_CODES = new Set(['INVALID_JSON', 'INVALID_COMMAND', 'UNKNOWN_COMMAND']);

export function describeEngineError(t: Translate, error: EngineError): string {
  const code = error.code && REQUEST_CODES.has(error.code) ? 'ENGINE_REQUEST' : error.code;
  if (code) {
    const key = `error.code.${code}`;
    const text = t(key);
    if (text !== key) return text;
  }
  return error.message || t('error.code.CONVERSION_FAILED');
}

const STAGES = new Set(['extracting', 'ocr', 'reading_document', 'reading_slides', 'exporting']);

export function describeProgress(t: Translate, progress: ProgressInfo): string {
  const vars = { current: progress.currentPage, total: progress.totalPages };
  if (STAGES.has(progress.stage)) return t(`progress.stage.${progress.stage}`, vars);
  if (progress.stage === 'starting') return t('progress.starting');
  if (progress.stage === 'preparing') return t('progress.preparing');
  if (progress.currentPage > 0 && progress.totalPages > 0) return t('progress.stage.other', vars);
  return t('progress.preparing');
}
