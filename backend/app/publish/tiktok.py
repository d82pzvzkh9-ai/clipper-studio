"""TikTok Content Posting API (v2).

Docs: https://developers.tiktok.com/doc/content-posting-api-get-started
* OAuth: https://www.tiktok.com/v2/auth/authorize/ (+ PKCE), token: /v2/oauth/token/
* Before each post: POST /v2/post/publish/creator_info/query/ — privacy options, max duration,
  whether comments/duet/stitch are disabled by the creator. The privacy level used MUST be one
  of the returned options.
* Direct post: POST /v2/post/publish/video/init/ (scope video.publish) with FILE_UPLOAD, then PUT chunks.
* Draft (inbox) upload: POST /v2/post/publish/inbox/video/init/ (scope video.upload) — the user
  finishes posting in the TikTok app.
* Status: POST /v2/post/publish/status/fetch/ → PUBLISH_COMPLETE confirms publication.
* Unaudited apps may only post with privacy SELF_ONLY. Rate limit: 6 requests/min per token.
* `brand_content_toggle` marks a paid partnership (Clip Army campaigns are paid promotion).
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.config import get_settings
from app.publish.base import (Metrics, NotConfigured, PublishError, Publisher, TokenSet, UploadResult, check,
                              expires_in, redirect_uri)

API = "https://open.tiktokapis.com"
CHUNK = 10 * 1024 * 1024


class TikTokPublisher(Publisher):
    platform = "tiktok"
    scopes = ["user.info.basic", "video.publish", "video.upload", "video.list"]

    def configured(self) -> bool:
        s = get_settings()
        return bool(s.tiktok_client_key and s.tiktok_client_secret)

    def setup_help(self) -> str:
        return ("Create an app at developers.tiktok.com, add Login Kit and Content Posting API (enable Direct Post), "
                f"add redirect URI {redirect_uri('tiktok')}, request scopes {', '.join(self.scopes)}, then set "
                "TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET. Until TikTok audits the app, posts can only be private (SELF_ONLY).")

    def _need(self):
        if not self.configured():
            raise NotConfigured("TikTok app credentials are not configured. " + self.setup_help())

    def authorize_url(self, state: str, code_challenge: str | None) -> str:
        self._need()
        q = {"client_key": get_settings().tiktok_client_key, "scope": ",".join(self.scopes), "response_type": "code",
             "redirect_uri": redirect_uri("tiktok"), "state": state}
        if code_challenge:
            q |= {"code_challenge": code_challenge, "code_challenge_method": "S256"}
        return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(q)

    def _token(self, data: dict) -> TokenSet:
        s = get_settings()
        r = httpx.post(f"{API}/v2/oauth/token/", data={"client_key": s.tiktok_client_key,
                                                       "client_secret": s.tiktok_client_secret, **data},
                       headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
        d = check(r, "TikTok token")
        if "access_token" not in d:
            raise PublishError(f"TikTok token error: {d}")
        info = self._user(d["access_token"])
        return TokenSet(access_token=d["access_token"], refresh_token=d.get("refresh_token"),
                        expires_at=expires_in(d.get("expires_in")), scopes=(d.get("scope") or "").split(","),
                        external_id=d.get("open_id") or info.get("open_id", ""),
                        display_name=info.get("display_name") or "TikTok account", meta={"open_id": d.get("open_id")})

    def exchange_code(self, code: str, code_verifier: str | None) -> TokenSet:
        self._need()
        data = {"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri("tiktok")}
        if code_verifier:
            data["code_verifier"] = code_verifier
        return self._token(data)

    def refresh(self, refresh_token: str) -> TokenSet | None:
        self._need()
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def _user(self, token: str) -> dict:
        r = httpx.get(f"{API}/v2/user/info/", params={"fields": "open_id,display_name,avatar_url"},
                      headers={"Authorization": f"Bearer {token}"}, timeout=30)
        return (check(r, "TikTok user info").get("data") or {}).get("user", {})

    def _post(self, token: str, path: str, body: dict, what: str) -> dict:
        r = httpx.post(f"{API}{path}", json=body, timeout=60,
                       headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
        d = check(r, what)
        err = d.get("error") or {}
        if err.get("code") not in (None, "ok"):
            retry = err.get("code") in {"rate_limit_exceeded", "internal_error"}
            raise PublishError(f"{what}: {err.get('code')} {err.get('message')}", retryable=retry, response=d)
        return d.get("data") or {}

    def account_info(self, access_token: str, meta: dict) -> dict:
        return self._post(access_token, "/v2/post/publish/creator_info/query/", {}, "TikTok creator info")

    def upload(self, *, access_token: str, meta: dict, video: Path, caption: dict, mode: str, options: dict) -> UploadResult:
        size = video.stat().st_size
        if size <= CHUNK * 2:
            chunk, count = size, 1
        else:
            chunk = CHUNK
            count = math.floor(size / chunk)  # final chunk absorbs the remainder (TikTok rule)
        source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
        if mode == "draft":
            data = self._post(access_token, "/v2/post/publish/inbox/video/init/", {"source_info": source}, "TikTok draft init")
        else:
            info = self.account_info(access_token, meta)
            privacy_opts = info.get("privacy_level_options") or []
            wanted = "SELF_ONLY" if mode == "private" else options.get("privacy_level", "PUBLIC_TO_EVERYONE")
            if wanted not in privacy_opts:
                raise PublishError(f"TikTok does not allow privacy '{wanted}' for this account/app "
                                   f"(options: {privacy_opts}). Unaudited apps can only post SELF_ONLY.")
            max_dur = info.get("max_video_post_duration_sec")
            if max_dur and options.get("duration") and options["duration"] > max_dur:
                raise PublishError(f"Clip is longer than this creator's TikTok limit ({max_dur}s).")
            post_info = {
                "title": caption["caption"][:2200],
                "privacy_level": wanted,
                "disable_comment": bool(info.get("comment_disabled")),
                "disable_duet": bool(info.get("duet_disabled")),
                "disable_stitch": bool(info.get("stitch_disabled")),
                "video_cover_timestamp_ms": int(options.get("cover_ms", 1000)),
                "brand_content_toggle": bool(options.get("paid_partnership", True)),
                "brand_organic_toggle": False,
                "is_aigc": bool(options.get("is_aigc", False)),
            }
            data = self._post(access_token, "/v2/post/publish/video/init/",
                              {"post_info": post_info, "source_info": source}, "TikTok post init")
        publish_id, upload_url = data["publish_id"], data["upload_url"]
        with open(video, "rb") as f:
            for i in range(count):
                start = i * chunk
                length = size - start if i == count - 1 else chunk
                f.seek(start)
                body = f.read(length)
                r = httpx.put(upload_url, content=body, timeout=600, headers={
                    "Content-Type": "video/mp4", "Content-Length": str(length),
                    "Content-Range": f"bytes {start}-{start + length - 1}/{size}"})
                if r.status_code not in (200, 201, 206):
                    raise PublishError(f"TikTok chunk upload failed: HTTP {r.status_code} {r.text[:200]}", retryable=True)
                time.sleep(0.2)
        return UploadResult(status="processing", external_id=publish_id, response={"publish_id": publish_id, "mode": mode})

    def status(self, *, access_token: str, meta: dict, external_id: str, response: dict) -> UploadResult:
        d = self._post(access_token, "/v2/post/publish/status/fetch/", {"publish_id": external_id}, "TikTok status")
        st = d.get("status")
        if st == "PUBLISH_COMPLETE":
            ids = d.get("publicaly_available_post_id") or d.get("publicly_available_post_id") or []
            url = f"https://www.tiktok.com/video/{ids[0]}" if ids else None
            return UploadResult(status="published", external_id=str(ids[0]) if ids else external_id, url=url, response=d)
        if st == "SEND_TO_USER_INBOX":
            return UploadResult(status="draft_ready", external_id=external_id, response=d)
        if st == "FAILED":
            return UploadResult(status="failed", external_id=external_id, response=d)
        return UploadResult(status="processing", external_id=external_id, response=d, poll_after=15)

    def metrics(self, *, access_token: str, meta: dict, external_id: str) -> Metrics:
        r = httpx.post(f"{API}/v2/video/query/", params={"fields": "id,view_count,like_count,comment_count,share_count"},
                       json={"filters": {"video_ids": [external_id]}}, timeout=30,
                       headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"})
        vids = (check(r, "TikTok video query").get("data") or {}).get("videos") or []
        if not vids:
            return Metrics()
        v = vids[0]
        return Metrics(views=v.get("view_count"), likes=v.get("like_count"), comments=v.get("comment_count"),
                       shares=v.get("share_count"))
