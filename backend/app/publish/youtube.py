"""YouTube Shorts upload via YouTube Data API v3.

Docs: https://developers.google.com/youtube/v3/guides/uploading_a_video
* OAuth 2.0 (Google), scopes youtube.upload + youtube.readonly, offline access for refresh tokens.
* Resumable upload: POST /upload/youtube/v3/videos?uploadType=resumable&part=snippet,status,paidProductPlacementDetails
* Vertical videos ≤ 3 minutes are classified as Shorts automatically.
* Default quota 10,000 units/day; an upload costs ~1,600 → about 6 uploads/day.
* Videos uploaded by unverified API projects are locked to private until Google's API audit.
* Processing status: videos.list part=status,processingDetails → uploadStatus 'processed'.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.config import get_settings
from app.publish.base import (Metrics, NotConfigured, PublishError, Publisher, TokenSet, UploadResult, check,
                              expires_in, redirect_uri)

API = "https://www.googleapis.com/youtube/v3"


class YouTubePublisher(Publisher):
    platform = "youtube"
    scopes = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]

    def configured(self) -> bool:
        s = get_settings()
        return bool(s.google_client_id and s.google_client_secret)

    def setup_help(self) -> str:
        return ("In Google Cloud Console enable 'YouTube Data API v3', create an OAuth client (Web application) with redirect URI "
                f"{redirect_uri('youtube')}, configure the consent screen (add yourself as test user), then set "
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET. Uploads stay private until the project passes YouTube's API audit.")

    def _need(self):
        if not self.configured():
            raise NotConfigured("YouTube OAuth client is not configured. " + self.setup_help())

    def authorize_url(self, state: str, code_challenge: str | None) -> str:
        self._need()
        q = {"client_id": get_settings().google_client_id, "redirect_uri": redirect_uri("youtube"), "response_type": "code",
             "scope": " ".join(self.scopes), "access_type": "offline", "prompt": "consent", "state": state,
             "include_granted_scopes": "true"}
        if code_challenge:
            q |= {"code_challenge": code_challenge, "code_challenge_method": "S256"}
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(q)

    def _token(self, data: dict, keep_refresh: str | None = None) -> TokenSet:
        s = get_settings()
        r = httpx.post("https://oauth2.googleapis.com/token", timeout=30,
                       data={"client_id": s.google_client_id, "client_secret": s.google_client_secret, **data})
        d = check(r, "Google token")
        ch = self._channel(d["access_token"])
        return TokenSet(access_token=d["access_token"], refresh_token=d.get("refresh_token") or keep_refresh,
                        expires_at=expires_in(d.get("expires_in")), scopes=(d.get("scope") or "").split(),
                        external_id=ch.get("id", ""), display_name=(ch.get("snippet") or {}).get("title") or "YouTube channel",
                        meta={"channel_id": ch.get("id")})

    def exchange_code(self, code: str, code_verifier: str | None) -> TokenSet:
        self._need()
        data = {"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri("youtube")}
        if code_verifier:
            data["code_verifier"] = code_verifier
        return self._token(data)

    def refresh(self, refresh_token: str) -> TokenSet | None:
        self._need()
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token}, keep_refresh=refresh_token)

    def _channel(self, token: str) -> dict:
        r = httpx.get(f"{API}/channels", params={"part": "id,snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {token}"}, timeout=30)
        items = check(r, "YouTube channel").get("items") or []
        if not items:
            raise PublishError("This Google account has no YouTube channel.")
        return items[0]

    def upload(self, *, access_token: str, meta: dict, video: Path, caption: dict, mode: str, options: dict) -> UploadResult:
        privacy = "private" if mode in {"private", "draft"} else options.get("privacy", "public")
        body = {
            "snippet": {"title": (caption.get("title") or caption["caption"][:90])[:100],
                        "description": caption["caption"][:5000],
                        "tags": [h.lstrip("#") for h in caption.get("hashtags", [])][:15],
                        "categoryId": options.get("category_id", "24")},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": bool(options.get("is_aigc", False))},
            "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(options.get("paid_partnership", True))},
        }
        size = video.stat().st_size
        r = httpx.post("https://www.googleapis.com/upload/youtube/v3/videos", timeout=60, json=body,
                       params={"uploadType": "resumable", "part": "snippet,status,paidProductPlacementDetails"},
                       headers={"Authorization": f"Bearer {access_token}", "X-Upload-Content-Type": "video/mp4",
                                "X-Upload-Content-Length": str(size)})
        if r.status_code == 400 and "paidProductPlacementDetails" in r.text:
            body.pop("paidProductPlacementDetails")
            r = httpx.post("https://www.googleapis.com/upload/youtube/v3/videos", timeout=60, json=body,
                           params={"uploadType": "resumable", "part": "snippet,status"},
                           headers={"Authorization": f"Bearer {access_token}", "X-Upload-Content-Type": "video/mp4",
                                    "X-Upload-Content-Length": str(size)})
        if r.status_code >= 400:
            check(r, "YouTube upload init")
        session = r.headers.get("Location")
        if not session:
            raise PublishError("YouTube did not return an upload session.", retryable=True)
        with open(video, "rb") as f:
            r = httpx.put(session, content=f.read(), timeout=1800,
                          headers={"Authorization": f"Bearer {access_token}", "Content-Type": "video/mp4"})
        d = check(r, "YouTube upload")
        vid = d.get("id")
        if not vid:
            raise PublishError(f"YouTube upload returned no id: {d}", retryable=True)
        return UploadResult(status="processing", external_id=vid, response={"id": vid, "privacy": privacy})

    def status(self, *, access_token: str, meta: dict, external_id: str, response: dict) -> UploadResult:
        r = httpx.get(f"{API}/videos", params={"part": "status,processingDetails", "id": external_id},
                      headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
        items = check(r, "YouTube status").get("items") or []
        if not items:
            return UploadResult(status="processing", external_id=external_id, response=response, poll_after=30)
        st = items[0].get("status", {})
        up = st.get("uploadStatus")
        url = f"https://www.youtube.com/shorts/{external_id}"
        if up == "processed":
            return UploadResult(status="published", external_id=external_id, url=url,
                                response={**response, "status": st, "privacy": st.get("privacyStatus")})
        if up in {"failed", "rejected", "deleted"}:
            return UploadResult(status="failed", external_id=external_id, response={**response, "status": st})
        return UploadResult(status="processing", external_id=external_id, response=response, poll_after=30)

    def metrics(self, *, access_token: str, meta: dict, external_id: str) -> Metrics:
        r = httpx.get(f"{API}/videos", params={"part": "statistics", "id": external_id},
                      headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
        items = check(r, "YouTube statistics").get("items") or []
        if not items:
            return Metrics()
        s = items[0].get("statistics", {})
        to_i = lambda v: int(v) if v is not None else None  # noqa: E731
        return Metrics(views=to_i(s.get("viewCount")), likes=to_i(s.get("likeCount")), comments=to_i(s.get("commentCount")))
