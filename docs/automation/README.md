# Autopilot: elke dag clips plaatsen

Zo werkt Clipper Studio als alles gekoppeld is. Tijden zijn Nederlandse tijd (Europe/Amsterdam).

## Een dag

1. **Campagne toevoegen (jij, eenmalig per campagne).** Clip Army heeft geen koppeling en de campagnes staan achter je login. Plak de briefing en de links naar de bronvideo's in het dashboard (Campaigns → New). Vink "campaign-released material" aan bij de bronvideo's.
2. **Clips maken (automatisch).** Downloaden, uitschrijven, beste momenten kiezen, knippen (render-instellingen uit PR 3), kwaliteitscontrole en regelcontrole van de campagne. Alleen clips boven de kwaliteitsgrens gaan door; er komen nooit opvulclips.
3. **Inplannen (automatisch).** Elke goede clip krijgt per platform een tijdstip uit het schema van de Growth Engine:

   | | TikTok | Reels | Shorts |
   |---|---|---|---|
   | ma t/m do | 12:30, 19:30 | 19:00 | 17:30 |
   | vr | 12:30, 18:00 | 17:00 | 16:00 |
   | za | 11:00, 20:00 | 11:30 | 12:00 |
   | zo | 10:00, 19:30 | 20:00 | 19:00 |

   Na week 4 schuift ongeveer 20% van de posts naar andere tijden om te leren wat het best werkt (zie `docs/growth`).
4. **Goedkeuren (jij).** Je krijgt de clip op je telefoon (Telegram) met de geplande tijden en de tekst. Tik op **Goedkeuren** of **Afwijzen**. Dat kan ook op de pagina *Goedkeuren* in het dashboard. **Zonder jouw ja wordt er niets geplaatst.** Keur je niet op tijd goed, dan vervalt het tijdstip; keur je later alsnog goed, dan krijgt de clip het volgende vrije tijdstip.
5. **Plaatsen (op het geplande tijdstip).** Per platform kies je in de campagne hoe:
   - **Direct**: het systeem plaatst openbaar via de officiële koppeling. Instagram kan dit meteen. TikTok en YouTube pas als hun goedkeuring van onze app rond is (zie [KOPPELEN.md](KOPPELEN.md)).
   - **Concept (alleen TikTok)**: de clip komt in je TikTok-inbox. Jij opent TikTok, plakt de tekst die je via Telegram krijgt en tikt op plaatsen.
   - **Naar je telefoon**: op het tijdstip krijg je de video met titel en tekst. Jij plaatst hem zelf.
   Standaard: TikTok = concept, Instagram = direct, YouTube = naar je telefoon. Zodra TikTok en YouTube onze app goedkeuren, zet je ze op *direct*.
6. **Clip Army indienen (jij, binnen 3 uur).** Zodra een post live staat krijg je een bericht met de link, de deadline en een knop naar Clip Army. Daarna tik je op **Ingediend**. Na 2 uur krijg je een herinnering als je nog niet hebt ingediend. Bij een concept of een zelf geplaatste post stuur je eerst de link als antwoord op het bericht van die clip; dan start de timer.
7. **Elke ochtend** (08:00) een melding als er voor de komende 2 dagen te weinig goedgekeurde clips gepland staan.

## Waarom Clip Army-indienen nog niet automatisch gaat

Clip Army heeft geen API. Automatisch indienen zou betekenen dat een programma met jouw wachtwoord inlogt op hun site, en dat doen we niet. Indienen kost met de knoppen ongeveer 20 seconden per post. Als Clip Army later een koppeling aanbiedt, voegen we die toe.

## Telegram-opdrachten

- `/plan` toont de komende posts.
- Antwoord met een link op een bericht met `Ref: P-…` om een zelf geplaatste post te registreren.

## Instellingen

- Schema, aantallen en minimale tussentijd: Growth Engine → Config (`/api/growth/config`).
- Per campagne: Campaigns → Settings → *how to post* per platform, en *Autopilot* aan/uit.
