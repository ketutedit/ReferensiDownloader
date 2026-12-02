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
    """Find or securely install Deno for yt-dlp's YouTube JavaScript challenge solver.

    The official yt-dlp Python package includes the EJS challenge scripts through
    its [default] extra. Deno is a separate runtime and is not assumed to exist
    on a user's machine or in a GUI application's PATH.
    """
    import hashlib
    import json
    import os
    import platform
    import shutil
    import tempfile
    import time
    import urllib.request
    import zipfile

    # Reuse the app's existing per-user engines location. No files are placed
    # inside the signed .app bundle, and no cookie/session data is touched.
    engine_root = (
        Path.home()
        / "Library"
        / "Application Support"
        / "Referensi Downloader"
        / "engines"
    )
    engine_root.mkdir(parents=True, exist_ok=True)
    binary_path = engine_root / "deno"
    state_path = engine_root / "deno.json"

    system_name = platform.system()
    machine = platform.machine().lower()
    if system_name != "Darwin":
        raise RuntimeError("Automatic Deno setup for YouTube is currently supported by the macOS build only.")

    if machine in {"arm64", "aarch64"}:
        asset_name = "deno-aarch64-apple-darwin.zip"
    elif machine in {"x86_64", "amd64"}:
        asset_name = "deno-x86_64-apple-darwin.zip"
    else:
        raise RuntimeError(f"Arsitektur Mac tidak didukung untuk Deno: {machine}")

    # First use a compatible system Deno if one is already installed.
    # Finder-launched apps can have a reduced PATH, so check common Homebrew paths.
    system_candidates = []
    located = shutil.which("deno")
    if located:
        system_candidates.append(Path(located))
    system_candidates.extend([
        Path("/opt/homebrew/bin/deno"),
        Path("/usr/local/bin/deno"),
    ])
    seen = set()
    for candidate in system_candidates:
        candidate_text = str(candidate)
        if candidate_text in seen:
            continue
        seen.add(candidate_text)
        if candidate.is_file() and _deno_version_is_supported(candidate):
            return candidate_text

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
                "User-Agent": "ReferensiDownloader-YouTube-EJS",
            },
        )
        with urllib.request.urlopen(api_request, timeout=20) as response:
            release = json.loads(response.read().decode("utf-8"))

        asset = next(
            (
                entry for entry in (release.get("assets") or [])
                if entry.get("name") == asset_name
            ),
            None,
        )
        if not asset:
            raise RuntimeError(f"Rilis Deno resmi tidak menyediakan {asset_name}.")

        download_url = str(asset.get("browser_download_url") or "")
        digest = str(asset.get("digest") or "")
        tag = str(release.get("tag_name") or "")
        if (
            not download_url.startswith("https://github.com/denoland/deno/releases/download/")
            or not tag
        ):
            raise RuntimeError("Metadata rilis Deno resmi tidak valid.")
        if not digest.startswith("sha256:"):
            raise RuntimeError("Rilis Deno tidak menyediakan SHA-256 untuk verifikasi binary.")

        download_request = urllib.request.Request(
            download_url,
            headers={"User-Agent": "ReferensiDownloader-YouTube-EJS"},
        )
        with urllib.request.urlopen(download_request, timeout=90) as response:
            archive_bytes = response.read(100 * 1024 * 1024 + 1)
        if not archive_bytes or len(archive_bytes) > 100 * 1024 * 1024:
            raise RuntimeError("Ukuran paket Deno tidak valid.")

        actual_digest = hashlib.sha256(archive_bytes).hexdigest()
        expected_digest = digest.partition(":")[2].lower()
        if actual_digest != expected_digest:
            raise RuntimeError("Verifikasi SHA-256 paket Deno gagal.")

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
                    if not info.is_dir() and Path(info.filename).name == "deno"
                ]
                if len(candidates) != 1:
                    raise RuntimeError("Paket Deno resmi tidak berisi satu executable deno yang valid.")

                binary_fd, temporary_binary = tempfile.mkstemp(
                    prefix=".deno-runtime-", dir=str(engine_root)
                )
                with os.fdopen(binary_fd, "wb") as target:
                    binary_fd = None
                    with archive.open(candidates[0], "r") as source:
                        shutil.copyfileobj(source, target)

            os.chmod(temporary_binary, 0o755)
            if not _deno_version_is_supported(temporary_binary):
                raise RuntimeError("Executable Deno terunduh tetapi gagal dijalankan atau versinya terlalu lama.")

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
        # Keep a previously verified runtime usable during a GitHub outage.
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
            "YouTube membutuhkan JavaScript runtime Deno untuk membuka format video. "
            "Aplikasi gagal menyiapkan Deno otomatis dari rilis resmi. "
            f"Detail: {type(exc).__name__}: {exc}"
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
        text,
        anchor,
        YOUTUBE_JS_RUNTIME_HELPERS + anchor,
        "insert YouTube JavaScript runtime helpers",
    )

    text = replace_once(
        text,
        '''    opts.update(_youtube_engine_options(url, player_clients))
    opts.update(_cookie_options(cookie_browser))
''',
        '''    opts.update(_youtube_engine_options(url, player_clients))
    if _is_youtube_url(url):
        # yt-dlp needs a JavaScript runtime to solve YouTube player challenges.
        # Use a verified, per-user Deno binary instead of relying on GUI PATH.
        deno_path = _ensure_youtube_js_runtime()
        opts["js_runtimes"] = {"deno": {"path": deno_path}}
    opts.update(_cookie_options(cookie_browser))
''',
        "pass verified Deno runtime to yt-dlp for YouTube downloads",
    )

    compile(text, str(path), "exec")
    path.write_text(text, encoding="utf-8")
    print("YouTube Deno runtime patch applied; core.py syntax check passed.")
    print("YouTube downloads now use a verified Deno runtime; other sites are unchanged.")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_youtube_js_runtime.py SOURCE_ROOT")
    source_root = Path(sys.argv[1]).resolve()
    core_path = source_root / "core.py"
    if not core_path.is_file():
        raise FileNotFoundError(f"core.py not found: {core_path}")
    patch_core(source_root)


if __name__ == "__main__":
    main()
