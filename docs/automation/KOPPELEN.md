# Koppelen: wat jij één keer moet doen

Je logt overal zelf in. Wachtwoorden deel je met niemand; het systeem bewaart alleen de sleutels die de platforms na jouw inlog geven, versleuteld.

Doe eerst de server ([SERVER_HETZNER.md](SERVER_HETZNER.md)), want de koppelingen hebben het webadres van je server nodig. Hieronder staat `JOUWDOMEIN` voor dat adres, bijvoorbeeld `1-2-3-4.sslip.io` of je eigen domein.

## 1. Telegram (telefoonmeldingen), 5 minuten

1. Open Telegram en zoek **@BotFather**. Stuur `/newbot`, kies een naam (bijv. *Clipkoning Studio*) en een gebruikersnaam die op `bot` eindigt.
2. BotFather geeft een **token**. Zet die op de server in `.env` als `TELEGRAM_BOT_TOKEN=`.
3. Start de bot (`docker compose up -d bot`), open je nieuwe bot in Telegram en stuur `/start`. Hij antwoordt met je **chat-id**. Zet die in `.env` als `TELEGRAM_CHAT_ID=` en herstart: `docker compose up -d`.
4. Stuur nog eens `/start`. Antwoordt hij "Gekoppeld", dan werkt het. Alleen jouw chat kan clips goedkeuren.

## 2. Instagram (@clipkoning.official), 20 minuten

Werkt meteen, zonder goedkeuring door Meta, omdat jij beheerder van de app bent en alleen je eigen account gebruikt.

1. Instagram-app → Instellingen → *Accounttype en hulpmiddelen* → **Overstappen op professioneel account** → *Creator*. Een Facebook-pagina is niet nodig.
2. Ga naar developers.facebook.com, log in, kies **Mijn apps → App maken** → type *Business* (of "Overig"), en voeg het product **Instagram** toe → *API setup with Instagram login*.
3. Bij *Business login settings*: zet als redirect-URL `https://JOUWDOMEIN/api/oauth/instagram/callback`.
4. Bij *Roles → Instagram testers* voeg je **clipkoning.official** toe, en accepteer je de uitnodiging in Instagram (Instellingen → Websitemachtigingen → Apps en websites → Uitnodigingen voor testers).
5. Kopieer **Instagram app ID** en **app secret** naar `.env`: `META_APP_ID=` en `META_APP_SECRET=`. Herstart.
6. Dashboard → **Publishing** → *Connect Instagram* → log in als clipkoning.official.

## 3. YouTube (@clipkoning.official), 20 minuten + wachten op Google

Zonder controle door Google komen uploads via de koppeling alleen **privé** online. Daarom staat YouTube standaard op *naar je telefoon* tot de controle rond is.

1. Ga naar console.cloud.google.com, maak een project (*Clipper Studio*), en zet **YouTube Data API v3** aan (APIs & Services → Library).
2. *OAuth consent screen*: type *External*, vul naam en je e-mail in, voeg jezelf toe als testgebruiker, en publiceer de app ("In production") zodat de koppeling niet na 7 dagen verloopt.
3. *Credentials → Create credentials → OAuth client ID* → type *Web application*, redirect-URL `https://JOUWDOMEIN/api/oauth/youtube/callback`.
4. Zet **Client ID** en **Client secret** in `.env`: `GOOGLE_CLIENT_ID=` en `GOOGLE_CLIENT_SECRET=`. Herstart.
5. Dashboard → **Publishing** → *Connect YouTube* → kies het kanaal clipkoning.official.
6. Vraag de controle aan via het formulier *YouTube API Services – Audit and Quota Extension*: https://support.google.com/youtube/contact/yt_api_form. Gebruik de tekst hieronder. Duurt meestal enkele weken.
7. Goedgekeurd? Zet in elke campagne YouTube op *Public post through the API*.

**Tekst voor het formulier (Engels):**

> Clipper Studio is a private, single-user tool. It uploads short vertical clips that I edit from podcast material I am licensed to use through Clip Army campaigns to my own channel @clipkoning.official. I approve every clip by hand before it is scheduled. It uses videos.insert (about 1 to 2 uploads per day) and videos.list to read my own videos' status and statistics. No other users, no data sharing, no automated engagement.

## 4. TikTok (@imperiumtycoon), 30 minuten + wachten op TikTok

Zonder controle door TikTok mag de koppeling alleen **privé** plaatsen. Daarom staat TikTok standaard op *concept*: de clip komt in je TikTok-inbox en jij tikt op plaatsen. Of de concept-route vóór de controle al werkt, testen we met je eerste clip; zo niet, dan zet je TikTok op *naar je telefoon*.

1. Ga naar developers.tiktok.com, log in, maak een app (*Clipper Studio*, categorie *Utility/Tools*).
2. Voeg de producten **Login Kit** en **Content Posting API** toe; zet bij Content Posting *Direct Post* aan.
3. Redirect-URL: `https://JOUWDOMEIN/api/oauth/tiktok/callback`. Scopes: `user.info.basic`, `video.upload`, `video.publish`, `video.list`.
4. Vul de verplichte velden in (website: `https://JOUWDOMEIN`, privacy- en gebruiksvoorwaarden-URL). Dien de app in ter beoordeling.
5. Zet **Client key** en **Client secret** in `.env`: `TIKTOK_CLIENT_KEY=` en `TIKTOK_CLIENT_SECRET=`. Herstart.
6. Dashboard → **Publishing** → *Connect TikTok* → log in als imperiumtycoon.
7. Na goedkeuring van de app: vraag de **Direct Post audit** aan in het developer-portaal. Na goedkeuring zet je TikTok op *Public post through the API*.

Let op: TikTok geeft apps voor eigen gebruik niet altijd een audit. Wordt die geweigerd, dan blijft de concept-route over (één tik per post).

## 5. In elke campagne

Campaigns → campagne → **Settings**: kies per platform het account en *how to post*, en laat **Autopilot** aan.

## Checklist

- [ ] Server draait en `https://JOUWDOMEIN` opent het dashboard
- [ ] Telegram antwoordt "Gekoppeld"
- [ ] Instagram gekoppeld
- [ ] YouTube gekoppeld, controle aangevraagd
- [ ] TikTok gekoppeld, app en audit aangevraagd
- [ ] Eerste campagne toegevoegd
