# Installer (UNVERIFIED BUILD, script never run)
`build-installer.ps1` builds (1) the Python runtime bundle (PyInstaller; embeddable Python is a stub), (2) the Tauri NSIS installer from `apps/desktop`, (3) signs it if `JARVIS_SIGN_CERT_THUMBPRINT` is set (placeholder for the owner's certificate; otherwise warns UNSIGNED).
It REFUSES to run unless HEAD is an ancestor of `origin/master` and the tree is clean (owner rule: installers only after merges).
Gaps: no pinned embeddable-Python URL/hash; the bundle does not yet include the apps/phone assets or a service/autostart definition; the Tauri side must expose a sidecar config pointing at the bundled `jarvis-platform.exe api`.
