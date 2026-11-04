from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: test_windows_download_cookiefile.py SOURCE_ROOT")

    root = Path(sys.argv[1]).resolve()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(root))

    import core

    # The patched yt-dlp cookie adapter must turn the selected local file into
    # cookiefile=..., never cookiesfrombrowser=Edge/Chrome.
    with tempfile.TemporaryDirectory(prefix="referensi-download-cookies-") as temporary:
        cookie_path = Path(temporary) / "cookies.txt"
        cookie_path.write_text(
            "# Netscape HTTP Cookie File\n.facebook.com\tTRUE\t/\tTRUE\t2147483647\tc_user\tlocal-test-cookie\n",
            encoding="utf-8",
        )
        options = core._cookie_options("cookiesfile:" + str(cookie_path))
        assert options == {"cookiefile": str(cookie_path)}, options
        assert "cookiesfrombrowser" not in options

    app_source = (root / "app.py").read_text(encoding="utf-8")

    # The main-window worker call now passes the imported file path.
    assert "cookie_file=self.cookie_file_path or None" in app_source

    # DownloadWorker accepts the path and overrides its selected Edge/Chrome
    # browser only when a valid local file was imported.
    assert "time_range=None, download_all=False, cookie_file=None" in app_source
    assert 'self.cookie_browser = "cookiesfile:" + str(cookie_file_path)' in app_source
    assert 'if not cookie_file_path.is_file():' in app_source

    # Existing browser login remains available when no local file is selected.
    assert "if cookie_file:" in app_source
    assert "self.download_all = bool(download_all)" in app_source

    print("WINDOWS_DOWNLOAD_COOKIEFILE_OPTIONS_TEST=PASS")
    print("WINDOWS_DOWNLOAD_WORKER_COOKIEFILE_WIRING_TEST=PASS")
    print("WINDOWS_DOWNLOAD_COOKIEFILE_VALIDATION_TEST=PASS")
    print("WINDOWS_BROWSER_COOKIE_FALLBACK_PRESERVED_TEST=PASS")


if __name__ == "__main__":
    main()
