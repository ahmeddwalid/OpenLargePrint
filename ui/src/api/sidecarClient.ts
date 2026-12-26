/**
 * Sidecar API client abstraction for Tauri desktop and browser demo modes.
 * Implements narrow IPC protocols defined in DESIGN.md §9 and SPEC.md SEC-005.
 */

import { ConversionSettings, DocumentBlock, DocumentIR, InspectResult, ProgressInfo, ReviewItem } from '../types';
import type { EngineError } from '../i18n/engineText';

/**
 * Backend DocumentIR block types (snake_case vocabulary) mapped to the UI's
 * display vocabulary. Without this, values like "image"/"list" fall through and
 * render as plain paragraphs.
 */
const BACKEND_BLOCK_TYPE_MAP: Record<string, DocumentBlock['block_type']> = {
  title: 'heading',
  heading: 'heading',
  paragraph: 'paragraph',
  list: 'list_item',
  list_item: 'list_item',
  quote: 'quote',
  footnote: 'footnote',
  table: 'table',
  image: 'figure',
  figure: 'figure',
  caption: 'caption',
  page_marker: 'page_marker',
  aside: 'aside',
};

export interface SidecarCallbacks {
  onProgress: (progress: ProgressInfo) => void;
  onCheckpoint?: (page: number, blocksCount: number) => void;
  onError: (error: EngineError) => void;
  onSuccess: (result: { outputPath: string; documentIR: DocumentIR; reviewItems: ReviewItem[] }) => void;
  onCancelled: () => void;
}

/** An error event from the engine: its code, with its English text kept as a fallback. */
function engineError(payload: { code?: string; message?: string } | undefined, fallback: string): EngineError {
  return payload?.code || payload?.message ? { code: payload.code, message: payload.message } : { code: fallback };
}

/** A failure of the desktop bridge itself (the app's own messages, in English). */
function bridgeError(err: unknown, fallback: string): EngineError {
  const message = typeof err === 'string' ? err : (err as { message?: string } | null)?.message;
  return message ? { message } : { code: fallback };
}

function getTauri() {
  const win = typeof window !== 'undefined' ? (window as unknown as Record<string, any>) : undefined;
  const tauri = win?.__TAURI__;
  if (!tauri) return null;
  const invoke: ((cmd: string, args?: Record<string, any>) => Promise<any>) | undefined =
    tauri.core?.invoke || tauri.invoke;
  const listen = tauri.event?.listen;
  return { tauri, invoke, listen };
}

export class SidecarClient {

