# Clipper Studio

An AI clipping workstation for Clip Army campaigns. It reads a campaign briefing into a strict rulebook, finds the strongest moments
in approved long-form videos, renders vertical clips with subtitles and speaker tracking, checks each clip independently,
writes compliant captions, and publishes through the official TikTok, Instagram and YouTube APIs, or builds a package for manual upload.

It never invents campaign rules: anything missing, unclear or contradictory blocks the campaign until you resolve it.
A clip that fails QC or compliance is never published.

- **Set up:** [SETUP_INSTRUCTIONS.md](SETUP_INSTRUCTIONS.md)
- **How it works:** [TECHNICAL_ARCHITECTURE.md](TECHNICAL_ARCHITECTURE.md)
- **Status:** [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) · [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) · [KNOWN_ISSUES.md](KNOWN_ISSUES.md)
- **Growth Engine research and plan:** [docs/growth/](docs/growth/)
- **Autopilot (daily posting, approval per clip, Clip Army deadline):** [docs/automation/](docs/automation/) (Dutch)
- **Original plan:** [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)

Stack: FastAPI, PostgreSQL (data and job queue), FFmpeg, OpenCV, Whisper, Claude, Next.js 16 with Tailwind.
