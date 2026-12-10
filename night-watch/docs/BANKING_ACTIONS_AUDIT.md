# Banking Actions audit

Scope: `night-watch` in RuetByteCity. This is an inspection and implementation proposal.

## Sources and verification

- [Problem Statement](../Night_Watch_Problem_Statement.pdf), especially §§2, 5–10, 12 and 14. Governs the HTTP contract, state, ordering and money effects.
- [Rule Language](../Night_Watch_Rule_Language.pdf), especially §§1.1–1.8 and 2. Governs compilation, evaluation inputs, history and facts.
- [Night 0](../Night_Watch_Night_0.json), P-03. Use the expected responses as a replay fixture and follow the wave metadata for dispatch order. All three requested artifacts were available and read. They are local untracked files in the inspected checkout.
- Reviewed every Python module and test, both READMEs, dependencies, and ignore configuration. Code findings and test coverage below are from static inspection. The available Python command resolves to a Windows app alias and the checkout has no virtual environment, so the existing suite was not executed during this audit.

## Current architecture

```mermaid
flowchart LR
    grader["Night Watch grader"] --> routes["FastAPI GET /health and POST /decide"]
    routes --> eventModel["Demo transaction validation"]
    eventModel --> processor["EventProcessor with one process-wide lock"]
    startup["FastAPI lifespan and hard-coded thresholds"] --> parser["Amount rule parser and compiler"]
    parser --> engine["First-matching amount rule"]
    processor --> engine
    engine --> processor
    processor --> banking["prepare_hold"]
    banking --> hold["Five-minute hold marker"]
    processor --> state["In-memory snapshot: sessions, event responses and hold markers"]
    hold --> state
    processor --> response["Lowercase decision response"]
```

## Existing module map

| Files | Behavior observed |
| --- | --- |
| `app/main.py`, `app/api/routes.py` | A fresh in-memory processor per lifespan. `GET /health` returns the official health body. `POST /decide` accepts demo transactions only and maps two conflicts to FastAPI `detail` bodies. FastAPI also exposes its framework documentation routes. |
| `app/models/event.py`, `response.py`, `session.py` under `app/models/` | Strict demo event with `event_id`, BDT and positive integer `amount_minor`, with unknown fields rejected. Frozen decision model containing one lowercase field. Session holds one account ID and an arrival-order tuple of event IDs. No account, balance or ledger model. |
| `app/services/event_processor.py`, `session_manager.py`, `sequence_manager.py`, `history_manager.py` | One lock serializes processing. An identical demo event returns the saved response. New events append to an implicitly created one-account session. A single assignment publishes session, event and hold changes. Despite retaining individual event payloads, the application does not compute historical facts from them. |
| `app/services/banking_engine.py`, `hold_manager.py` | `prepare_hold` creates a marker with a five-minute monotonic expiry. The marker contains only `expires_at`. `is_hold_active` computes timer-based inactivity when queried and leaves the record in memory. The API does not use it to resolve money. The current tree has no freeze module or ledger. |
| `app/services/feature_engine.py`, `rule_parser.py`, `rule_compiler.py`, `rule_engine.py` | Extracts the integer minor-unit amount, validates hard-coded threshold dictionaries, rejects duplicate priorities, sorts, and returns the first matching outcome. No English compiler, AI client, keyword evaluation, live ruleset or facts response. The specification permits either a parser or an AI-assisted compiler. |
| Package `__init__.py` files and `tests/__init__.py` | Application package metadata only. Tests share a demo transaction fixture. |
| `tests/test_api.py`, `test_events.py`, `test_banking.py`, `test_concurrency.py`, `test_features.py`, `test_rules.py` under `tests/` | Cover the demo schema, duplicate and conflict behavior, arrival-order state, restart reset, marker timing, failed snapshot publication, simultaneous marker creation, minor units and thresholds. See the test plan for gaps. |
| `requirements.txt`, `README.md`, `../README.md`, `.gitignore` | FastAPI, Pydantic ≥2, Uvicorn, pytest and HTTPX. No database or AI SDK declared. Single-worker, in-memory operation documented. Environment files, virtual environments and caches ignored. No checked-in runtime configuration or deployment manifest was found. |

## Requirements map

Status describes the current checkout. **PARTIALLY_IMPLEMENTED** means a usable piece exists. **INCORRECT** means existing behavior conflicts with the official contract. **NOT_APPLICABLE** denotes functionality outside the official scope.

