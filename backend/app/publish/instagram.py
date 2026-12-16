"""Instagram Reels publishing via the Instagram Platform (Instagram API with Instagram Login).

Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing
* OAuth: https://www.instagram.com/oauth/authorize → https://api.instagram.com/oauth/access_token,
  then exchange for a long-lived token (60 days) at graph.instagram.com/access_token and refresh it.
* Scopes: instagram_business_basic, instagram_business_content_publish, instagram_business_manage_insights.
* Publish: POST /{ig-user-id}/media (media_type=REELS, upload_type=resumable) → upload bytes to
  rupload.facebook.com → poll container status_code until FINISHED → POST /{ig-user-id}/media_publish.
* Rolling 24h publishing limit, checked via GET /{ig-user-id}/content_publishing_limit.
* Requires a Professional (Business or Creator) account.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.config import get_settings
from app.publish.base import (Metrics, NotConfigured, PublishError, Publisher, TokenSet, UploadResult, check,
                              expires_in, redirect_uri)


class InstagramPublisher(Publisher):
    platform = "instagram"
    scopes = ["instagram_business_basic", "instagram_business_content_publish", "instagram_business_manage_insights"]

    @property
    def graph(self) -> str:
        s = get_settings()
        return f"https://{s.instagram_graph_host}/{s.instagram_api_version}"

    def configured(self) -> bool:
        s = get_settings()
        return bool(s.meta_app_id and s.meta_app_secret)

    def setup_help(self) -> str:
        return ("Create a Meta app (developers.facebook.com) with the Instagram product → 'API setup with Instagram login', "
                f"add redirect URI {redirect_uri('instagram')}, add your Professional Instagram account as a tester "
                "(or pass App Review for instagram_business_content_publish), then set META_APP_ID and META_APP_SECRET.")

    def _need(self):
        if not self.configured():
            raise NotConfigured("Instagram app credentials are not configured. " + self.setup_help())

    def authorize_url(self, state: str, code_challenge: str | None) -> str:
        self._need()
        q = {"client_id": get_settings().meta_app_id, "redirect_uri": redirect_uri("instagram"), "response_type": "code",
             "scope": ",".join(self.scopes), "state": state}
        return "https://www.instagram.com/oauth/authorize?" + urlencode(q)

    def exchange_code(self, code: str, code_verifier: str | None) -> TokenSet:
        self._need()
        s = get_settings()
        r = httpx.post("https://api.instagram.com/oauth/access_token", timeout=30, data={
            "client_id": s.meta_app_id, "client_secret": s.meta_app_secret, "grant_type": "authorization_code",
            "redirect_uri": redirect_uri("instagram"), "code": code})
        short = check(r, "Instagram code exchange")
        r = httpx.get("https://graph.instagram.com/access_token", timeout=30, params={
            "grant_type": "ig_exchange_token", "client_secret": s.meta_app_secret, "access_token": short["access_token"]})
        long = check(r, "Instagram long-lived token")
        me = self._me(long["access_token"])
        return TokenSet(access_token=long["access_token"], refresh_token=None, expires_at=expires_in(long.get("expires_in")),
                        scopes=self.scopes, external_id=str(me.get("user_id") or me.get("id")),
                        display_name=me.get("username") or "Instagram account",
                        meta={"ig_user_id": str(me.get("user_id") or me.get("id")), "account_type": me.get("account_type")})

    def refresh(self, refresh_token: str) -> TokenSet | None:
        # Instagram refreshes the long-lived access token itself (passed as refresh_token by the caller).
        r = httpx.get("https://graph.instagram.com/refresh_access_token", timeout=30,
                      params={"grant_type": "ig_refresh_token", "access_token": refresh_token})
        d = check(r, "Instagram token refresh")
        me = self._me(d["access_token"])
        return TokenSet(access_token=d["access_token"], refresh_token=None, expires_at=expires_in(d.get("expires_in")),
                        scopes=self.scopes, external_id=str(me.get("user_id") or me.get("id")),
                        display_name=me.get("username") or "Instagram account",
                        meta={"ig_user_id": str(me.get("user_id") or me.get("id")), "account_type": me.get("account_type")})

    def _me(self, token: str) -> dict:
        r = httpx.get(f"{self.graph}/me", params={"fields": "user_id,username,account_type", "access_token": token}, timeout=30)
        return check(r, "Instagram profile")

    def account_info(self, access_token: str, meta: dict) -> dict:
        r = httpx.get(f"{self.graph}/{meta['ig_user_id']}/content_publishing_limit",
                      params={"fields": "config,quota_usage", "access_token": access_token}, timeout=30)
        d = check(r, "Instagram publishing limit")
        row = (d.get("data") or [{}])[0]
        return {"quota_usage": row.get("quota_usage"), "quota_total": (row.get("config") or {}).get("quota_total")}

    def upload(self, *, access_token: str, meta: dict, video: Path, caption: dict, mode: str, options: dict) -> UploadResult:
        if mode in {"private", "draft"}:
            raise PublishError("Instagram's API has no private or draft Reels; use 'package' mode to post manually.")
        ig = meta["ig_user_id"]
        lim = self.account_info(access_token, meta)
        if lim.get("quota_total") and (lim.get("quota_usage") or 0) >= lim["quota_total"]:
            raise PublishError("Instagram 24-hour publishing limit reached.", retryable=True)
        r = httpx.post(f"{self.graph}/{ig}/media", timeout=60, data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption["caption"][:2200],
            "share_to_feed": "true", "thumb_offset": str(int(options.get("cover_ms", 1000))), "access_token": access_token})
        container = check(r, "Instagram container")
        cid = container["id"]
        upload_uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{get_settings().instagram_api_version}/{cid}"
        size = video.stat().st_size
        with open(video, "rb") as f:
            r = httpx.post(upload_uri, content=f.read(), timeout=900, headers={
                "Authorization": f"OAuth {access_token}", "offset": "0", "file_size": str(size)})
        up = check(r, "Instagram upload")
        if not up.get("success", True):
            raise PublishError(f"Instagram upload not accepted: {up}", retryable=True)
        return UploadResult(status="processing", external_id=cid, response={"container_id": cid, "stage": "container"})

    def status(self, *, access_token: str, meta: dict, external_id: str, response: dict) -> UploadResult:
        if response.get("stage") == "published":
            return self._published(access_token, response["media_id"], response)
        r = httpx.get(f"{self.graph}/{external_id}", params={"fields": "status_code,status", "access_token": access_token}, timeout=30)
        d = check(r, "Instagram container status")
        code = d.get("status_code")
        if code == "FINISHED":
            r = httpx.post(f"{self.graph}/{meta['ig_user_id']}/media_publish", timeout=60,
                           data={"creation_id": external_id, "access_token": access_token})
            pub = check(r, "Instagram media_publish")
            return self._published(access_token, pub["id"], {**response, "stage": "published", "media_id": pub["id"]})
        if code in {"ERROR", "EXPIRED"}:
            return UploadResult(status="failed", external_id=external_id, response=d)
        if code == "PUBLISHED":
            return UploadResult(status="processing", external_id=external_id, response=response)
        return UploadResult(status="processing", external_id=external_id, response={**response, **d}, poll_after=20)

    def _published(self, token: str, media_id: str, response: dict) -> UploadResult:
        r = httpx.get(f"{self.graph}/{media_id}", params={"fields": "id,permalink,timestamp", "access_token": token}, timeout=30)
        d = check(r, "Instagram media")
        return UploadResult(status="published", external_id=media_id, url=d.get("permalink"), response={**response, **d})

    def metrics(self, *, access_token: str, meta: dict, external_id: str) -> Metrics:
        wanted = ["views", "likes", "comments", "shares", "saved", "reach", "ig_reels_avg_watch_time"]
        r = httpx.get(f"{self.graph}/{external_id}/insights", params={"metric": ",".join(wanted), "access_token": access_token},
                      timeout=30)
        if r.status_code >= 400:  # metric names change between API versions; fall back to basic fields
            r = httpx.get(f"{self.graph}/{external_id}", params={"fields": "like_count,comments_count", "access_token": access_token},
                          timeout=30)
            d = check(r, "Instagram media fields")
            return Metrics(likes=d.get("like_count"), comments=d.get("comments_count"))
        vals = {m["name"]: (m.get("values") or [{}])[0].get("value") for m in check(r, "Instagram insights").get("data", [])}
        avg = vals.get("ig_reels_avg_watch_time")
        return Metrics(views=vals.get("views"), likes=vals.get("likes"), comments=vals.get("comments"),
                       shares=vals.get("shares"), saves=vals.get("saved"),
                       avg_watch_seconds=(avg / 1000) if isinstance(avg, (int, float)) else None,
                       extra={"reach": vals.get("reach")})
