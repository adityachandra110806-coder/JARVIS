# JARVIS phone PWA (UNVERIFIED BUILD)
Plain HTML/JS, no build step. Served by the local API at `/phone/` (no token needed for static files; the token is needed for every `/api/*` call and is pasted once into the page).

LAN access is OFF and cannot be turned on yet: the API binds 127.0.0.1 only, and `JARVIS_API_BIND_LAN` is REFUSED until the API serves HTTPS (owner decision 2026-12-10). To use the phone today, tunnel to the laptop (for example WireGuard or SSH port forwarding).
Why: over plain HTTP the token would travel in clear text, so anyone on the network could chat (start missions) or trip HALT. HTTPS support is a future change.
No icons are shipped (add them to `manifest.webmanifest` before install-to-home-screen prompts work on some browsers).
