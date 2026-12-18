"""Database schema for Clipper Studio.

Every campaign owns its rulebooks, source videos, analysis, moments, clips,
publications, metrics, jobs and logs. All state transitions are recorded in
`audit_log`.
"""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Index,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def uid() -> str:
    return uuid.uuid4().hex


def now() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


# --------------------------------------------------------------------------- campaigns


class Campaign(TimestampMixin, Base):
    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(200))
    clip_army_campaign_id: Mapped[str | None] = mapped_column(String(120))
    brand: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    # draft | blocked | ready | running | paused | ended
    status: Mapped[str] = mapped_column(String(20), default="draft")
    status_reason: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    budget_usd: Mapped[float] = mapped_column(Float, default=25.0)
    # target platforms, clips per video, auto_publish, etc.
    settings: Mapped[dict] = mapped_column(JSONType, default=dict)
    rules_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    rulebooks: Mapped[list["Rulebook"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")
    sources: Mapped[list["SourceVideo"]] = relationship(back_populates="campaign", cascade="all, delete-orphan")


class RuleSource(TimestampMixin, Base):
    """Raw material the rulebook is derived from (briefing text, terms, URLs)."""

    __tablename__ = "rule_sources"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    # global_terms | briefing | url | file | note
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Rulebook(TimestampMixin, Base):
    __tablename__ = "rulebooks"
    __table_args__ = (UniqueConstraint("campaign_id", "version"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSONType)
    # draft | valid | blocked
    status: Mapped[str] = mapped_column(String(20), default="draft")
    issues: Mapped[list] = mapped_column(JSONType, default=list)
    source_ids: Mapped[list] = mapped_column(JSONType, default=list)
    created_by: Mapped[str] = mapped_column(String(20), default="ai")  # ai | user
    confirmed_by_user: Mapped[bool] = mapped_column(Boolean, default=False)

    campaign: Mapped[Campaign] = relationship(back_populates="rulebooks")


# --------------------------------------------------------------------------- sources


class SourceVideo(TimestampMixin, Base):
    __tablename__ = "source_videos"
    __table_args__ = (UniqueConstraint("campaign_id", "sha256"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(20), default="upload")  # upload | url
    origin_url: Mapped[str | None] = mapped_column(Text)
    storage_key: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    duration: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    # User attests this file is material released for this campaign.
    approved_source: Mapped[bool] = mapped_column(Boolean, default=False)
    # pending | ingesting | ingested | transcribing | transcribed | analyzing | analyzed | failed | deleted
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    campaign: Mapped[Campaign] = relationship(back_populates="sources")


class Transcript(TimestampMixin, Base):
    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    source_video_id: Mapped[str] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), unique=True)
    provider: Mapped[str] = mapped_column(String(40))
    language: Mapped[str | None] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text)
    # [{"w": "hello", "s": 1.23, "e": 1.5}]
    words: Mapped[list] = mapped_column(JSONType, default=list)
    # [{"id":0,"s":..,"e":..,"text":..,"speaker":..}]
    segments: Mapped[list] = mapped_column(JSONType, default=list)


class AnalysisRun(TimestampMixin, Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    source_video_id: Mapped[str] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    # audio/visual signal timelines + summary
    signals: Mapped[dict] = mapped_column(JSONType, default=dict)
    summary: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(Text)


class Moment(TimestampMixin, Base):
    __tablename__ = "moments"
    __table_args__ = (Index("ix_moments_campaign_overall", "campaign_id", "overall"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    source_video_id: Mapped[str] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"))
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(60))
    transcript: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    hook: Mapped[str | None] = mapped_column(Text)
    hook_type: Mapped[str | None] = mapped_column(String(40))  # ID from app.growth.hooks
    context_notes: Mapped[str | None] = mapped_column(Text)
    scores: Mapped[dict] = mapped_column(JSONType, default=dict)
    overall: Mapped[float] = mapped_column(Float, default=0)
    rank: Mapped[int | None] = mapped_column(Integer)
    # candidate | selected | rejected | duplicate
    status: Mapped[str] = mapped_column(String(20), default="candidate")
    status_reason: Mapped[str | None] = mapped_column(Text)
    edited_by_user: Mapped[bool] = mapped_column(Boolean, default=False)


# --------------------------------------------------------------------------- clips


class Clip(TimestampMixin, Base):
    __tablename__ = "clips"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    campaign_id: Mapped[str] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    source_video_id: Mapped[str] = mapped_column(ForeignKey("source_videos.id", ondelete="CASCADE"), index=True)
    moment_id: Mapped[str] = mapped_column(ForeignKey("moments.id", ondelete="CASCADE"), unique=True)
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    # queued | rendering | rendered | qc | qc_failed | ready | failed | published
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # pending | passed | blocked
    compliance_status: Mapped[str] = mapped_column(String(20), default="pending")
    # none | queued | partial | published | failed
    publication_status: Mapped[str] = mapped_column(String(20), default="none")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    edit_plan: Mapped[dict] = mapped_column(JSONType, default=dict)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    phash: Mapped[str | None] = mapped_column(String(64))
    # Autopilot: nothing is posted until the user approves the clip (pending | approved | rejected)
    approval_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending", index=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_note: Mapped[str | None] = mapped_column(Text)

    renders: Mapped[list["ClipRender"]] = relationship(cascade="all, delete-orphan", order_by="ClipRender.created_at")


class ClipRender(TimestampMixin, Base):
    __tablename__ = "clip_renders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(20), default="universal")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    storage_key: Mapped[str | None] = mapped_column(Text)
    subtitle_key: Mapped[str | None] = mapped_column(Text)
    thumbnail_key: Mapped[str | None] = mapped_column(Text)
    duration: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed | superseded
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)


class QCReport(TimestampMixin, Base):
    __tablename__ = "qc_reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    render_id: Mapped[str | None] = mapped_column(ForeignKey("clip_renders.id", ondelete="SET NULL"))
    attempt: Mapped[int] = mapped_column(Integer)
    passed: Mapped[bool] = mapped_column(Boolean)
    checks: Mapped[list] = mapped_column(JSONType, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    fixes: Mapped[dict] = mapped_column(JSONType, default=dict)


class ComplianceReport(TimestampMixin, Base):
    __tablename__ = "compliance_reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    rulebook_id: Mapped[str] = mapped_column(ForeignKey("rulebooks.id", ondelete="CASCADE"))
    rulebook_version: Mapped[int] = mapped_column(Integer)
    passed: Mapped[bool] = mapped_column(Boolean)
    checks: Mapped[list] = mapped_column(JSONType, default=list)


class Caption(TimestampMixin, Base):
    __tablename__ = "captions"
    __table_args__ = (UniqueConstraint("clip_id", "platform"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(String(300))
    caption: Mapped[str] = mapped_column(Text)
    hashtags: Mapped[list] = mapped_column(JSONType, default=list)
    mentions: Mapped[list] = mapped_column(JSONType, default=list)
    disclosure: Mapped[str | None] = mapped_column(Text)
    edited_by_user: Mapped[bool] = mapped_column(Boolean, default=False)


# --------------------------------------------------------------------------- publishing


class SocialAccount(TimestampMixin, Base):
    __tablename__ = "social_accounts"
    __table_args__ = (UniqueConstraint("platform", "external_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    platform: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    access_token_enc: Mapped[str] = mapped_column(Text)
    refresh_token_enc: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list] = mapped_column(JSONType, default=list)
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | expired | revoked


class Publication(TimestampMixin, Base):
    __tablename__ = "publications"
    __table_args__ = (UniqueConstraint("clip_id", "platform", "social_account_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    clip_id: Mapped[str] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"), index=True)
    render_id: Mapped[str | None] = mapped_column(ForeignKey("clip_renders.id", ondelete="SET NULL"))
    platform: Mapped[str] = mapped_column(String(20))
    social_account_id: Mapped[str | None] = mapped_column(ForeignKey("social_accounts.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    # awaiting_approval | scheduled | queued | uploading | processing | published | draft_ready | package_ready
    # | failed | blocked | cancelled | expired
    status: Mapped[str] = mapped_column(String(20), default="queued")
    mode: Mapped[str] = mapped_column(String(20), default="direct")  # direct | private | draft | package
    external_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(Text)
    response: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    package_key: Mapped[str | None] = mapped_column(Text)
    # Growth Engine: planned posting moment (UTC) and features used for learning
    # (window, local weekday/hour, explore flag, experiment arms, manual flag).
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    growth: Mapped[dict] = mapped_column(JSONType, default=dict)
    # Clip Army: the post link must be submitted within a few hours of going live
    submission_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Which reminders were sent (approval, handoff, submission), so they are sent once
    alerts: Mapped[dict] = mapped_column(JSONType, default=dict)


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    publication_id: Mapped[str] = mapped_column(ForeignKey("publications.id", ondelete="CASCADE"), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    views: Mapped[int | None] = mapped_column(Integer)
    likes: Mapped[int | None] = mapped_column(Integer)
    comments: Mapped[int | None] = mapped_column(Integer)
    shares: Mapped[int | None] = mapped_column(Integer)
    saves: Mapped[int | None] = mapped_column(Integer)
    avg_watch_seconds: Mapped[float | None] = mapped_column(Float)
    completion_rate: Mapped[float | None] = mapped_column(Float)
    extra: Mapped[dict] = mapped_column(JSONType, default=dict)
    source: Mapped[str] = mapped_column(String(20), default="api")  # api | manual


class GrowthDecision(TimestampMixin, Base):
    """A strategy change proposed by the growth optimizer, with the evidence behind it."""

    __tablename__ = "growth_decisions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(40))  # schedule_window | hook_prior | duration
    platform: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | applied | rejected
    summary: Mapped[str] = mapped_column(Text, default="")
    change: Mapped[dict] = mapped_column(JSONType, default=dict)
    evidence: Mapped[dict] = mapped_column(JSONType, default=dict)


# --------------------------------------------------------------------------- operations


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_claim", "status", "run_after", "priority"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    # queued | running | succeeded | failed (retrying) | dead | cancelled
    status: Mapped[str] = mapped_column(String(20), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=4)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    locked_by: Mapped[str | None] = mapped_column(String(80))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    progress: Mapped[float] = mapped_column(Float, default=0)
    progress_note: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSONType, default=dict)
    last_error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LogEntry(Base):
    __tablename__ = "logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    level: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    data: Mapped[dict] = mapped_column(JSONType, default=dict)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor: Mapped[str] = mapped_column(String(40))  # user | system | worker:<id>
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), index=True)
    data: Mapped[dict] = mapped_column(JSONType, default=dict)


class CostEntry(Base):
    __tablename__ = "cost_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    campaign_id: Mapped[str | None] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(60))
    purpose: Mapped[str] = mapped_column(String(60))
    units: Mapped[dict] = mapped_column(JSONType, default=dict)
    cost_usd: Mapped[float] = mapped_column(Float, default=0)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    level: Mapped[str] = mapped_column(String(10))  # info | warning | error
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    campaign_id: Mapped[str | None] = mapped_column(String(32))
    link: Mapped[str | None] = mapped_column(Text)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class OAuthState(Base):
    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(80), primary_key=True)
    platform: Mapped[str] = mapped_column(String(20))
    code_verifier: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
