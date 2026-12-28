# Project Status

**Snapshot:** 2026-12-28, branch `main`. Pull requests #1 and #2 are merged. The owner reports
that the code is now on the live server.

Read this file before doing anything. Update it, and `README.md`, after every change.

## Current state

- Backend tests: 322 pass, 38 of them new in `IVR/tests/test_audit_fixes.py`. Lint passes.
- Portal: not changed; type check, 24 tests and build passed on `c383296`.
- New migration: `contacts/0003_contact_unique_unless_erased`. Deploying runs it.
- New setting: `WALLET_BILLING_ENABLED`, off by default.
- None of the fixes has been tried on a real call.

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
- S3. Sign-in attempt limits are shared by everyone behind the portal. Read.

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
- O4. Keys limited to certain addresses may be refused at portal sign-in. Read.
- O5. CSV uploads go straight to object storage, so its address must be reachable by browsers. Read, not checked on the server.
- O6. Database backups do not include recordings or uploaded audio. Read.
- O7. `README.md` links to `docs/`, which is git-ignored and missing.
- O8. `KFRS/` is a separate web project inside this repository.

### Never verified on a real call (per `README.md`)

Toll-free routing, the Telnyx call path, live transfer, machine message.

## Next steps

1. Make one test call on each carrier and one to a toll-free number, then hand over to the
   team for testing. Team testing is not for real customers. The owner runs all server commands;
   planned: clear test data, then replace all users with simple team accounts.
2. S1: rotate the old secrets and make the repository private. First check how the server
   downloads the code; if it does so without signing in, a private repository stops updates.
3. Owner decisions: L5 (consent), L6 (country limits), F9 (wallet billing).
4. Check campaign speeds (see above).
5. F11 to F13: build or remove.
