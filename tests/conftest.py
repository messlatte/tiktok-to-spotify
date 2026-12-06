"""Test setup shared by all test files (pytest loads it first).

- The repository root goes onto sys.path, so `from tiktok_to_spotify import ...` works from anywhere.
- Messages default to English; a test that checks German sets the language itself.
- The per-user folder (Spotify login) points to a temp folder, so no test can touch a real login.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("TTS_LANG", "en")
os.environ.setdefault("TTS_QUIET", "1")
os.environ.setdefault("TTS_STATE_DIR", tempfile.mkdtemp(prefix="tts-state-"))