  public async openFileDialog(): Promise<{ path: string; name: string; size: number } | null> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        const res = await t.invoke('open_file_dialog');
        if (res && res.path) {
          return res;
        }
      } catch (err) {
        console.error('Tauri open_file_dialog failed:', err);
      }
    }
    return null;
  }

  public async getSystemPaths(): Promise<{ downloads: string; desktop: string; documents: string }> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        const res = await t.invoke('get_system_paths');
        if (res && res.downloads) {
          return res;
        }
      } catch (err) {
        console.error('Tauri get_system_paths failed:', err);
      }
    }
    return {
      downloads: 'Downloads',
      desktop: 'Desktop',
      documents: 'Documents',
    };
  }

  public async chooseSaveLocation(
    defaultName?: string,
    format?: string,
    initialDir?: string
  ): Promise<string | null> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        const res = await t.invoke('choose_save_dialog', {
          defaultName,
          filterExt: format,
          initialDir,
        });
        if (typeof res === 'string' && res.trim().length > 0) {
          return res;
        }
      } catch (err) {
        console.error('Tauri choose_save_dialog failed:', err);
      }
    }
    return null;
  }

  public async inspectFilePath(filePath: string): Promise<{ path: string; name: string; size: number } | null> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        const res = await t.invoke('inspect_file_path', { filePath });
        if (res && res.path) {
          return res;
        }
      } catch (err) {
        console.error('Tauri inspect_file_path failed:', err);
      }
    }
    const norm = filePath.replace(/\\/g, '/');
    const name = norm.split('/').pop() || filePath;
    return { path: filePath, name, size: 0 };
  }

  public async openPathInSystem(filePath: string): Promise<boolean> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        await t.invoke('open_path_in_system', { path: filePath });
        return true;
      } catch (err) {
        console.error('Tauri open_path_in_system failed:', err);
      }
    }
    return false;
  }

  public async revealInFolder(filePath: string): Promise<boolean> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        await t.invoke('reveal_in_folder', { path: filePath });
        return true;
      } catch (err) {
        console.error('Tauri reveal_in_folder failed:', err);
      }
    }
    return false;
  }

  public async getCliArgFile(): Promise<{ path: string; name: string; size: number } | null> {
    const t = getTauri();
    if (t?.invoke) {
      try {
        const res = await t.invoke('get_cli_arg_file');
        if (res && res.path) {
          return res;
        }
      } catch (err) {
        console.error('Tauri get_cli_arg_file failed:', err);
      }
    }
    return null;
  }

  public async inspectFile(filePath: string): Promise<InspectResult> {
    // If Tauri is available, invoke Rust IPC bridge
    const win = typeof window !== 'undefined' ? (window as unknown as Record<string, any>) : undefined;
    if (win?.__TAURI__?.core?.invoke) {
      try {
        const raw = await win.__TAURI__.core.invoke('inspect_file', { filePath });
        if (raw) {
          return {
            filePath,
            mimeType: raw.detected_format === 'pdf' ? 'application/pdf' : 'application/octet-stream',
            pageCount: raw.page_count || 1,
            detectedType: raw.detected_format === 'pdf' ? 'native_pdf' : 'docx',
            estimatedDurationSeconds: (raw.page_count || 1) * 0.8,
          };
        }
      } catch (err) {
        console.error('Tauri inspect failed, using fallback:', err);
      }
    }

    throw new Error('The document could not be inspected. Open it in the desktop app and try again.');
  }

  public async startConversion(
    filePath: string,
    settings: ConversionSettings,
    callbacks: SidecarCallbacks
  ): Promise<void> {

    // Check Tauri desktop bridge
    const t = getTauri();
    if (t?.invoke && t?.listen) {
      const invoke = t.invoke;
      const listen = t.listen;
      try {
        let unlistenProgress: (() => void) | undefined;
        let unlistenCheckpoint: (() => void) | undefined;
        let unlistenSuccess: (() => void) | undefined;
        let unlistenError: (() => void) | undefined;
        let unlistenCancelled: (() => void) | undefined;

        const cleanup = () => {
          if (unlistenProgress) unlistenProgress();
          if (unlistenCheckpoint) unlistenCheckpoint();
          if (unlistenSuccess) unlistenSuccess();
          if (unlistenError) unlistenError();
          if (unlistenCancelled) unlistenCancelled();
        };

        unlistenProgress = await listen('sidecar-progress', (event: any) => {
          const payload = event.payload;
          callbacks.onProgress({
            currentPage: payload.current_page || 0,
            totalPages: payload.total_pages || 1,
            stage: payload.stage || 'converting',
            percent: payload.percent || 0,
            elapsedSeconds: payload.elapsed_seconds || 0,
          });
        });

        unlistenCheckpoint = await listen('sidecar-checkpoint', (event: any) => {
          if (callbacks.onCheckpoint) {
            callbacks.onCheckpoint(event.payload.page_number, event.payload.page_number * 3);
          }
        });

        unlistenSuccess = await listen('sidecar-success', (event: any) => {
          cleanup();
          const p = event.payload;

          let docIR: DocumentIR;
          if (p.document_ir && p.document_ir.blocks) {
            const rawBlocks = p.document_ir.blocks || [];
            const mappedBlocks: DocumentBlock[] = rawBlocks.map((b: any, idx: number) => {
              const backendType = b.type || b.block_type || 'paragraph';
              const blockType = BACKEND_BLOCK_TYPE_MAP[backendType] || 'paragraph';
              let tableData: string[][] | undefined = undefined;
              if (b.table_structure && b.table_structure.rows) {
                tableData = b.table_structure.rows.map((row: any[]) =>
                  row.map((cell: any) => (typeof cell === 'string' ? cell : cell.text || ''))
                );
              }
              const asset = b.image_asset
                ? {
                    asset_id: b.image_asset.asset_id,
                    file_path: b.image_asset.file_path,
                    data_url: b.image_asset.data_url,
                    mime_type: b.image_asset.mime_type,
                    width: b.image_asset.width,
                    height: b.image_asset.height,
                    alt_text: b.image_asset.alt_text,
                  }
                : undefined;
              return {
                id: b.id || `b-${idx + 1}`,
                block_type: blockType,
                text: b.text ?? '',
                source_page: b.source_page,
                heading_level: b.level ?? b.heading_level ?? 1,
                table_data: tableData || b.table_data,
                caption: b.caption || b.table_structure?.caption,
                image_asset: asset,
                warnings: b.warnings || [],
                reading_order_index: b.reading_order_index,
                confidence: b.confidence,
                list_marker: b.list_marker ?? null,
                indent_level: b.indent_level ?? 0,
                role: b.role ?? null,
                styles: Array.isArray(b.styles) ? b.styles : [],
                language: b.language || undefined,
                text_direction: b.text_direction === 'rtl' || b.text_direction === 'ltr' ? b.text_direction : undefined,
              };
            });

            docIR = {
              schema_version: p.document_ir.schema_version || '1.0.0',
              source_file: filePath,
              source_mime: 'application/pdf',
              page_count: p.page_count || p.document_ir.metadata?.page_count || 1,
              blocks: mappedBlocks,
              pages: (p.document_ir.pages || []).map((page: any) => ({
                page_number: page.page_number,
                printed_page: page.details?.printed_page ? String(page.details.printed_page) : undefined,
              })),
              warnings: p.warnings || p.document_ir.warnings || [],
            };
          } else {
            callbacks.onError({ code: 'CONVERSION_FAILED' });
            return;
          }

          const reviewItems: ReviewItem[] = (p.review_items || []).map((r: any, idx: number) => ({
            id: `rev-${idx + 1}`,
            source_page: r.page_number,
            block_id: r.block_id || undefined,
            reason: r.reason || 'Flagged for optical review',
            original_snippet: '',
            original_preview: p.review_previews?.[r.page_number],
            converted_text: r.converted_text || '',
            status: 'pending' as const,
          }));

          callbacks.onSuccess({
            outputPath: p.output_path,
            documentIR: docIR,
            reviewItems,
          });
        });

        unlistenError = await listen('sidecar-error', (event: any) => {
          cleanup();
          callbacks.onError(engineError(event.payload, 'CONVERSION_FAILED'));
        });

        unlistenCancelled = await listen('sidecar-cancelled', () => {
          cleanup();
          callbacks.onCancelled();
        });

        await invoke('start_conversion', { filePath, settings });
        return;
      } catch (err: any) {
        console.error('Tauri conversion invoke failed:', err);
        callbacks.onError(bridgeError(err, 'CONVERSION_FAILED'));
        return;
      }
    }

    callbacks.onError({ code: 'DESKTOP_ONLY' });
  }

  /**
   * Re-render the already-converted document without re-parsing it (OUT-002, OUT-010).
   *
   * Returns true when the desktop bridge handled the request (including reporting its own
   * error), and false when the caller should fall back to a full conversion — either because
   * Tauri is unavailable or because the engine no longer holds the built document.
   */
  public async exportFromIR(
    filePath: string,
    settings: ConversionSettings,
    callbacks: {
      onError: (error: EngineError) => void;
      onSuccess: (result: { outputPath: string }) => void;
    }
  ): Promise<boolean> {
    const t = getTauri();
    if (!t?.invoke || !t?.listen) {
      return false;
    }
    const invoke = t.invoke;
    const listen = t.listen;

    let unlistenSuccess: (() => void) | undefined;
    let unlistenError: (() => void) | undefined;
    const cleanup = () => {
      if (unlistenSuccess) unlistenSuccess();
      if (unlistenError) unlistenError();
    };

    try {
      unlistenSuccess = await listen('sidecar-success', (event: any) => {
        cleanup();
        callbacks.onSuccess({ outputPath: event.payload.output_path });
      });
      unlistenError = await listen('sidecar-error', (event: any) => {
        cleanup();
        // No cached document in the engine: let the caller do a full conversion instead.
        callbacks.onError(engineError(event.payload, 'EXPORT_FAILED'));
      });

      await invoke('export_from_ir', { filePath, settings });
      return true;
    } catch (err: any) {
      cleanup();
      callbacks.onError(bridgeError(err, 'EXPORT_FAILED'));
      return true;
    }
  }

  public cancelConversion(): void {
    const win = typeof window !== 'undefined' ? (window as unknown as Record<string, any>) : undefined;
    if (win?.__TAURI__?.core?.invoke) {
      win.__TAURI__.core.invoke('cancel_conversion').catch(console.error);
    }
  }

  public async retryPage(
    page: number,
    maxAccuracy: boolean
  ): Promise<{ text: string; reason?: string; confidence?: number } | null> {
    const win = typeof window !== 'undefined' ? (window as unknown as Record<string, any>) : undefined;
    if (!win?.__TAURI__?.core?.invoke) {
      return null;
    }
    try {
      const res = await win.__TAURI__.core.invoke('retry_page', {
        jobId: 'active',
        pageNumber: page,
        maxAccuracy,
      });
      const flagged = (res && res.flagged_pages) || [];
      const match =
        flagged.find((f: any) => f.page_number === page) || flagged[0];
      if (match) {
        return {
          text: match.converted_text || '',
          reason: match.reason,
          confidence: match.confidence,
        };
      }
    } catch (e) {
      console.error('Tauri retry_page failed:', e);
    }
    return null;
  }
}

export const sidecar = new SidecarClient();
