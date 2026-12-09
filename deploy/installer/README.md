# Installer (UNVERIFIED BUILD: no installer has ever been built)

## What exists

`build-installer.ps1` can, at most, build a **UI-only** Windows installer: the Tauri desktop
app from `apps/desktop`, packaged with NSIS.

**The installer does not bundle the backend.** The Python side (the daemon and the local API
on 127.0.0.1:8765) is not inside it. A machine that only runs the installer gets a desktop
window that shows OFFLINE, because nothing is listening. Nothing here makes JARVIS "work on
clean Windows".

## What the script does

1. Checks prerequisites first and stops with the complete list of what is missing:
   - `apps\desktop\src-tauri\icons\icon.ico` (missing in the repo; the owner must supply the
     artwork, the script does not invent one);
   - Rust (`cargo`, `rustc`) and Node (`node`, `npm`) on PATH;
   - `apps\desktop\node_modules` (run `npm ci` yourself; the script installs nothing);
   - the `-UiOnly` switch, which acknowledges that the backend is not bundled.
2. Refuses unless HEAD is an ancestor of `origin/master` and the tree is clean (owner rule:
   installers only after merges).
3. Runs `npx tauri build --bundles nsis` and copies the result to `dist\`.
4. Signs it only if `JARVIS_SIGN_CERT_THUMBPRINT` is set (placeholder for the owner's
   certificate); otherwise it warns UNSIGNED.

`.\build-installer.ps1 -CheckOnly` runs step 1 only (exit 0 = present, 1 = missing).
On the builder host it reports the icon, Rust and node_modules as missing. Steps 2-4 have
never been executed.

## Not done

- Bundling the Python backend (pinned PyInstaller or pinned embeddable Python with a
  SHA-256), registering it as a Tauri sidecar and starting it from the app. An earlier draft
  ran PyInstaller but never put the output into the installer; that step was removed.
- Windows paths for the runtime: the kernel defaults are `/srv/jarvis` and `/etc/jarvis/HALT`.
- Windows service / autostart.
- Code signing (waits for the owner's certificate and for the merges).
- The phone page assets.
- On Windows the kernel reports ADVISORY (no root-owned HALT), so the strict preflight refuses
  to run missions there in any case. Enforcement needs Linux (server, VM or WSL2).
