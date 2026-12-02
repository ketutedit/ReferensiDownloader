from __future__ import annotations

import hashlib
import io
import json
import os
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
    if len(__import__("sys").argv) != 2:
        raise SystemExit("Usage: test_youtube_js_runtime.py SOURCE_ROOT")

    root = Path(__import__("sys").argv[1]).resolve()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    __import__("sys").path.insert(0, str(root))

    import core

    assert core._is_youtube_url("https://www.youtube.com/watch?v=CJ6sxxiXlvE")
    assert core._is_youtube_url("https://youtu.be/CJ6sxxiXlvE")
    assert core._is_youtube_url("https://music.youtube.com/watch?v=CJ6sxxiXlvE")
    assert not core._is_youtube_url("https://www.facebook.com/reel/123456")
    assert not core._is_youtube_url("https://www.instagram.com/p/ABC123/")

    # Verify that the actual option builder passes the Deno binary path to yt-dlp.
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
    core._ensure_youtube_js_runtime = lambda: "/test/runtime/deno"
    try:
        with tempfile.TemporaryDirectory(prefix="rd-youtube-runtime-options-") as temp:
            core._download_once(
                "https://www.youtube.com/watch?v=CJ6sxxiXlvE",
                temp,
                None,
                "mp4",
                False,
                None,
                time_range=(2410.0, 2555.0),
            )
    finally:
        core.yt_dlp.YoutubeDL = original_ydl
        core._ensure_youtube_js_runtime = original_ensure

    assert captured.get("js_runtimes") == {
        "deno": {"path": "/test/runtime/deno"}
    }, captured.get("js_runtimes")
    assert "download_ranges" in captured
    assert captured.get("force_keyframes_at_cuts") is True
    assert captured["urls"] == ["https://www.youtube.com/watch?v=CJ6sxxiXlvE"]

    # Exercise the official-release installer without network access:
    # mock GitHub's latest-release metadata and a ZIP containing a tiny Deno stub.
    with tempfile.TemporaryDirectory(prefix="rd-youtube-deno-install-") as temp_home:
        home = Path(temp_home)
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "deno",
                "#!/bin/sh\nprintf 'deno 2.9.8 (stable, release, aarch64-apple-darwin)\\n'\n",
            )
        zip_bytes = zip_buffer.getvalue()
        digest = hashlib.sha256(zip_bytes).hexdigest()
        release_payload = {
            "tag_name": "v2.9.8",
            "assets": [{
                "name": "deno-aarch64-apple-darwin.zip",
                "browser_download_url": (
                    "https://github.com/denoland/deno/releases/download/"
                    "v2.9.8/deno-aarch64-apple-darwin.zip"
                ),
                "digest": "sha256:" + digest,
            }],
        }

        with (
            patch("pathlib.Path.home", return_value=home),
            patch("platform.system", return_value="Darwin"),
            patch("platform.machine", return_value="arm64"),
            patch("shutil.which", return_value=None),
            patch(
                "urllib.request.urlopen",
                side_effect=[
                    FakeResponse(json.dumps(release_payload).encode("utf-8")),
                    FakeResponse(zip_bytes),
                ],
            ) as urlopen,
        ):
            installed_path = Path(core._ensure_youtube_js_runtime())
            assert installed_path.is_file()
            assert os.access(installed_path, os.X_OK)
            assert core._deno_version_is_supported(installed_path)
            state_path = installed_path.with_name("deno.json")
            state = json.loads(state_path.read_text(encoding="utf-8"))
            assert state["tag"] == "v2.9.8"
            assert state["sha256"] == digest
            assert urlopen.call_count == 2

            # The seven-day cache must avoid another API request/download.
            with patch("urllib.request.urlopen", side_effect=AssertionError("cache missed")) as second_open:
                cached = core._ensure_youtube_js_runtime()
                assert cached == str(installed_path)
                second_open.assert_not_called()

    app_core = (root / "core.py").read_text(encoding="utf-8")
    assert 'opts["js_runtimes"] = {"deno": {"path": deno_path}}' in app_core
    assert "yt-dlp needs a JavaScript runtime" in app_core

    print("YOUTUBE_RUNTIME_URL_ROUTING_TEST=PASS")
    print("YOUTUBE_DENO_OPTION_PROPAGATION_TEST=PASS")
    print("YOUTUBE_DENO_VERIFIED_INSTALL_TEST=PASS")
    print("YOUTUBE_DENO_CACHE_TEST=PASS")


if __name__ == "__main__":
    main()
