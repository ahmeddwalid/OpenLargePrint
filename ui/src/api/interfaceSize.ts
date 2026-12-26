/**
 * Interface size: how large the app's own screens are drawn (A11Y-002).
 *
 * The whole window is zoomed, the same as Ctrl + and Ctrl -, so every control,
 * label and gap grows together and nothing is clipped. The choice is kept on
 * this computer and applied when the app starts.
 */

export const INTERFACE_SIZES = [1, 1.25, 1.5, 1.75, 2] as const;
export type InterfaceSize = (typeof INTERFACE_SIZES)[number];

const KEY = 'openlargeprint_interface_size';

export function loadInterfaceSize(): InterfaceSize {
  const saved = Number(localStorage.getItem(KEY));
  return (INTERFACE_SIZES as readonly number[]).includes(saved) ? (saved as InterfaceSize) : 1;
}

export function saveInterfaceSize(size: InterfaceSize): void {
  try {
    localStorage.setItem(KEY, String(size));
  } catch {
    // Storage can be full or disabled; the size then resets on the next start.
  }
}

/** Zoom the window through the desktop shell, or the page itself outside it. */
export async function applyInterfaceSize(size: InterfaceSize): Promise<void> {
  const tauri = (window as unknown as Record<string, any>).__TAURI__;
  const webview = tauri?.webview?.getCurrentWebview?.();
  if (webview?.setZoom) {
    try {
      await webview.setZoom(size);
      return;
    } catch (err) {
      console.error('Could not set the interface size:', err);
    }
  }
  document.documentElement.style.setProperty('zoom', String(size));
}