| Requirement and authority | Status | Evidence or gap |
| --- | --- | --- |
| Health endpoint returns HTTP 200 and `{"status":"ok"}` (Problem §5) | IMPLEMENTED | `routes.health` and an API test. |
| Process all official event types through `POST /decide` (Problem §§5, 7) | INCORRECT | Demo fields are required and official fields are rejected. Night 0 SESSION_START is incompatible with the existing request model. |
| Official validation, ignored extra fields, exact 400/409 error codes, invalid 400 events leave state and seq untouched (Problem §§7.2, 8.4) | INCORRECT | FastAPI uses 422 for demo validation and returns `detail` on conflicts. Unknown sessions are implicitly created. No configured account lookup or stale-seq handling. |
| Night isolation, configuration and account opening balances (Problem §§2, 6, 7.7, 10.1) | PARTIALLY_IMPLEMENTED | Sessions exist, but one account is bound to a session and event/hold IDs are globally keyed. No start/end handling or config. |
| Process by `seq`, buffer gaps, honor `gap_timeout_ms`, reject skipped late events, and respond synchronously (Problem §§5–7, 8.4, 12) | MISSING | Appends in lock-acquisition order, with no official sequence tracking or gap handling. `received_at` is metadata and does not drive sequencing or pipeline decisions. |
| Identical duplicate returns original status and full response even after later events and ruleset updates (Problem §§6, 11, Rule Language §1.8) | PARTIALLY_IMPLEMENTED | Demo success cached by global `event_id`. Official identity is `(session_id, seq)`. No full response/status, 422 compilation replay, or live ruleset changes. |
| Same sequence with a different payload returns 409 `PAYLOAD_MISMATCH` (Problem §8.4) | PARTIALLY_IMPLEMENTED | Demo returns a 409 for a changed validated event with the same ID. Identity, comparison inputs and error body need official handling. |
| Official amounts and financial state use integer whole Taka (Problem §§7.4, 8.2, 10.1) | INCORRECT | Strict integers exist, but input and threshold domain are minor units. There are no account balances or postings. |
| Credit salary and remittance, including frozen accounts, return APPROVE/NONE without rules (Problem §§10.1–10.2) | MISSING | No inbound event or account state. |
| Money-out precedence: freeze, then funds, then live rules, then capacity, FREEZE and posting (Problem §10.2) | MISSING | Amount-rule evaluator is always called for accepted demo events. No freeze or funds gates. System declines require empty matches and actions. |
| APPROVE debits sender, DECLINE leaves balances unchanged, report available `balance_after` (Problem §§8.2, 10.1–10.2) | MISSING | Only a decision string is returned. |
| HOLD reserves funds and reduces sender available balance immediately (Problem §§10.1–10.2) | INCORRECT | Returns a demo hold but stores only a timestamp. Later decisions are unaware of reserved funds. |
| Approved INTERNAL transfer credits configured receiver immediately. Held INTERNAL credits only on LEGIT (Problem §§7.4, 8.4, 10.1, 10.4) | MISSING | No rail, receiver, or paired balance update. External transfers receive no simulated local counterparty credit. |
| Capacity counts only final HOLDs by Dhaka clock hour of event `ts` (Problem §10.3) | MISSING | No counter or event timestamp. Use a dated Dhaka hour bucket within the session. |
| Capacity exhaustion downgrades HOLD to APPROVE with only `HOLD_CAPACITY_EXCEEDED`, preserves matches, and applies normal APPROVE effects (Problem §§10.2–10.3) | MISSING | No capacity check, reason or matches. |
| Resolution never restores capacity in the original hour (Problem §10.3) | MISSING | No issuance count or resolution. |
| FRAUD releases an open prior HOLD, restoring exactly its reserved amount (Problem §10.4) | MISSING | No verdict events or state transitions. |
| LEGIT captures an open prior HOLD, with no second sender available-balance debit (Problem §10.4) | MISSING | No reservation to capture. |
| Repeated verdicts and verdicts for non-HOLD, resolved, unprocessed, skipped, future or non-money references have no further financial effect (Problem §10.4) | MISSING | No `ref_seq` processing. Verdicts return the non-money ACK. |
| FRAUD on an earlier processed TRANSFER marks its payee in the night even if the original decision was APPROVE or DECLINE (Problem §10.4, Rule Language §§1.5, 2) | MISSING | No payee state. A FRAUD verdict after capture can confirm the payee without undoing the prior financial transition. |
| Apply FREEZE only on final DECLINE if a matched DECLINE rule requested it. Report one action (Problem §10.2) | MISSING | No rule freeze flag, action or state. |
| FREEZE lasts the rest of the simulated night and cannot be undone (Problem §10.5) | MISSING | No night or freeze lifecycle. |
| Frozen accounts may receive funds, and later money-out declines before funds or rules (Problem §§10.1–10.2, 10.5) | MISSING | No inbound handling or freeze gate. Internal receiver credits also have no freeze gate in the specified pipeline. |
| Open holds do not automatically expire in the official flow (Problem §§10.1, 10.4) | INCORRECT | Five-minute inactivity behavior is wired to app-created markers and tested. No timer-driven posting currently occurs, because there is no ledger. The official mechanics define resolution by verdict, with no TTL, scheduled release or session-end settlement rule. |
| Automatic production expiry endpoint, worker or refund (Problem §§5, 10) | NOT_APPLICABLE | The official API and hold policy contain no such operation. |
| Expiry-related simulation for test coverage (assigned scope, test-only) | PARTIALLY_IMPLEMENTED | A fake clock tests the demo TTL. Replace production-facing TTL expectations with tests for elapsed time and overnight boundaries without automatic release. Keep any illustrative countdown confined to test code and disconnected from ledger state. |
| Live English rules at start and update, deterministic typed evaluation, fact reporting (Problem §§8–10, Rule Language §§1–2) | PARTIALLY_IMPLEMENTED | Deterministic demo evaluation exists. No translation, official AST, live version, evaluation metadata or keyword facts. Equal priorities are legal and sort by ID. |
| Ruleset compilation success/failure and retry contract (Rule Language §1.8) | MISSING | No start/update compilation. ACK on success. Cache HTTP 422 and consume seq on failure. Failed start still initializes config/accounts with default-only evaluation. Failed update retains the previous ruleset. |
| Official response, non-money ACK, rule facts and monetary explanation (Problem §§8.1–8.3) | INCORRECT | Only lowercase demo decisions. No action, reasons, matches, balance, facts or explanation. ACK has NONE and empty matches/actions, with no balance required. |
| Atomic balance, hold, freeze, capacity and retry publication under concurrency (Problem §§2–3, 10, 12) | PARTIALLY_IMPLEMENTED | Single-process lock and snapshot already protect demo writes. No financial state to protect. App-level lock serializes unrelated nights and no state is shared among workers. |

