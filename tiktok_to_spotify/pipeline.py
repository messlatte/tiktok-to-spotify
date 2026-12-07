"""The steps of a run, in order: read the export, look up every sound on TikTok, look each one up on Spotify, sort
them, build the review page. Both `tiktok-to-spotify run` and the browser start page use this list, so they always
run the same steps.

Each step is its own process, so a crash in one step can't leave the others half done. Exit code 2 from the TikTok
step means TikTok showed a captcha or stopped answering; the run can be resumed later.
"""
import sys
from pathlib import Path

from .i18n import t

# the text key of each step's name, in the order of steps(); the start page shows them in the page's language
STEP_KEYS = ("cli.step_export", "cli.step_tiktok", "cli.step_spotify", "cli.step_classify", "cli.step_page")


def steps(export, refetch=False, accept_missing=False):
    """[(step name, argv), ...] for one run over the export file (ZIP or JSON)."""
    py = sys.executable
    tiktok_args = [a for a, on in (("--refetch", refetch), ("--accept-missing", accept_missing)) if on]
    commands = [
        [py, "-m", "tiktok_to_spotify.export_reader", str(Path(export).resolve())],
        [py, "-m", "tiktok_to_spotify.tiktok_metadata", *tiktok_args],
        [py, "-m", "tiktok_to_spotify.spotify_pages"],
        [py, "-m", "tiktok_to_spotify.classify"],
        [py, "-m", "tiktok_to_spotify.review_page"],
    ]
    return [(t(key), command) for key, command in zip(STEP_KEYS, commands)]
