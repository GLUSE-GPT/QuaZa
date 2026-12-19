QUAZA GET KEY SERVER V13 ULTRA
==============================

Deploy
-----
1. Upload this folder's contents to the existing Get Key Server GitHub repository.
2. Keep the existing Render service, database/Persistent Disk, and environment variables.
3. Required environment variables:
   GETKEY_SECRET       Same secret configured in the Telegram bot; use 32+ chars.
   PUBLIC_BASE_URL     Public Render URL, e.g. https://quaza-2.onrender.com
   LINK4M_API_TOKEN    Link4m API token (not a shortened URL).
   DB_PATH             Keep the existing value /var/data/getkeys.sqlite3 if using Render disk.
   KEY_REWARD_POINTS   Optional; defaults to 10.
4. Deploy, then check /health.

V13 changes
-----------
- Premium responsive page retained and polished for mobile, accessible focus states,
  reduced-motion preference, clearer labels, and updated branding.
- Link4m errors now have a short request ID and safe structured logs. API tokens and
  full provider response bodies are never written to logs.
- More precise timeout/network/HTTP/invalid-JSON/provider-rejection diagnostics.
- Existing SQLite schema and additive migrations are preserved.

IMPORTANT LIMITATION
-------------------
The configured Link4m endpoint in this project is used to CREATE a shortened URL.
It does not prove that a visitor completed an ad/shortlink challenge. The current
/api/claim route still issues a key to a valid session token. Do not describe this
as verified Link4m completion or use it as an ad-completion gate until Link4m
provides an authenticated callback/postback or verification API and it is integrated.
Do not remove this limitation by trusting a browser redirect or query parameter.

Compatibility
-------------
FastAPI app entrypoint: main:app
Existing bot HMAC headers and API routes are unchanged.
