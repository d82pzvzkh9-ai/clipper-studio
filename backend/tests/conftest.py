"""Test setup: isolated Postgres database (clipper_test), temp storage, generated media fixtures.

AI calls are never made in tests; tests that need AI decisions patch
`app.ai.claude.structured` with deterministic fakes (see test_pipeline.py).
"""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp(prefix="clipper-test-"))
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/clipper_test")
os.environ["ENVIRONMENT"] = "test"
os.environ["STORAGE_ROOT"] = str(TMP / "storage")
os.environ["WORK_DIR"] = str(TMP / "work")
os.environ["TRANSCRIPTION_PROVIDER"] = "local"
os.environ["LOCAL_WHISPER_MODEL"] = os.environ.get("TEST_WHISPER_MODEL", "tiny")
os.environ["ANTHROPIC_API_KEY"] = "test-key-not-used"
os.environ["OPENAI_API_KEY"] = ""
os.environ["ADMIN_TOKEN"] = ""
os.environ["ENCRYPTION_KEY"] = "ANw6q9x_Da_CC1c1ayRkyxKseYWKyvvVkwGIO97xLRg="

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db import Base, get_engine, reset_engine  # noqa: E402
import app.models  # noqa: E402,F401

FIXTURES = Path(__file__).parent / ".fixtures"

LINES = [
    "Welcome back to the podcast. Today I have a crazy story for you.",
    "So last week I went to the gym at five in the morning.",
    "And guess who was standing at the door? My old math teacher.",
    "He looked at me and said, you still owe me homework from twenty twelve.",
    "I could not stop laughing. I actually ran away.",
    "Anyway, the real lesson is simple. Always do your homework.",
    "Next topic. Let's talk about protein shakes and why most of them taste terrible.",
    "I tried a banana flavour yesterday and it tasted like cardboard.",
    "My friend says it is the best one on the market. He is wrong.",
    "That is it for today. Thanks for watching and see you next week.",
]


def make_speech_video(dest: Path, *, size: str = "1920x1080", face: bool = False) -> Path:
    """Synthesised speech over a test pattern (development test data only)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    wavs = []
    for i, line in enumerate(LINES):
        w = dest.parent / f"line{i}.wav"
        subprocess.run(["espeak-ng", "-s", "150", "-w", str(w), line], check=True, capture_output=True)
        wavs.append(w)
    # Reference word timings (test data): each line's words spread over its audio by character length.
    words, t = [], 0.0
    for w, line in zip(wavs, LINES):
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(w)],
                                   capture_output=True, text=True).stdout)
        toks = line.split()
        total = sum(len(x) + 1 for x in toks)
        lead = 0.12
        span = dur - lead - 0.15
        c = t + lead
        for tok in toks:
            d = span * (len(tok) + 1) / total
            words.append({"w": tok, "s": round(c, 3), "e": round(c + d * 0.9, 3), "p": None})
            c += d
        t += dur + 1.2
    import json
    dest.with_suffix(".json").write_text(json.dumps(words))
    lst = dest.parent / "lines.txt"
    sil = dest.parent / "sil.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "1.2", str(sil)], check=True)
    lst.write_text("".join(f"file '{w}'\nfile '{sil}'\n" for w in wavs))
    audio = dest.parent / "speech.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "pcm_s16le", str(audio)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30", "-i", str(audio),
                    "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(dest)],
                   check=True)
    return dest


@pytest.fixture(scope="session")
def speech_video() -> Path:
    p = FIXTURES / "speech.mp4"
    if not p.exists() or not p.with_suffix(".json").exists():
        make_speech_video(p)
    return p


def reference_transcript(video: Path) -> dict:
    import json

    words = json.loads(video.with_suffix(".json").read_text())
    return {"provider": "test:reference", "language": "en", "text": " ".join(w["w"] for w in words), "words": words,
            "segments": [{"id": 0, "s": words[0]["s"], "e": words[-1]["e"], "text": " ".join(w["w"] for w in words)}]}


def local_whisper_available() -> bool:
    """faster-whisper needs to download model weights from huggingface.co on first use."""
    try:
        from faster_whisper.utils import download_model

        download_model(os.environ["LOCAL_WHISPER_MODEL"])
        return True
    except Exception:
        return False


@pytest.fixture(scope="session", autouse=True)
def _schema():
    reset_engine()
    eng = get_engine()
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield
    reset_engine()


@pytest.fixture(autouse=True)
def _clean_db():
    eng = get_engine()
    with eng.begin() as conn:
        names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
        conn.exec_driver_sql(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
    from app.storage import reset_storage

    reset_storage()
    yield
