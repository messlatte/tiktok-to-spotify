"""Test setup shared by all test files (pytest loads it first).

- The repository root goes onto sys.path, so `from tiktok_to_spotify import ...` works from anywhere.
- Messages default to English; a test that checks German sets the language itself.
- The per-user folder (Spotify login) points to a temp folder, so no test can touch a real login.
- The .env file points to a file that doesn't exist, so no test reads a real Client ID or SAVE_TO; tests that need one
  set TTS_ENV_FILE themselves.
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
# without this, a test that forgets the variable would use <checkout>/data, which may hold the developer's real run
os.environ.setdefault("TTS_DATA_DIR", tempfile.mkdtemp(prefix="tts-data-"))
os.environ.setdefault("TTS_ENV_FILE", str(Path(tempfile.mkdtemp(prefix="tts-env-")) / "none.env"))
