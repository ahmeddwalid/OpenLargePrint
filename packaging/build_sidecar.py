#!/usr/bin/env python3
"""Packaging script to compile the Python engine into a standalone Tauri sidecar (PKG-001, PKG-002).

This ensures the end user never needs to install Python, configure environments,
or run terminal commands. The resulting binary is placed in `src-tauri/binaries/`
following Tauri 2 external-binary naming conventions:
`openlargeprint-sidecar-<target-triple>[.exe]`
"""

import os
from sidecar_freshness import record_build, fingerprint
import importlib.util
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def get_target_triple() -> str:
    """Detect current target triple for Tauri sidecar naming."""
    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "linux":
        if machine in ("x86_64", "amd64"):
            return "x86_64-unknown-linux-gnu"
        elif machine in ("aarch64", "arm64"):
            return "aarch64-unknown-linux-gnu"
    elif system == "darwin":
        if machine in ("arm64", "aarch64"):
            return "aarch64-apple-darwin"
        else:
            return "x86_64-apple-darwin"
    elif system == "windows":
        return "x86_64-pc-windows-msvc"

    return f"{machine}-unknown-{system}"


def require_models(repo_root: Path) -> None:
    """The installer carries every pinned model; a build without them must not ship (PKG-002)."""
    sys.path.insert(0, str(repo_root / "src"))
    from openlargeprint.models.manager import ModelManager
    from openlargeprint.models.manifest import PINNED_MODELS

    manager = ModelManager()
    missing = []
    for key in PINNED_MODELS.models:
        try:
            manager.get_model_path(key, verify=True)
        except Exception as error:
            missing.append(f"{key} ({type(error).__name__})")
    if missing:
        raise RuntimeError("Models missing or damaged: " + ", ".join(missing)
                           + ". Run: python scripts/fetch_models.py")


def build_sidecar() -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    require_models(repo_root)
    source_fingerprint = fingerprint(repo_root)
    dist_dir = repo_root / "packaging" / "dist"
    tauri_bin_dir = repo_root / "src-tauri" / "binaries"
    tauri_bin_dir.mkdir(parents=True, exist_ok=True)

    target_triple = get_target_triple()
    ext = ".exe" if platform.system() == "Windows" else ""
    target_filename = f"openlargeprint-sidecar-{target_triple}{ext}"
    final_binary_path = tauri_bin_dir / target_filename

    entrypoint = repo_root / "src" / "openlargeprint" / "cli.py"

    print(f"Building standalone sidecar for target: {target_triple}")
    print(f"Entrypoint: {entrypoint}")
    print(f"Destination: {final_binary_path}")

    onedir_mode = "--onedir" in sys.argv
    bundle_flag = "--onedir" if onedir_mode else "--onefile"

    # Ensure Windows System32 is first on PATH so PyInstaller never picks 3rd-party DLLs (e.g. Java JDK)
    if platform.system() == "Windows":
        sys32 = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32")
        os.environ["PATH"] = sys32 + os.pathsep + os.environ.get("PATH", "")

    spec_file = repo_root / "packaging" / f"openlargeprint-sidecar-{target_triple}.spec"
    if spec_file.exists() and "--reuse-spec" in sys.argv:
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(repo_root / "packaging" / "build"),
            str(spec_file),
        ]
    else:
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "--noupx",
            bundle_flag,
            "--name",
            f"openlargeprint-sidecar-{target_triple}",
            "--distpath",
            str(dist_dir),
            "--workpath",
            str(repo_root / "packaging" / "build"),
            "--specpath",
            str(repo_root / "packaging"),
            # Collect required native and data assets
            "--collect-all",
            "pypdfium2",
            "--collect-all",
            "pikepdf",
            "--collect-all",
            "onnxruntime",
            "--collect-all",
            "openlargeprint",
            "--collect-all",
            "docx",
            "--collect-all",
            "pptx",
            "--collect-all",
            "arabic_reshaper",
            # RapidOCR imports bidi only when it reads Arabic, so PyInstaller cannot see it.
            "--collect-all",
            "bidi",
            "--collect-data",
            "reportlab",
            # Exclude unused heavy scientific, dev, and GUI modules to optimize bundle size
            "--exclude-module",
            "torch",
            "--exclude-module",
            "torchvision",
            "--exclude-module",
            "matplotlib",
            "--exclude-module",
            "scipy",
            "--exclude-module",
            "pandas",
            "--exclude-module",
            "IPython",
            "--exclude-module",
            "tkinter",
            "--exclude-module",
            "PyQt5",
            "--exclude-module",
            "PyQt6",
            "--exclude-module",
            "pytest",
            "--exclude-module",
            "unittest",
            "--exclude-module",
            "setuptools",
            "--exclude-module",
            "pip",
            str(entrypoint),
        ]

    try:
        if not (spec_file.exists() and "--reuse-spec" in sys.argv):
            cmd[-1:-1] = ["--additional-hooks-dir", str(repo_root / "packaging" / "hooks"),
                          "--hidden-import", "rapidocr", "--hidden-import", "rapid_layout"]
        # Check if PyInstaller is installed
        if importlib.util.find_spec("PyInstaller") is None:
            raise ImportError("PyInstaller is unavailable")
        subprocess.run(cmd, check=True)
        if onedir_mode:
            built_dir = dist_dir / f"openlargeprint-sidecar-{target_triple}"
            built_binary = built_dir / f"openlargeprint-sidecar-{target_triple}{ext}"
            if not built_binary.exists():
                built_binary = built_dir / f"openlargeprint-sidecar{ext}"
            if not built_binary.is_file():
                raise RuntimeError("The sidecar build did not produce its expected executable.")
            engine_dest = tauri_bin_dir / "engine"
            if not engine_dest.resolve().is_relative_to(tauri_bin_dir.resolve()):
                raise RuntimeError("Engine build directory escapes the binaries directory.")
            if engine_dest.exists():
                shutil.rmtree(engine_dest)
            shutil.copytree(built_dir, engine_dest)
            # The canonical externalBin must run by itself during development and
            # packaging health checks, with native libraries beside the executable.
            runtime_dest = tauri_bin_dir / "_internal"
            if not runtime_dest.resolve().is_relative_to(tauri_bin_dir.resolve()):
                raise RuntimeError("Runtime build directory escapes the binaries directory.")
            if runtime_dest.exists():
                shutil.rmtree(runtime_dest)
            shutil.copytree(engine_dest / "_internal", runtime_dest)
            if built_binary.exists():
                shutil.copy2(built_binary, final_binary_path)
            print(f"Successfully packaged onedir engine to: {engine_dest} and binary to {final_binary_path}")
            if fingerprint(repo_root) != source_fingerprint:
                raise RuntimeError("Processing sources changed during the build; rebuild the sidecar.")
            record_build(repo_root, final_binary_path)
            return final_binary_path
        else:
            built_binary = dist_dir / f"openlargeprint-sidecar-{target_triple}{ext}"
            if not built_binary.is_file():
                raise RuntimeError("The sidecar build did not produce its expected executable.")
            shutil.copy2(built_binary, final_binary_path)
            print(f"Successfully packaged and copied sidecar to: {final_binary_path}")
            if fingerprint(repo_root) != source_fingerprint:
                raise RuntimeError("Processing sources changed during the build; rebuild the sidecar.")
            record_build(repo_root, final_binary_path)
            return final_binary_path
    except ImportError as error:
        raise RuntimeError("PyInstaller is required to build a standalone release sidecar. Run uv sync --dev first.") from error
    raise RuntimeError("The sidecar build did not produce its expected executable.")


if __name__ == "__main__":
    build_sidecar()
