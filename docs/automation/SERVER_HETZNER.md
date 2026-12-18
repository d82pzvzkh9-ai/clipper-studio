# Server huren bij Hetzner

Clipper Studio moet altijd aan staan om op tijd te posten. Een kleine server bij Hetzner (Duitsland/Finland, AVG-proof) is genoeg voor een paar clips per dag.

## 1. Account en server (jij, 15 minuten)

1. Maak een account op hetzner.com/cloud en voeg een betaalmethode toe.
2. *Add server*:
   - Locatie: Nürnberg of Falkenstein.
   - Image: **Ubuntu 24.04**.
   - Type: **gedeelde vCPU met minstens 2 vCPU, 4 GB RAM en 40 GB schijf** (bijv. CX23/CX33 of CPX22; welke beschikbaar is wisselt, prijzen liggen rond € 5 tot € 10 per maand, controleer in de console).
   - SSH-sleutel: voeg je eigen sleutel toe (op je Mac: `cat ~/.ssh/id_ed25519.pub`; heb je er geen, maak er een met `ssh-keygen -t ed25519`). Deel je privésleutel nooit.
3. Noteer het **IPv4-adres**.

## 2. Domein (jij, 5 minuten)

Instagram, YouTube en TikTok eisen een https-adres. Maak bij je domeinbeheerder een **A-record** `clips` → het IPv4-adres (bijv. `clips.jouwnaam.nl`). Geen domein? Dan kan `<ip-met-streepjes>.sslip.io` (bijv. `1-2-3-4.sslip.io`) als tijdelijke oplossing; Meta en TikTok accepteren dat niet altijd.

## 3. Installeren (10 minuten, kopiëren en plakken)

Log in vanaf je Mac: `ssh root@IP-ADRES`, en plak:

```bash
apt-get update && apt-get install -y docker.io docker-compose-v2 git ufw
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
git clone https://github.com/d82pzvzkh9-ai/clipper-studio.git && cd clipper-studio
cp .env.example .env
```

De repository is privé; `git clone` vraagt dan om inloggen. Gebruik een GitHub *fine-grained token* met alleen leesrechten op deze repository als wachtwoord.

Open `.env` (`nano .env`) en vul in:

| Variabele | Waarde |
|---|---|
| `ENVIRONMENT` | `production` |
| `DOMAIN` | `clips.jouwnaam.nl` |
| `API_BASE_URL`, `WEB_BASE_URL` | `https://clips.jouwnaam.nl` |
| `PUBLIC_MEDIA_BASE_URL` | leeg laten |
| `CORS_ORIGINS` | `["https://clips.jouwnaam.nl"]` |
| `POSTGRES_PASSWORD` (nieuwe regel) | een lang willekeurig wachtwoord (`openssl rand -hex 24`) |
| `ADMIN_PASSWORD_HASH` | zie hieronder |
| `ENCRYPTION_KEY`, `SESSION_SECRET` | zie hieronder |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | je eigen sleutels (OpenAI voor snel uitschrijven; zonder gaat het lokaal en traag) |
| `STORAGE_ROOT`, `WORK_DIR` | `/data/storage`, `/data/work` |

Sleutels maken (op de server, na `docker compose build api`):

```bash
docker compose run --rm api python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   # ENCRYPTION_KEY
openssl rand -hex 32                                                                                                  # SESSION_SECRET
docker compose run --rm api python -m app.security hash-password                                                      # ADMIN_PASSWORD_HASH
```

Starten:

```bash
docker compose --profile server up -d --build
```

Open `https://clips.jouwnaam.nl` en log in. Ga daarna verder met [KOPPELEN.md](KOPPELEN.md).

## Onderhoud

- Bijwerken: `cd clipper-studio && git pull && docker compose --profile server up -d --build`
- Logboek: `docker compose logs -f worker bot`
- Back-up van de database: `docker compose exec db pg_dump -U clipper clipper > backup.sql` (bewaar buiten de server). Hetzner-snapshots kosten een paar cent per maand extra.
