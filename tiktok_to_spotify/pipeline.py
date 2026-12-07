"""The steps of a run, in order: read the export, look up every sound on TikTok, look each one up on Spotify, sort
them, build the review page. Both `tiktok-to-spotify run` and the browser start page use this list, so they always
run the same steps.

Each step is its own process, so a crash in one step can't leave the others half done. Exit code 2 from the TikTok
step means TikTok showed a captcha or stopped answering; the run can be resumed later.
"""
import sys
from pathlib import Path

from .i18n import t
from .paths import ROOT

NODE_SCRIPT = ROOT / "node" / "tiktok_metadata.mjs"


def steps(export, refetch=False, accept_missing=False):
    """[(step name, argv), ...] for one run over the export file (ZIP, JSON or TXT)."""
    py = sys.executable
    tiktok_args = [a for a, on in (("--refetch", refetch), ("--accept-missing", accept_missing)) if on]
    return [
        (t("cli.step_export"), [py, "-m", "tiktok_to_spotify.export_reader", str(Path(export).resolve())]),
        (t("cli.step_tiktok"), ["node", str(NODE_SCRIPT), *tiktok_args]),
        (t("cli.step_spotify"), [py, "-m", "tiktok_to_spotify.spotify_pages"]),
        (t("cli.step_classify"), [py, "-m", "tiktok_to_spotify.classify"]),
        (t("cli.step_page"), [py, "-m", "tiktok_to_spotify.review_page"]),
    ]
