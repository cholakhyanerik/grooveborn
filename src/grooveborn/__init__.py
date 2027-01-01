"""Grooveborn — a fast, cross-platform music production studio (DAW)."""

__version__ = "0.3.1"
APP_NAME = "Grooveborn"
ORG_NAME = "Grooveborn"
SPONSORS_URL = "https://github.com/sponsors/cholakhyanerik"
REPO_URL = "https://github.com/cholakhyanerik/grooveborn"
PROJECT_EXT = ".grooveborn"


def main() -> None:
    """Console entry point (`uv run grooveborn`)."""
    import sys

    if len(sys.argv) >= 4 and sys.argv[1] == "--scan-plugin":  # isolated plug-in scanner process
        from grooveborn.audio.plugins.scan import scan_main

        raise SystemExit(scan_main(sys.argv[2:4]))
    if sys.argv[1:] == ["--separate-stems"]:  # splits a song into tracks, in a process of its own
        from grooveborn.audio.stems.job import separate_main

        raise SystemExit(separate_main())
    from grooveborn.app import run

    raise SystemExit(run())
