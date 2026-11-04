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


def patch_app(source_root: Path) -> None:
    path = source_root / "app.py"
    text = path.read_text(encoding="utf-8")

    # The UI already uses cookiesfile:... when analyzing. Carry the same local
    # file path into DownloadWorker, otherwise the worker falls back to the
    # Edge/Chrome dropdown and yt-dlp tries to copy the browser cookie database.
    text = replace_once(
        text,
        '''            post_total_items=self.media.total_items,
            time_range=time_range,
            download_all=all_items,
        )
''',
        '''            post_total_items=self.media.total_items,
            time_range=time_range,
            download_all=all_items,
            cookie_file=self.cookie_file_path or None,
        )
''',
        "pass imported cookies.txt into DownloadWorker",
    )

    text = replace_once(
        text,
        '''        time_range=None, download_all=False,
    ):
''',
        '''        time_range=None, download_all=False, cookie_file=None,
    ):
''',
        "accept local cookie file in DownloadWorker",
    )

    text = replace_once(
        text,
        '''        self.download_all = bool(download_all)
''',
        '''        self.download_all = bool(download_all)

        # A manually imported Netscape cookies.txt takes precedence over
        # cookies-from-browser for both analysis and the actual download.
        # Keep the file on this computer; never copy or upload its contents.
        if cookie_file:
            from pathlib import Path as _CookiePath
            cookie_file_path = _CookiePath(str(cookie_file)).expanduser()
            if not cookie_file_path.is_file():
                raise RuntimeError(
                    "File cookies.txt tidak ditemukan saat download. "
                    "Klik Import cookies.txt lalu pilih ulang file."
                )
            self.cookie_browser = "cookiesfile:" + str(cookie_file_path)
''',
        "override browser cookie extraction when a local file is selected",
    )

    compile(text, str(path), "exec")
    path.write_text(text, encoding="utf-8")
    print("Windows DownloadWorker now receives imported cookies.txt; app.py syntax check passed.")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_windows_download_cookiefile.py SOURCE_ROOT")
    source_root = Path(sys.argv[1]).resolve()
    if not (source_root / "app.py").is_file():
        raise FileNotFoundError(f"app.py not found under {source_root}")
    patch_app(source_root)


if __name__ == "__main__":
    main()