## Banking calculation audit

Let `S` and `R` be sender and internal receiver available balances before the operation and `A` be the positive whole-Taka amount. Use these as available-balance equations. A separate posted-balance representation, if chosen, must reconcile as posted balance minus all open outgoing reservations.

| Operation | Correct available balance effect |
| --- | --- |
| Salary or remittance to account with balance `S` | `S + A`, even when frozen. |
| APPROVE external money-out | Sender `S - A`. No local receiver posting. |
| APPROVE INTERNAL or HOLD downgraded to APPROVE | Sender `S - A`. Add `A` to the receiver if INTERNAL. |
| HOLD at issuance | Sender `S - A`. Receiver stays at `R`. Consume one hourly slot. |
| FRAUD on open HOLD | Add `A` to the sender's then-current available balance. Receiver unchanged. Hourly count unchanged. |
| LEGIT on open HOLD | Sender's then-current available balance unchanged. Close the reservation as captured and add `A` to the INTERNAL receiver. Hourly count unchanged. |
| DECLINE, or verdict without an open prior HOLD | No monetary change. FRAUD payee confirmation is a separate state effect. |

The threshold conversion in the demo README is internally consistent for its minor-unit contract. The calculation defect is the absent ledger effect plus the incompatible input unit. Example: with sender 80,000 and receiver 10,000, holding an INTERNAL 15,000 leaves 65,000 and 10,000. LEGIT leaves 65,000 and **25,000**. FRAUD on the original open hold instead leaves **80,000** and 10,000. A second sender debit on capture would incorrectly produce 50,000. For sufficient funds the condition is `available >= amount`, including equality.

**Night 0 checkpoint.** Session S-014 opens A-113 at 80,000 Taka, configured for five holds per clock hour. The out-of-order wave delivers seq 4 before 3. Seq 5 changes the ruleset. Seq 6 is an external NPSB transfer of 15,000. The correct response has HOLD, ACCOUNT_TAKEOVER, matched rule R-ATO-03, no actions and balance 65,000. Its rule facts include two failed logins from prior history, 15 minutes since SIM swap, a new payee and zero previous outgoing payments in the 10-minute window. Seq 7 returns ACK. Night 0 does not demonstrate verdicts, capacity exhaustion, expiry, receiver credits or an applied freeze.

