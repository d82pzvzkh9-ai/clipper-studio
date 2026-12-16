# Setup instructions

Clipper Studio has three processes: the **API** (FastAPI), the **worker** (background jobs) and the **dashboard** (Next.js).
All three share one PostgreSQL database and one media store (local disk or an S3-compatible bucket).

Nothing is deployed publicly by this repository. Exposing it on the internet is a separate, deliberate step (see the end of this file).

## 1. Requirements

| Tool | Version | Why |
|---|---|---|
| Python | 3.13 | API and worker |
| [uv](https://docs.astral.sh/uv/) | latest | Python dependencies |
| Node.js + pnpm | 22 / 10 | Dashboard |
| PostgreSQL | 16 | Database and job queue |
| FFmpeg | 6+ (with libx264, libass) | Probing, rendering, loudness |
| Inter font | `fonts-inter` (Debian/Ubuntu) or install Inter | Subtitle font |

Or use Docker (section 5), which installs all of this.

## 2. Configure

```bash
cp .env.example backend/.env
cd backend
uv sync
# sign-in password hash (prompted, at least 10 characters):
uv run python -m app.security hash-password      # → ADMIN_PASSWORD_HASH
# encryption key for stored platform tokens:
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   # → ENCRYPTION_KEY
# a long random admin token for scripts / n8n:
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"   # → ADMIN_TOKEN
```

Fill those into `backend/.env`, plus at least:

- `ANTHROPIC_API_KEY`: needed for rulebook extraction, moment scoring, QC review and captions.
- `OPENAI_API_KEY` with `TRANSCRIPTION_PROVIDER=openai`, **or** `TRANSCRIPTION_PROVIDER=local` to run faster-whisper on your own machine (downloads the model from Hugging Face on first use).

Platform keys (TikTok, Meta, Google) are optional until you want to upload through the APIs. The Publishing page shows the exact steps and redirect URI for each one. Without them you can still build download packages for manual upload.

## 3. Database

```bash
createdb clipper
cd backend && uv run alembic upgrade head
```

## 4. Run locally

```bash
# terminal 1: API
cd backend && uv run uvicorn app.main:app --port 8000
# terminal 2: worker
cd backend && uv run python -m app.jobs.worker
# terminal 3: dashboard
cd frontend && pnpm install
echo "NEXT_PUBLIC_DIRECT_API_URL=http://localhost:8000" > .env.local   # large uploads go straight to the API
pnpm dev
```

Open http://localhost:3000 and sign in with the password you hashed. With no password and no admin token set, development mode is open (the dashboard says so under Settings → Integrations).

## 5. Docker

```bash
cp .env.example .env    # fill in as above; DATABASE_URL is set by compose
docker compose up --build
```

Ports are bound to `127.0.0.1` only. The API container runs `alembic upgrade head` on start.

## 6. Tests

```bash
createdb clipper_test
cd backend && uv run pytest -q          # needs ffmpeg and espeak-ng for the generated speech fixture
uv run ruff check app tests
cd ../frontend && pnpm lint && pnpm build
```

Tests never call Claude, OpenAI or any platform; AI decisions are replaced by deterministic fakes.
The local-whisper test is skipped when the model cannot be downloaded.

## 7. Platform apps (when you are ready to publish through the APIs)

| Platform | Where | Redirect URI | Notes |
|---|---|---|---|
| TikTok | developers.tiktok.com → app with Login Kit + Content Posting API | `{API_BASE_URL}/api/oauth/tiktok/callback` | Until TikTok audits the app, posts can only be private (SELF_ONLY). Drafts go to the creator's inbox. |
| Instagram | developers.facebook.com → app with "Instagram API with Instagram Login" | `{API_BASE_URL}/api/oauth/instagram/callback` | Professional account required. Instagram fetches the video from a URL, so `PUBLIC_MEDIA_BASE_URL` must be reachable from the internet (signed, expiring links). |
| YouTube | Google Cloud Console → YouTube Data API v3 + OAuth client | `{API_BASE_URL}/api/oauth/youtube/callback` | Unverified projects upload as private only. Default quota is about 6 uploads per day. |

## 8. Before deploying publicly (requires the owner's go-ahead)

- `ENVIRONMENT=production` (the API refuses to start without `ADMIN_TOKEN`, `ENCRYPTION_KEY` and a sign-in password).
- Serve both apps behind HTTPS and route `/api/*` directly to the API at the reverse proxy (so uploads don't pass through Next.js).
- Use S3-compatible storage with a private bucket, and a managed Postgres with backups.
- Set `CORS_ORIGINS`, `API_BASE_URL`, `WEB_BASE_URL` and `PUBLIC_MEDIA_BASE_URL` to the real hostnames.
