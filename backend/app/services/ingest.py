"""Source video ingestion: download/accept, verify, hash, probe and store."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from app.config import get_settings
from app.services.media import probe
from app.storage import get_storage, sha256_file

MAX_DOWNLOAD_BYTES = 12 * 1024**3
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}


class IngestError(RuntimeError):
    pass


def normalize_download_url(url: str) -> str:
    """Turn share links of common file hosts into direct-download links.

    Only direct file downloads are supported. Streaming sites (YouTube, TikTok,
    Instagram) are deliberately not supported: downloading from them bypasses
    their terms; campaign material must come from the brand's shared files.
    """
    u = urlparse(url)
    if u.scheme not in {"http", "https"}:
        raise IngestError("Only http(s) links are supported.")
    host = u.netloc.lower()
    blocked = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "twitch.tv", "x.com", "twitter.com")
    if any(host == b or host.endswith("." + b) for b in blocked):
        raise IngestError("Downloading from streaming/social platforms is not supported. "
                          "Use the original files the campaign shared (Drive, Dropbox, WeTransfer download link, etc.).")
    if "drive.google.com" in host:
        m = re.search(r"/file/d/([^/]+)", u.path)
        fid = m.group(1) if m else parse_qs(u.query).get("id", [None])[0]
        if fid:
            return f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
    if "dropbox.com" in host:
        return re.sub(r"([?&])dl=0", r"\1dl=1", url) if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"
    return url


def download(url: str, dest_dir: Path, progress=None) -> Path:
    direct = normalize_download_url(url)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", direct, follow_redirects=True, timeout=httpx.Timeout(60, read=300)) as r:
        if r.status_code >= 400:
            raise IngestError(f"Download failed: HTTP {r.status_code}")
        ctype = r.headers.get("content-type", "")
        if "text/html" in ctype:
            raise IngestError("The link returned a web page, not a video file. Use a direct download link "
                              "or upload the file instead.")
        total = int(r.headers.get("content-length") or 0)
        if total > MAX_DOWNLOAD_BYTES:
            raise IngestError("File is larger than 12 GB.")
        name = Path(urlparse(str(r.url)).path).name or "source.mp4"
        cd = r.headers.get("content-disposition", "")
        m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', cd)
        if m:
            name = m.group(1)
        if Path(name).suffix.lower() not in VIDEO_EXT:
            name += ".mp4"
        out = dest_dir / re.sub(r"[^\w.\-]", "_", name)[:120]
        got = 0
        with open(out, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                got += len(chunk)
                if got > MAX_DOWNLOAD_BYTES:
                    raise IngestError("File is larger than 12 GB.")
                f.write(chunk)
                if progress and total:
                    progress(got / total)
    return out


def store_source(local: Path, campaign_id: str, source_id: str) -> dict:
    """Validate a local file is a usable video, then move it into object storage."""
    info = probe(local)
    if not info["has_video"]:
        raise IngestError("File has no video stream.")
    if not info["has_audio"]:
        raise IngestError("File has no audio stream; speech analysis needs audio.")
    if info["duration"] < 5:
        raise IngestError("Video is shorter than 5 seconds.")
    digest = sha256_file(local)
    key = f"campaigns/{campaign_id}/sources/{source_id}{local.suffix.lower() or '.mp4'}"
    get_storage().put_file(key, local)
    return {"storage_key": key, "sha256": digest, "size_bytes": local.stat().st_size, **info}


def work_dir_for(job_id: str) -> Path:
    base = get_settings().work_dir
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{job_id[:8]}-", dir=base))