## Data flow and integration plan

```mermaid
flowchart LR
    api["POST /decide with official event envelope"] --> order["Per-night sequence and response replay"]
    order --> dispatch["Dispatch the next valid event"]
    dispatch --> compiler["Compile English on SESSION_START or RULES_UPDATE"]
    compiler --> rules["Validated typed ruleset for the night"]
    dispatch --> banking["Banking prechecks and verdict handling"]
    banking --> facts["Pre-event balance, prior history and confirmed payees"]
    rules --> evaluator["Deterministic evaluator"]
    facts --> evaluator
    evaluator --> apply["Capacity, FREEZE and money effects"]
    banking -->|"Credit, early decline or verdict"| apply
    dispatch -->|"Other accepted event"| commit
    apply --> commit["Atomically commit the night state and cache the response"]
    rules --> commit
    commit --> reply["Return saved HTTP status and body"]
```

1. **API and sequencing.** The API validates the official event and errors, then passes session ID, seq, type, event timestamp and typed event data to the sequence manager. Handle replay before any mutation. Serve the original status/body for identical deliveries and reject same-slot mismatches and stale slots per §8.4. Use a wait clock for missing-seq deadlines and event `ts` for features and capacity. Preserve original responses after later verdicts, balance changes and ruleset updates. Keep gaps local to a night and let waiting requests release the lock so earlier seqs can arrive.
2. **State and banking.** Pass each accepted event and the current night state into banking. Store account identity and available balance, per-account freeze state, holds keyed by original seq with sender, amount, receiver for INTERNAL and OPEN/RELEASED/CAPTURED status, and cumulative issued holds per dated Dhaka clock hour. Preserve history and initial decisions independently of the hold's current status. Verdict processing reads backward within the same night and uses the original stored transfer to confirm the payee. Return a complete proposed state change and response metadata to the processor.
3. **Compiler and evaluator.** Give the compiler only the official English ruleset plus the keyword definitions needed for translation. An AI-assisted implementation may emit a typed condition tree and outcome, with local validation before activation. The compiler needs no mutable account state or transaction memo and performs no ledger writes. The deterministic evaluator consumes a compiled ruleset and an event/fact context, and returns a candidate decision, ordered matched IDs, reasons, matched DECLINE freeze signal and facts for the response. The feature context reads prior accepted history, pre-event available funds, Dhaka event hour and confirmed payees. Retain every valid processed prior event relevant to facts, including declines and events before the active ruleset. Reflect the keyword table's current-event inclusion per feature and emit applicable missing facts as null.
4. **Evaluation and publication.** Skip disabled rules, sort by priority then ID, implement typed conditions and stop only after a matching stop rule. Return all defined built-in and feature values referenced by enabled rules for events reaching the engine, with absent values represented as specified. Keep capacity and system outcomes in the banking stage. Atomically publish balance changes, hold state, hourly usage, freeze, history, rule activation and cached HTTP response as applicable. Retain the configured default-only mode after a failed startup compile and the previous active ruleset after a failed update.
5. **Specification points for confirmation.** The supplied PDFs describe evaluation order, stop behavior, ordered output and the freeze predicate. They do not explicitly define how conflicting decisions from multiple continuing matches combine or whether identical matched reasons are repeated or deduplicated. Night 0 has one matching rule on its money event. Seek organizer clarification or an official example before implementing aggregation. Neither a five-minute timer nor a session-end bulk release is specified.

### Duplicate processing, races and inconsistent state

| Risk | Current behavior and required guard |
| --- | --- |
| Cross-night identity collision | Global demo event IDs collide across sessions. Namespace response and hold identity by night and sequence. Account IDs and confirmed-payee facts are night-local. |
| Concurrent duplicate or lost HTTP response | A single demo processor replays success. Join pending same-seq work and commit the exact response with the effect. Different requests referring to one hold also require independent hold-level transition protection. |
| Two debits or reservations competing for funds | Current demo cannot observe the competition. Funds check and debit or reservation need the same commit boundary. |
| Two simultaneous candidate HOLDs for the last slot | Use the same commit boundary for capacity check, final decision, issuance count and reservation. Never compute capacity from the number of currently open holds. |
| Opposing or concurrent analyst verdicts | Only the first valid terminal transition may change balances. Record each accepted verdict response and commit payee facts consistently with the verdict's position. |
| Partial INTERNAL transfer, failed response construction, or crash between effect and cache | Keep both account changes and the response in the same atomic publication. Current copy-on-write protects the demo against pre-publication exceptions, but process restart loses all state. Multiple workers require shared transactional state if adopted. |
| Freeze, rule update or missing seq races | Apply in accepted seq order. A later outgoing request must see a committed earlier freeze, and a later evaluation must see only the latest successfully activated ruleset. Pending work in one night must not delay another night's ordered progress. |
| Unbounded growth and serial contention | Global locking and per-event dictionary copies increase latency as state grows. Establish per-night synchronization and test the official 8-second response budget, including compiler time and gap waits. The existing one-worker deployment is a documented operating constraint. |

