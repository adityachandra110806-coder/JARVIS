# How-to notes for owner actions A5, A8, A9, B3 (send), I5, I6, I7 (Claude, 2026-11-28)

These are step lists for actions only **you** can take or approve (G-2 asked for how-to notes, not decisions). Nothing here has been done. Each one starts with the decision it depends on. Audit-folder paths are under `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\`.

---

## A5 — identity method and signing keys
**Decide first:** which method. Common options: (a) an SSH signing key protected by a passphrase; (b) a FIDO2 security key (`ed25519-sk`), where signing needs a physical touch; (c) GPG. (b) is strongest but needs hardware; (a) works today.
**Steps (option a, SSH signing):**
1. In PowerShell: `ssh-keygen -t ed25519 -C "jarvis-signing" -f $HOME\.ssh\jarvis_signing` and set a passphrase.
2. Tell git: `git config --global gpg.format ssh` and `git config --global user.signingkey $HOME\.ssh\jarvis_signing.pub`. Optional: `git config --global commit.gpgsign true`.
3. Add the **public** key to GitHub → Settings → SSH and GPG keys → *New SSH key* → type **Signing key**.
4. Read the fingerprint (`ssh-keygen -lf $HOME\.ssh\jarvis_signing.pub`) and confirm it **out of band** with Javed (in person or by phone), then record it in the decision list.
5. Back up the private key per A8 (encrypted). Never commit it.
**Javed** repeats steps 1–4 on his machine. Branch protection can then require signed commits (a GitHub setting; your decision).

## A8 — encrypted backup (D4-C) — execute or replace
**Decide first:** encrypted container tool. Windows Home has no BitLocker, so the realistic choices are VeraCrypt (DEC-44) or encrypted archives (7-Zip AES-256 with a strong passphrase).
**Steps (VeraCrypt):**
1. Install VeraCrypt from its official site and verify the installer signature.
2. Create a file container or encrypt a dedicated external SSD. Use a long passphrase and store it in your password manager **and** on paper in a safe place.
3. Mount it. Copy in: a fresh `git bundle` of the repo (`git -C C:\Users\DELL\Downloads\jarvis-h0 bundle create <path>\jarvis.bundle --all`), the audit folder, `Downloads\JARVIS-*.md`, and the memory folder `C:\Users\DELL\.claude\projects\C--Users-DELL-Downloads-jarvis-h0\memory\`.
4. Write `SHA256SUMS.txt` (`Get-FileHash -Algorithm SHA256`) and copy that hash list to a **second** medium.
5. Restore test: on another machine if possible (D4-C Q10), mount, run `git clone jarvis.bundle`, and compare hashes.
6. Dismount. Then decide whether to wipe the unencrypted USB copy (E:).

## A9 — copy the T1A hash off this PC
The hash: `46cf458eefd9eb3f5b4e516c784c95f8454b69c639aba49f8713592ec3d8028e` (SHA256-MANIFEST of the preserved T1A gate tree, `evidence-preservation-2026-10-18\t1a-r2-gate4-after-state\`; note `hp-help-2026-10-19\T1A-HASH-NOTE-COPY-OFF-THIS-MACHINE.txt`).
**Steps:** write it on paper **or** send it to yourself from another device (phone notes, email from your phone), check it character by character against `HP-ACTION-PACKET-2026-10-18.md:20`, then mark A9 done in the decision list. Takes minutes.

## B3 — send the external reviewer job post
**Decide first:** B3 (hire) and the channel. The post itself is ready: `hp-help-2026-10-19\D1-REVIEWER-JOB-POST-READY.txt`.
**Before posting:**
1. The post was written for HEAD `b837670`, and master is now `87aaf21` with a new layout. Paths in the post and bundle (`core/audit_log.py` → `01-CORE-ENGINE/core/audit_log.py`) need refreshing, and the review bundle must be rebuilt and re-hashed. I can do this on request.
2. Fill the `[brackets]`. Post only on the channel you choose.
3. Share **no files** until the NDA and SOW are signed (the post's own rule).
4. Record the posting date and channel in the decision list.

## I5 — C: drive cleanup (NO-GO since 2026-10-10)
**Current fact (checked 2026-11-28):** the pagefile is now on **D:** (`D:\pagefile.sys`, about 13.5 GB). The old "14.7 GB pagefile on C:" note is out of date. No `.iso` files are in `C:\` root (others may sit in Downloads or elsewhere; I didn't search).
**If you lift the NO-GO:** (1) list candidates with sizes first (ISOs, installers, old worktrees) and approve the list; (2) never delete `jarvis-audit-2026-09-25\` evidence folders or anything listed in a SHA-256 manifest; (3) for git worktrees, use `git worktree remove` after `git -C <tree> status` shows clean, never a plain folder delete; (4) hibernation: `powercfg /h off` (admin) frees `hiberfil.sys` if you don't use hibernate.

## I6 — DEC-43: elevated list-only listing of the ~1,700 locked folders
**Decide first:** permission to run one elevated, **read-only** listing (no changes).
**Steps:** open an **Administrator** PowerShell and run a listing that writes only to a file, for example
`Get-ChildItem C:\Users\DELL\Downloads\jarvis-h0 -Recurse -Directory -Force -ErrorAction SilentlyContinue | Select-Object FullName | Out-File D:\jarvis-work\logs-2026-11-28\locked-folders-listing.txt`.
Then compare it with a non-elevated listing so the difference shows which folders were locked. Nothing is deleted or changed. The `.worktrees` owner should be identified first (D4-C Q9).

## I7 — claude-code-setup plugin
**Decide first:** install or drop. The install is user-run (memory note `feedback_claude_code_setup_plugin`).
**Steps:** in Claude Code, type `/plugin`, find **claude-code-setup** in the marketplace list, and install it. Then restart the session. If you drop it instead, record I7 as dropped.
