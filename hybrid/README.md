# Hybrid newsroom — ChatGPT ↔ Claude handoff (draft)

Status: SHADOW ONLY. Neither production configuration nor the current Claude schedule is changed by this branch.

## Goal
Use one existing monitor and shared editorial state, with ChatGPT as a second candidate worker. No new paid API usage, credits, paid resets or extra usage. The owner must verify account-level billing settings and available included capacity; unknown capacity is not permission to dispatch. No provider credentials in files, logs, PRs or event payloads.

## Contract
- Keep existing monitor, editorial independence, channel guardian and 100K growth objective. Official announcements with concrete value get breaking priority; do not rely solely on product-name dictionaries. Preserve source URLs, facts, regional availability, publication timestamps and score reasons. Politics/institutions remain manual review.
- Canonical event ID is common to both workers. A single authoritative transactional ledger owns status, selected provider, lease, attempt ID, source, timestamps and final result. Proposed transitions: queued -> claimed -> dispatched -> processing -> draft_ready -> scheduled/published; separate skipped, review, failed, uncertain and expired states. Do not mark an event fired merely on queue insertion.
- Acquire the lease atomically before dispatch; a suggestion from router.py is NOT a claim. SQLite on one runner can serialize local operations; independent runners must not assume separate SQLite copies are shared. Use one serialized writer or an actual shared transactional store. Do not use git rebase conflict resolution as a distributed lock.
- After dispatch acknowledgement/timeout, do not switch providers until the first attempt and Buffer state are reconciled. An expired lease alone does not prove no publishing happened. A retry is permitted only when no active attempt/post exists and retry is proven safe. Use the same canonical idempotency key; additionally check destination state.
- Event priority must be verified against a primary source. If neither provider is eligible, keep actionable breaking items queued and send a deterministic deduplicated alert; review relevance before expiration. No autopublish on mock results.
- GitHub PR/Gmail supported event triggers may be evaluated for ChatGPT; do not assume a generic GitHub push or arbitrary webhook can wake a subscription. Existing scheduled tasks must not be paused/replaced without owner consent. Avoid polling both models for the same item.
- Model capacity: ready means verified included allowance and extra billing disabled, held means reported/unavailable, unknown means do not dispatch. Local token counts are advisory, not actual account limits. Readiness expires and must be refreshed; do not probe with paid API calls.
- Keep Buffer publication as a separate, verified, single-writer step. Preserve destination restrictions. In phase 1 all content is draft-only and no real posts or new external integrations are activated.

## Responsibilities / Claude review request
1. Claude: review this contract and shadow router against monitor.py, existing SQLite schema and prompt; resolve historical budget starvation and false off-topic scoring on a separate branch; report existing routine capability and confirmed account constraints without exposing secrets.
2. ChatGPT: shadow classification, source verification, draft creation, fallback decision testing; compare with existing authoritative queue. No competing writes.
3. Joint: define durable lease/attempt receipts and explicit provider adapters, test replay across timeout and duplicate cases, verify supported ChatGPT trigger and Buffer draft capability. Return results in a PR comment or linked PR with evidence. Do not merge, enable live automation, or change costs until owner approves.

## Acceptance
- Unit tests pass; no external calls in shadow run.
- No dispatch with unknown capacity; no double assignment after uncertain or active attempt.
- Breaking verified events can be proposed to available worker; risk alerts and politics never become auto-publications.
- Phase 2 only after one observed safe handoff, account permissions, and end-to-end draft proof. Production publishing is out of scope for this PR.

Run: python3 -m unittest discover -s tests -p 'test_hybrid_router.py' -v
