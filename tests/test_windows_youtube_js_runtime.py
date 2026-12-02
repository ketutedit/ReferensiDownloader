from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
        return False


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: test_windows_youtube_js_runtime.py SOURCE_ROOT")

    root = Path(sys.argv[1]).resolve()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(root))

    import core

    assert core._is_youtube_url("https://www.youtube.com/watch?v=CJ6sxxiXlvE")
    assert core._is_youtube_url("https://youtu.be/CJ6sxxiXlvE")
    assert core._is_youtube_url("https://music.youtube.com/watch?v=CJ6sxxiXlvE")
    assert not core._is_youtube_url("https://www.facebook.com/reel/123456")
    assert not core._is_youtube_url("https://www.instagram.com/p/ABC123/")

    # Verify the actual yt-dlp option builder passes a Windows Deno path.
    captured: dict = {}

    class FakeYDL:
        def __init__(self, opts):
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def download(self, urls):
            captured["urls"] = list(urls)
            return 0

    original_ydl = core.yt_dlp.YoutubeDL
    original_ensure = core._ensure_youtube_js_runtime
    core.yt_dlp.YoutubeDL = FakeYDL
    core._ensure_youtube_js_runtime = lambda: (
        r"C:\Users\demo\AppData\Local\Referensi Downloader\engines\deno.exe"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="rd-youtube-runtime-options-") as temp:
            core._download_once(
                "https://www.youtube.com/watch?v=CJ6sxxiXlvE",
                temp,
                None,
                "mp4",
                False,
                None,
            )
    finally:
        core.yt_dlp.YoutubeDL = original_ydl
        core._ensure_youtube_js_runtime = original_ensure

    expected_deno = r"C:\Users\demo\AppData\Local\Referensi Downloader\engines\deno.exe"
    assert captured.get("js_runtimes") == {"deno": {"path": expected_deno}}, captured.get("js_runtimes")
    assert captured["urls"] == ["https://www.youtube.com/watch?v=CJ6sxxiXlvE"]

    # A non-YouTube download must not trigger Deno setup.
    captured.clear()
    core.yt_dlp.YoutubeDL = FakeYDL
    core._ensure_youtube_js_runtime = lambda: (_ for _ in ()).throw(
        AssertionError("Deno setup should not run for non-YouTube URLs")
    )
    try:
        with tempfile.TemporaryDirectory(prefix="rd-nonyoutube-options-") as temp:
            core._download_once(
                "https://www.facebook.com/reel/123456",
                temp,
                None,
                "mp4",
                False,
                None,
            )
    finally:
        core.yt_dlp.YoutubeDL = original_ydl
        core._ensure_youtube_js_runtime = original_ensure
    assert "js_runtimes" not in captured

    # Simulate official GitHub release metadata and ZIP; no network is used.
    with tempfile.TemporaryDirectory(prefix="rd-windows-deno-install-") as temp:
        local_app_data = Path(temp)
        zip_buffer = io.BytesIO()
        fake_exe = b"FAKE-DENO-EXE-FOR-TEST"
        with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("deno.exe", fake_exe)
        zip_bytes = zip_buffer.getvalue()
        digest = hashlib.sha256(zip_bytes).hexdigest()
        release_payload = {
            "tag_name": "v2.9.8",
            "assets": [{
                "name": "deno-x86_64-pc-windows-msvc.zip",
                "browser_download_url": (
                    "https://github.com/denoland/deno/releases/download/"
                    "v2.9.8/deno-x86_64-pc-windows-msvc.zip"
                ),
                "digest": "sha256:" + digest,
            }],
        }
        fake_version = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout="deno 2.9.8 (stable, release, x86_64-pc-windows-msvc)\n",
            stderr="",
        )

        with (
            patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}),
            patch("platform.system", return_value="Windows"),
            patch("platform.machine", return_value="AMD64"),
            patch("shutil.which", return_value=None),
            patch("subprocess.run", return_value=fake_version) as run_version,
            patch(
                "urllib.request.urlopen",
                side_effect=[
                    FakeResponse(json.dumps(release_payload).encode("utf-8")),
                    FakeResponse(zip_bytes),
                ],
            ) as urlopen,
        ):
            installed_path = Path(core._ensure_youtube_js_runtime())
            assert installed_path.name.lower() == "deno.exe"
            assert installed_path.is_file()
            assert installed_path.read_bytes() == fake_exe
            assert core._deno_version_is_supported(installed_path)
            state_path = installed_path.with_name("deno.json")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            assert state["tag"] == "v2.9.8"
            assert state["sha256"] == digest
            assert state["asset"] == "deno-x86_64-pc-windows-msvc.zip"
            assert urlopen.call_count == 2

            with patch("urllib.request.urlopen", side_effect=AssertionError("cache missed")) as second_open:
                cached = core._ensure_youtube_js_runtime()
                assert cached == str(installed_path)
                second_open.assert_not_called()

    core_source = (root / "core.py").read_text(encoding="utf-8")
    assert 'opts["js_runtimes"] = {"deno": {"path": deno_path}}' in core_source
    assert core_source.count("deno_path = _ensure_youtube_js_runtime()") >= 2, (
        "Deno must be configured in both yt-dlp download/retry paths."
    )

    print("WINDOWS_YOUTUBE_RUNTIME_URL_ROUTING_TEST=PASS")
    print("WINDOWS_YOUTUBE_DENO_OPTION_PROPAGATION_TEST=PASS")
    print("WINDOWS_YOUTUBE_NON_YOUTUBE_ISOLATION_TEST=PASS")
    print("WINDOWS_YOUTUBE_DENO_VERIFIED_INSTALL_TEST=PASS")
    print("WINDOWS_YOUTUBE_DENO_CACHE_TEST=PASS")


if __name__ == "__main__":
    main()
