# Project Status

**Snapshot:** 2027-01-02, `main` at `4311398` (pull request #4 merged). The live
portal now serves pull request #4 (two-step sign-in is in it). Pull request #5 is not merged yet.

Read this file before doing anything. Update it, and `README.md`, after every change.

## Current state

- **The live site is back up** (2027-01-02). `/readyz` reports the database and Redis ok. Both had
  been off for 4 days (exit 255, as after a server restart) because they had no restart setting.
  Setting added; not deployed yet. `/bff/health` does not check the backend: use `/readyz`.
- Backend tests: 358 pass. Lint passes. Portal: type check, 32 tests and build pass.
- New migrations: `accounts/0003_two_step_and_support`, `campaigns/0007_topup`. Deploying runs them.
- None of the fixes has been tried on a real call.
- A team user guide (Word) and a requirements report (PDF) were given to the owner on 2027-01-02.
  They are kept outside this repository because the guide holds logins.
- Live test data was wiped by the owner on 2027-01-02. The 7 logins and 2 caller IDs were kept; the
  do-not-call list was already empty.
- `/people` has no menu link; it opens only by its address.

## Company checklist (2027-01-02)

| # | Item | State |
|---|---|---|
| 1 | Website down | Fixed 2027-01-02. Deploy the restart setting and enable nginx at start-up so it stays fixed |
| 2 | Two-step sign-in | Built, tried in a browser. On for everyone once deployed |
| 3 | Email | Not needed (IVR works without it). Built, switched off |
| 4 | Support chat | Built, tried in a browser |
| 5 | Help and contact page | Done: Help page and support chat. No support phone or email set |
| 6 | Payment gateway | Not needed for this project (owner, 2027-01-02). Built, stays switched off |
| 7 | Telegram | Not needed (IVR works without it). Built, switched off |
| 8 | Security | Longer codes, per-visitor limits, page policy built. Secret key: owner to change |
| 9 | Backups | Recordings and sounds added; tried with a stand-in for Docker, not on the server |
| 10 | Speed | Tested with 100,000 calls locally: main screens under 0.4 s. Three causes fixed |
| 11 | Own server and company GitHub | Steps in `IVR/deploy/OPERATIONS.md`. Needs the server and the account |
| 12 | Real test calls | Left alone on the owner's instruction |

Also resolved: S3 (attempt limits are now per visitor, if the HTTPS web server passes
`X-Forwarded-For`), O4 (access keys no longer open the portal), O6 (backups).

## Fixed on 2026-12-23 (merged in pull request #1)

- Calls: C1 to C6. A number is dialled once per attempt, live calls are left alone, and
  limits are shared across the organisation.
- Compliance: L1 to L4. Also: editing a contact's number now updates its do-not-call match.
- Features: F1 to F8 and F10. F9 is built but switched off.
- Security: S2. CI lint.

After deploying, check campaign speeds: F8 had been halving the saved `cps_limit`, and
values already halved have to be set back by hand.

"Reproduced" means a test showed the fault. "Read" means it was found in the code only.

## Open issues

### Security (this repository is public, so details are kept out of this file)

- S1. Secrets committed in the past are still in git history. Rotate them. Do not change
  `PHONE_HASH_PEPPER` on a live database without a migration plan: it breaks do-not-call matching.
- S4. HTTPS is back: allow the app to be reached only through it (`WEB_PORT` in `.env`).
- S5. Issue new access codes to everyone before real use.
- S6. Start the company's repository from a clean copy, without this one's history.

### Compliance

- L5. Create Job skips the consent check for up to about 14,000 numbers. Read. Owner to decide:
  enforcing it blocks every number without a consent record.
- L6. `permitted_countries` is never enforced. Reproduced.
- L7. No external do-not-call list is applied until a scrub source is configured. Read.
- L8. Retention deletes our copy of a recording, not the carrier's. Read.

### Features that do not work as described

- F9. Wallet billing is off. Set tariffs and top up wallets, then set `WALLET_BILLING_ENABLED=true`.
- F11. CLI and audio pools pick once per job, not per call. Read.
- F12. The DTMF step delay is ignored. Read.
- F13. Transfer `max_concurrent`, `max_contacts` and per-organisation recording retention are unused. Read.

### Operations

- O1. Two long imports can block the maintenance queue, delaying scheduled stops and recovery. Read.
- O2. Imports over one hour can be run twice (Redis visibility timeout). Read.
- O3. Portal sessions are in memory: every restart signs everyone out. Read.
- O5. CSV uploads go straight to object storage, so its address must be reachable by browsers. Read, not checked on the server.
- O7. `README.md` links to `docs/`, which is git-ignored and missing.
- O8. `KFRS/` is a separate web project inside this repository.

### Never verified on a real call (per `README.md`)

Toll-free routing, the Telnyx call path, live transfer, machine message.

## Next steps

1. Owner: run `systemctl enable nginx` on the server, so it starts again after a reboot.
2. Owner: run the server check: backup, monitor, restart settings. Then change the old secrets (S1)
   and issue new access codes (S5).
3. Team testing (test calls are left alone for now). Team testing is not for real customers. The owner runs all server commands;
   planned: clear test data, then replace all users with simple team accounts.
4. S1: rotate the old secrets and make the repository private. First check how the server
   downloads the code; if it does so without signing in, a private repository stops updates.
5. Owner decisions: L5 (consent), L6 (country limits), F9 (wallet billing).
6. Check campaign speeds (see above).
7. F11 to F13: build or remove.
