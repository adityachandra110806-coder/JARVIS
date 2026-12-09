# JARVIS phone PWA (UNVERIFIED BUILD)
Plain HTML/JS, no build step. Served by the local API at `/phone/` (no token needed for static files; the token is needed for every `/api/*` call and is pasted once into the page).

LAN access is OFF by default (API binds 127.0.0.1). To enable: set `JARVIS_API_BIND_LAN=1` before `python -m jarvis_platform api`.
RISK: the API then listens on every interface over plain HTTP. Anyone on the LAN who learns the token can chat (start missions) and trip HALT; the token travels in clear text. Use only on a trusted network, or tunnel it (e.g. WireGuard/SSH). There is no un-halt and no autonomy raise over the API, but missions can still be started. The PWA shows approvals read-only.
No icons are shipped (add them to `manifest.webmanifest` before install-to-home-screen prompts work on some browsers).
