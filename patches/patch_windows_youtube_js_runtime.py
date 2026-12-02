from __future__ import annotations

import sys
from pathlib import Path


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(
            f"Patch {label!r} expected exactly one match, found {count}. No changes written."
        )
    return text.replace(old, new, 1)


YOUTUBE_JS_RUNTIME_HELPERS = r'''

def _is_youtube_url(url: str) -> bool:
    """Return True for YouTube watch, short, music, and embed URLs."""
    from urllib.parse import urlparse

    host = (urlparse((url or "").strip()).hostname or "").lower()
    return (
        host == "youtu.be"
        or host == "youtube.com"
        or host.endswith(".youtube.com")
        or host == "youtube-nocookie.com"
        or host.endswith(".youtube-nocookie.com")
    )


def _deno_version_is_supported(binary_path) -> bool:
    """Deno 2.3.0+ is required by yt-dlp's current YouTube EJS runtime."""
    import re
    import subprocess

    try:
        completed = subprocess.run(
            [str(binary_path), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            return False
        match = re.search(r"(?m)^deno\s+(\d+)\.(\d+)\.(\d+)", completed.stdout or "")
        if not match:
            return False
        version = tuple(int(part) for part in match.groups())
        return version >= (2, 3, 0)
    except Exception:
        return False


def _ensure_youtube_js_runtime() -> str:
    """Find or securely install the official Deno runtime for Windows x64."""
    import hashlib
    import json
    import os
    import platform
    import shutil
    import subprocess
    import tempfile
    import time
    import urllib.request
    import zipfile

    local_app_data = Path(os.environ.get(
        "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
    ))
    engine_root = local_app_data / "Referensi Downloader" / "engines"
    engine_root.mkdir(parents=True, exist_ok=True)
    binary_path = engine_root / "deno.exe"
    state_path = engine_root / "deno.json"

    if platform.system() != "Windows":
        raise RuntimeError("Automatic Deno setup for YouTube is currently supported by the Windows build only.")
    if platform.machine().lower() not in {"amd64", "x86_64"}:
        raise RuntimeError("Automatic Deno setup requires Windows x64.")

    # A compatible system installation can be reused. Otherwise install a
    # private copy because GUI-launched apps may have a restricted PATH.
    located = shutil.which("deno.exe") or shutil.which("deno")
    if located and Path(located).is_file() and _deno_version_is_supported(located):
        return str(Path(located))

    now = time.time()
    cached_state = {}
    try:
        cached_state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        pass

    cached_binary_is_usable = (
        binary_path.is_file() and _deno_version_is_supported(binary_path)
    )
    checked_at = cached_state.get("checked_at", 0)
    if (
        cached_binary_is_usable
        and isinstance(checked_at, (int, float))
        and 0 <= now - checked_at < 7 * 24 * 60 * 60
    ):
        return str(binary_path)

    try:
        api_request = urllib.request.Request(
            "https://api.github.com/repos/denoland/deno/releases/latest",
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "ReferensiDownloader-YouTube-EJS-Windows",
            },
        )
        with urllib.request.urlopen(api_request, timeout=20) as response:
            release = json.loads(response.read().decode("utf-8"))

        asset_name = "deno-x86_64-pc-windows-msvc.zip"
        asset = next(
            (
                entry for entry in (release.get("assets") or [])
                if entry.get("name") == asset_name
            ),
            None,
        )
        if not asset:
            raise RuntimeError(f"Official Deno release does not contain {asset_name}.")

        download_url = str(asset.get("browser_download_url") or "")
        digest = str(asset.get("digest") or "")
        tag = str(release.get("tag_name") or "")
        if (
            not download_url.startswith("https://github.com/denoland/deno/releases/download/")
            or not tag
        ):
            raise RuntimeError("Official Deno release metadata is invalid.")
        if not digest.startswith("sha256:"):
            raise RuntimeError("Deno release does not provide a SHA-256 digest.")

        download_request = urllib.request.Request(
            download_url,
            headers={"User-Agent": "ReferensiDownloader-YouTube-EJS-Windows"},
        )
        with urllib.request.urlopen(download_request, timeout=90) as response:
            archive_bytes = response.read(100 * 1024 * 1024 + 1)
        if not archive_bytes or len(archive_bytes) > 100 * 1024 * 1024:
            raise RuntimeError("Deno ZIP package size is invalid.")

        actual_digest = hashlib.sha256(archive_bytes).hexdigest()
        expected_digest = digest.partition(":")[2].lower()
        if actual_digest != expected_digest:
            raise RuntimeError("Deno ZIP SHA-256 verification failed.")

        archive_fd, archive_name = tempfile.mkstemp(
            prefix=".deno-download-", suffix=".zip", dir=str(engine_root)
        )
        binary_fd = None
        temporary_binary = None
        try:
            with os.fdopen(archive_fd, "wb") as archive_file:
                archive_file.write(archive_bytes)

            with zipfile.ZipFile(archive_name, "r") as archive:
                candidates = [
                    info for info in archive.infolist()
                    if not info.is_dir() and Path(info.filename).name.lower() == "deno.exe"
                ]
                if len(candidates) != 1:
                    raise RuntimeError("Official Deno ZIP does not contain one valid deno.exe.")

                binary_fd, temporary_binary = tempfile.mkstemp(
                    prefix=".deno-runtime-", suffix=".exe", dir=str(engine_root)
                )
                with os.fdopen(binary_fd, "wb") as target:
                    binary_fd = None
                    with archive.open(candidates[0], "r") as source:
                        shutil.copyfileobj(source, target)

            # Close the temporary file before launching or atomically replacing it;
            # this is required on Windows where open files cannot be replaced.
            if not _deno_version_is_supported(temporary_binary):
                raise RuntimeError("Downloaded deno.exe failed to run or its version is too old.")

            os.replace(temporary_binary, binary_path)
            temporary_binary = None
        finally:
            try:
                if os.path.exists(archive_name):
                    os.unlink(archive_name)
            except OSError:
                pass
            if binary_fd is not None:
                try:
                    os.close(binary_fd)
                except OSError:
                    pass
            if temporary_binary:
                try:
                    os.unlink(temporary_binary)
                except OSError:
                    pass

        state_tmp = state_path.with_suffix(".json.tmp")
        state_tmp.write_text(
            json.dumps({
                "tag": tag,
                "checked_at": now,
                "sha256": actual_digest,
                "asset": asset_name,
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(state_tmp, state_path)
        return str(binary_path)

    except Exception as exc:
        # Keep a previously verified runtime usable if GitHub is temporarily down.
        if cached_binary_is_usable:
            try:
                state_path.write_text(
                    json.dumps({
                        **cached_state,
                        "checked_at": now,
                        "update_error": str(exc)[:240],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
            except Exception:
                pass
            return str(binary_path)

        raise RuntimeError(
            "YouTube needs the Deno JavaScript runtime to access its available formats. "
            "Referensi Downloader could not install Deno automatically from the official release. "
            f"Details: {type(exc).__name__}: {exc}"
        ) from exc


'''


