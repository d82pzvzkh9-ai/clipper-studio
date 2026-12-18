# Server huren bij Hetzner

Clipper Studio moet altijd aan staan om op tijd te posten. Een kleine server bij Hetzner (Duitsland/Finland, AVG-proof) is genoeg voor een paar clips per dag.

## 1. Account en server (jij, 15 minuten)

1. Maak een account op hetzner.com/cloud en voeg een betaalmethode toe.
2. *Add server*:
   - Locatie: Nürnberg of Falkenstein.
   - Image: **Ubuntu 24.04**.
   - Type: **gedeelde vCPU met minstens 2 vCPU, 4 GB RAM en 40 GB schijf** (bijv. CX23/CX33 of CPX22; welke beschikbaar is wisselt, prijzen liggen rond € 5 tot € 10 per maand, controleer in de console).
   - SSH-sleutel: niet nodig; je kunt de *Console* in Hetzner gebruiken.
3. Noteer het **IPv4-adres**.

## 2. Installeren (automatisch)

Bij het aanmaken van de server open je **Cloud config** en plak je de inhoud van [`deploy/cloud-init.yaml`](../../deploy/cloud-init.yaml), met daarin ingevuld:

- `ADMIN_PASSWORD`: het wachtwoord voor je dashboard (minstens 10 tekens).
- `ANTHROPIC_API_KEY`: sleutel van console.anthropic.com (API Keys → Create key).
- `OPENAI_API_KEY`: optioneel, voor snel uitschrijven (platform.openai.com). Leeg = langzamer lokaal uitschrijven.
- `GITHUB_TOKEN` (alleen zolang de code privé is; of gebruik `CODE_URL` met een openbare downloadlink naar clipper-studio.tar.gz): github.com → Settings → Developer settings → *Fine-grained tokens* → Generate. Repository access: alleen `clipper-studio`. Permissions: *Contents: Read-only*. Zo kan de server de code ophalen.

Na ongeveer 10 minuten staat Clipper Studio op `https://<ip-met-streepjes>.sslip.io` (bijv. `https://1-2-3-4.sslip.io`), met een gratis https-certificaat. Alle andere geheime sleutels maakt de server zelf aan. Wil je later een eigen domein, zet dan een A-record naar het IP-adres en voer uit: `/opt/clipper-studio/deploy/set-env.sh DOMAIN clips.jouwnaam.nl` (en hetzelfde voor `API_BASE_URL` en `WEB_BASE_URL` met `https://`).

Een instelling later toevoegen (bijv. de Instagram-sleutels) doe je in de *Console* van de server in Hetzner (het `>_`-icoon), met:

```bash
/opt/clipper-studio/deploy/set-env.sh META_APP_ID 1234567890
```

Wat er bij de installatie gebeurde staat in `/var/log/clipper-install.log`.

## Onderhoud

- Bijwerken: `cd /opt/clipper-studio && git pull && docker compose --profile server up -d --build`
- Logboek: `docker compose logs -f worker bot`
- Back-up van de database: `docker compose exec db pg_dump -U clipper clipper > backup.sql` (bewaar buiten de server). Hetzner-snapshots kosten een paar cent per maand extra.