## Recommended implementation order and exact files

Paths are relative to `night-watch/`. Proposed module names below are an architectural choice for the approval phase. Existing production files have not been edited.

1. **Official API and night identity.** Modify `app/models/event.py`, `app/models/response.py`, `app/models/session.py`, `app/api/routes.py`, `app/main.py`, `app/services/session_manager.py`, `app/services/sequence_manager.py`, `app/services/history_manager.py` and `app/services/event_processor.py`. Implement official parsing, replay, sequencing, start/end, errors and atomic per-night state publication.
2. **Financial state and actions.** Add `app/models/account.py` for account and balance state. Modify `app/models/session.py`, `app/services/banking_engine.py`, `app/services/hold_manager.py`, and `app/services/event_processor.py` for postings, held funds, capacity, capture/release, freeze, payee confirmation and session scoping. Exercise this layer with deterministic rule outputs before connecting the compiler.
3. **Rules integration.** Modify `app/services/rule_parser.py`, `app/services/rule_compiler.py`, `app/services/rule_engine.py`, `app/services/feature_engine.py`, `app/services/event_processor.py` and `app/main.py` for translated rules, feature context and ordered rule activation. Update `requirements.txt` only if the selected compiler or clock implementation requires a new dependency.
4. **Tests and operating instructions.** Modify `tests/__init__.py`, `tests/test_api.py`, `tests/test_events.py`, `tests/test_banking.py`, `tests/test_concurrency.py`, `tests/test_features.py`, `tests/test_rules.py` and `README.md`. Add `tests/test_night_0.py` for official fixture replay. Update the README's demo schema, TTL and thresholds to match the implemented official behavior.

## Test plan

| Target | Required cases |
| --- | --- |
| Banking calculations | Opening balances, inbound credits, exact funds boundary, insufficient funds, outgoing debits, decline invariance, reservations blocking overspend, immediate internal APPROVE credit, and no local credit for an external payee. |
| HOLD and verdicts | Reserve once, FRAUD releases once, LEGIT captures once, held INTERNAL credits only on LEGIT, prove no second sender debit, preserve effects of unrelated intervening credits/debits. Exercise invalid reference categories, repeated and conflicting verdicts, and FRAUD payee confirmation on earlier transfers with each decision. |
| Clock and expiry | Same Dhaka clock hour despite different receive times. Test boundary at HH:59:59/next hour, midnight, zero capacity, final slot and exhausted fallback. Verify resolution never restores a slot. Advance fake elapsed time past five minutes and exercise SESSION_END without an automatic refund or capture. |
| FREEZE | Final rule DECLINE with freeze emits one action. Later outgoing declines with ACCOUNT_FROZEN before funds, while salary, remittance and INTERNAL receiver credits still apply. Verify isolated nights and no thaw path within a night. |
| Replay and failure | Duplicate across changed balance, verdicts and ruleset replay original status/body. Same-slot different payload yields PAYLOAD_MISMATCH. Invalid 400 leaves state and slot available. 422 replay consumes its slot and preserves the specified ruleset fallback. Inject failure before commit, then retry and reconcile all state. |
| Ordering and concurrency | Night 0 wave, gap timeout and late STALE_SEQ, identical seq across two nights, parallel requests near funds/capacity limits, conflicting verdicts, earlier freeze vs later outgoing, earlier rule update vs later evaluation. Exercise bursts approaching 30 with all responses inside the official timeout. |
| Compiler and evaluator | Equivalent English paraphrases produce equivalent typed conditions. Validate precedence of nested conditions, strict types, missing facts, priority ties, enabled/disabled rules, stop and default. Assert full enabled-rule fact reporting and historical visibility after update. Use organizer clarification to define the conflicting-match assertions. |
| End-to-end scoring fixture | Replay all Night 0 events using dispatch waves and compare expected statuses and graded response fields. Check explanations for presence and faithfulness. Extend with synthetic official-contract fixtures for the banking cases absent from Night 0. |

Implementation requires approval.