def patch_core(source_root: Path) -> None:
    path = source_root / "core.py"
    text = path.read_text(encoding="utf-8")

    anchor = '''def _download_once(
    url: str,
    output_dir: str,
    height: int | None,
    container: str,
    audio_only: bool,
    progress_cb: Callable[[dict[str, Any]], None] | None,
'''
    text = replace_once(
        text, anchor, YOUTUBE_JS_RUNTIME_HELPERS + anchor,
        "insert Windows YouTube JavaScript runtime helpers",
    )

    options_anchor = '''    opts.update(_youtube_engine_options(url, player_clients))
    opts.update(_cookie_options(cookie_browser))
'''
    options_replacement = '''    opts.update(_youtube_engine_options(url, player_clients))
    if _is_youtube_url(url):
        # Supply the verified Deno executable to yt-dlp's YouTube EJS solver.
        deno_path = _ensure_youtube_js_runtime()
        opts["js_runtimes"] = {"deno": {"path": deno_path}}
    opts.update(_cookie_options(cookie_browser))
'''
    count = text.count(options_anchor)
    if count < 1:
        raise RuntimeError(
            "Patch 'pass Deno runtime to yt-dlp' found no download option builders."
        )
    text = text.replace(options_anchor, options_replacement)

    compile(text, str(path), "exec")
    path.write_text(text, encoding="utf-8")
    print(f"Windows YouTube Deno runtime patch applied to {count} yt-dlp download/retry paths.")
    print("core.py syntax check passed.")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_windows_youtube_js_runtime.py SOURCE_ROOT")
    source_root = Path(sys.argv[1]).resolve()
    core_path = source_root / "core.py"
    if not core_path.is_file():
        raise FileNotFoundError(f"core.py not found: {core_path}")
    patch_core(source_root)


if __name__ == "__main__":
    main()
