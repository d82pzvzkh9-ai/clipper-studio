from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import SocialAccount
from app.publish.base import Publisher, TokenSet
from app.publish.instagram import InstagramPublisher
from app.publish.tiktok import TikTokPublisher
from app.publish.youtube import YouTubePublisher
from app.security import decrypt, encrypt

PUBLISHERS: dict[str, Publisher] = {
    "tiktok": TikTokPublisher(),
    "instagram": InstagramPublisher(),
    "youtube": YouTubePublisher(),
}


def get_publisher(platform: str) -> Publisher:
    return PUBLISHERS[platform]


def save_tokens(db: Session, platform: str, t: TokenSet) -> SocialAccount:
    acc = db.query(SocialAccount).filter_by(platform=platform, external_id=t.external_id).one_or_none()
    if acc is None:
        acc = SocialAccount(platform=platform, external_id=t.external_id, display_name=t.display_name,
                            access_token_enc="")
        db.add(acc)
    acc.display_name = t.display_name
    acc.access_token_enc = encrypt(t.access_token)
    # Instagram refreshes the access token itself
    refresh = t.refresh_token or (t.access_token if platform == "instagram" else None)
    acc.refresh_token_enc = encrypt(refresh) if refresh else None
    acc.expires_at = t.expires_at
    acc.scopes = t.scopes
    acc.meta = {**(acc.meta or {}), **t.meta}
    acc.status = "active"
    db.flush()
    return acc


def access_token(db: Session, acc: SocialAccount) -> str:
    """Return a valid access token, refreshing it when it expires within 10 minutes."""
    soon = datetime.now(timezone.utc) + timedelta(minutes=10)
    if acc.expires_at and acc.expires_at < soon and acc.refresh_token_enc:
        t = get_publisher(acc.platform).refresh(decrypt(acc.refresh_token_enc))
        if t:
            save_tokens(db, acc.platform, t)
    elif acc.expires_at and acc.expires_at < datetime.now(timezone.utc):
        acc.status = "expired"
        raise RuntimeError(f"{acc.platform} token for {acc.display_name} expired; reconnect the account.")
    return decrypt(acc.access_token_enc)
