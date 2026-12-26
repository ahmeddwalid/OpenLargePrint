"""The desktop window lets the reader enlarge the app's own screens (A11Y-002, SEC-005)."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src-tauri"


def test_window_zooms_with_ctrl_plus_and_minus():
    config = json.loads((ROOT / "tauri.conf.json").read_text(encoding="utf-8"))
    assert config["app"]["windows"][0]["zoomHotkeysEnabled"] is True


def test_only_zoom_is_added_to_the_default_permissions():
    capability = json.loads((ROOT / "capabilities" / "default.json").read_text(encoding="utf-8"))
    # Ctrl +/- on Linux and the Interface size setting both need set-webview-zoom.
    assert capability["permissions"] == ["core:default", "core:webview:allow-set-webview-zoom"]
