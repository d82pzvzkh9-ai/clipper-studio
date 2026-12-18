export type Campaign = {
  id: string; name: string; clip_army_campaign_id: string | null; brand: string | null; description: string | null;
  status: string; status_reason: string | null; start_date: string | null; end_date: string | null; joined_at: string | null;
  budget_usd: number; settings: CampaignSettings; rules_checked_at: string | null; created_at: string;
  stats?: CampaignStats; rulebook?: Rulebook | null; rulebook_status?: string | null;
};
export type CampaignSettings = {
  clips_per_source: number; max_clips: number; min_overall: number; auto_publish: boolean; publish_mode?: string;
  publish_modes?: Record<string, string>;
  platforms: string[]; accounts: Record<string, string>; retention_days_after_end: number;
};
export type CampaignStats = {
  sources: number; sources_analyzed: number; moments: number; clips: number; clips_ready: number; clips_failed: number;
  published: number; cost_usd: number;
};
export type RuleIssue = { field: string; severity: "blocking" | "publish_blocking" | "warning"; message: string };
export type RuleField = { status: string; evidence: string | null; note: string | null };
export type RulebookData = {
  campaign_name: string | null; campaign_id: string | null; brand_or_creator: string | null;
  approved_source_material: string[]; allowed_platforms: string[]; required_hashtags: string[]; required_mentions: string[];
  platform_mentions?: { platform: string; mention: string }[];
  caption_requirements: string[]; disclosure_text: string | null; min_duration_s: number | null; max_duration_s: number | null;
  content_restrictions: string[]; ai_editing_permission: string; ai_editing_notes: string | null; start_date: string | null;
  end_date: string | null; publication_restrictions: string[]; special_instructions: string[];
  creator_must_be_recognisable: boolean; language: string | null; pay_per_1000_views_eur: number | null;
  max_payout_per_clip_eur: number | null; budget_eur: number | null; fields: Record<string, RuleField>;
};
export type Rulebook = {
  id: string; campaign_id: string; version: number; data: RulebookData; status: string; issues: RuleIssue[];
  created_by: string; confirmed_by_user: boolean; created_at: string;
};
export type RuleSource = { id: string; campaign_id: string | null; kind: string; title: string; url: string | null; content: string; created_at: string };
export type Source = {
  id: string; campaign_id: string; title: string; origin: string; origin_url: string | null; has_file: boolean;
  size_bytes: number | null; duration: number | null; width: number | null; height: number | null; fps: number | null;
  approved_source: boolean; status: string; error: string | null; created_at: string; storage_key?: string | null;
  transcript_provider?: string | null; language?: string | null;
  analysis?: { status: string; summary: string | null; error: string | null; scene_cuts: number; audio_events: number } | null;
};
export type Scores = Record<string, number>;
export type Moment = {
  id: string; campaign_id: string; source_video_id: string; start: number; end: number; title: string; category: string | null;
  transcript: string; description: string; reason: string; hook: string | null; context_notes: string | null; scores: Scores;
  overall: number; rank: number | null; status: string; status_reason: string | null; edited_by_user: boolean; clip_id?: string | null;
};
export type Render = {
  id: string; platform: string; attempt: number; storage_key: string | null; thumbnail_key: string | null; subtitle_key: string | null;
  duration: number | null; status: string; meta: Record<string, unknown>; created_at: string;
};
export type Check = { name: string; passed: boolean; severity?: string; detail: string };
export type QCReport = { id: string; render_id: string | null; attempt: number; passed: boolean; checks: Check[]; summary: string; fixes: Record<string, unknown>; created_at: string };
export type Compliance = { id: string; platform: string; rulebook_version: number; passed: boolean; checks: Check[]; created_at: string };
export type Caption = { id: string; platform: string; title: string | null; caption: string; hashtags: string[]; mentions: string[]; disclosure: string | null; edited_by_user: boolean };
export type Publication = {
  id: string; clip_id: string; platform: string; social_account_id: string | null; status: string; mode: string;
  external_id: string | null; url: string | null; error: string | null; published_at: string | null; package_key: string | null;
  created_at: string; clip_title?: string | null; campaign_id?: string;
  scheduled_for?: string | null; submission_deadline?: string | null; submitted_at?: string | null;
};
export type Clip = {
  id: string; campaign_id: string; source_video_id: string; moment_id: string; start: number; end: number; status: string;
  compliance_status: string; publication_status: string; attempts: number; edit_plan: Record<string, unknown>;
  failure_reason: string | null; created_at: string; updated_at: string; title?: string | null; overall?: number | null;
  category?: string | null; render?: Render | null; moment?: Moment; source?: Source; renders?: Render[]; qc?: QCReport[];
  compliance?: Compliance[]; captions?: Caption[]; publications?: Publication[];
  approval_status?: string; approved_at?: string | null;
};
export type Job = {
  id: string; type: string; payload: Record<string, unknown>; status: string; attempts: number; max_attempts: number;
  progress: number; progress_note: string | null; campaign_id: string | null; last_error: string | null;
  result: Record<string, unknown>; run_after: string; created_at: string; updated_at: string; finished_at: string | null;
  logs?: { at: string; level: string; message: string }[];
};
export type Account = { id: string; platform: string; display_name: string; external_id: string; status: string; expires_at: string | null; scopes: string[] };
export type Notification = { id: number; at: string; level: string; title: string; body: string; campaign_id: string | null; link: string | null; read: boolean };
