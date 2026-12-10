# Night Watch acceptance audit

This audit covers the existing changes from Prompts 02–04 against the [Problem Statement](../Night_Watch_Problem_Statement.pdf), [Rule Language](../Night_Watch_Rule_Language.pdf), and [official Night 0 fixture](../Night_Watch_Night_0.json). The tests used the project virtual environment at `.venv/Scripts/python.exe` with Python 3.11.9.

## Results

| Run | Result |
| --- | --- |
| Existing suite before audit fixes | 164 passed, 0 failed, 0 skipped in 15.15 s |
| New focused tests against the unfixed code | 4 failed as expected, reproducing the four defects below |
| Final full suite | 170 passed, 0 failed, 0 skipped in 18.29 s |
| Standalone production Night 0 | 1 passed in 0.70 s, 7 expected replies compared, 0 mismatches |
| Live Groq smoke | One request with synthetic rule text. Parsed and evaluated successfully around the 42,000 Taka equality boundary in 1,987.46 ms |
| Patch and secret checks | `git diff --check` passed. Local environment and virtual environment are ignored. No key-shaped strings found in scanned source, tests, documentation, or the template |
| Test warning | Starlette deprecates its HTTPX TestClient integration. Current tests still execute |

### Defects reproduced and fixed

1. **Sequence timestamp validation.** A buffered event previously committed even when its event timestamp equaled its predecessor's. It now returns HTTP 400 INVALID_FIELD before any sequence advancement or banking effect. The corrected delivery can reuse that sequence.
2. **Quoted rule literals.** Outcome-first rules could lose phrases inside quoted memos, and Boolean delimiter matching could consume a masked literal. Literal masking now retains token boundaries, and the parser slices the original condition by matched offsets.
3. **Groq AST literal validation.** A correct translation of a spoken age band such as “aged 60 or more” was rejected because the age-band literal is a string. The validator now recognizes documented age bands in that field and rejects added numeric comparison values.
4. **Quota handling after malformed output.** A response with invalid translated JSON formerly discarded shared quota headers. The client now records exhausted quota before attempting output validation and suppresses retries until the required recovery time.

## Prompt 02 requirements

| Requirement | Classification | Evidence |
| --- | --- | --- |
| Functional Python environment and repeatable test invocation | VERIFIED | Project-local interpreter executes the full suite without Windows alias or system PATH changes. |
| Official health and decision routes | VERIFIED | HTTP 200 health and synchronous JSON decision tests. |
| 15 official event types and required fields | VERIFIED | API matrix exercises all types. Strict type and presence checks include monetary amounts, enums, nested fields, and nullable values. |
| Unknown input fields ignored during processing | VERIFIED | Accepted extras are absent from typed events. Idempotency separately compares the complete canonical original payload as required by Prompt 02. |
| Exact validation errors and no sequence consumption on invalid delivery | VERIFIED | Tests cover MALFORMED_JSON, MISSING_FIELD, INVALID_FIELD, UNKNOWN_TYPE, UNKNOWN_SESSION and UNKNOWN_ACCOUNT. Corrected delivery reuses the sequence. |
| Strict event-time progression independent of arrival time | VERIFIED | A new buffered regression rejects an equal timestamp after its predecessor commits. The out-of-order test accepts different receipt ordering. |
| Night initialization, opening balances, customer mapping, isolation and end ACK | VERIFIED | Separate sessions, overlapping IDs, restart and end-of-night replay tests. |
| Ordered processing, gap timeout and late delivery | VERIFIED | Out-of-order waves, stale skipped sequences, and session-local gap waits exercised. |
| Duplicate replay and payload conflicts | VERIFIED | Original status and bytes replayed after balance or rule changes. In-flight duplicates coalesce. Changed payloads return PAYLOAD_MISMATCH. |
| Compilation failure consumes the sequence, preserves applicable rules and replays HTTP 422 | VERIFIED | Start/update failure fixtures and the slow-provider deadline test. |
| Official response fields and non-money ACK | VERIFIED | Night 0 and API/ledger tests cover fields, effects, and conditionally omitted facts and balance fields. Explanation text is present and describes the actual decision. |

## Prompt 03 requirements

| Requirement | Classification | Evidence |
| --- | --- | --- |
| Whole-Taka posted, reserved and available balances | VERIFIED | Mandatory vectors A–J cover opening balances, reservation, exact funds, overspending, and amounts above 32-bit range. |
| Credits, approvals, declines, and funds gate | VERIFIED | All six money event types exercised. Inbound credit precedes rule checks. A decline preserves funds. |
| Final HOLD reserves money; FRAUD releases; LEGIT captures once | VERIFIED | Hold lifecycle tests cover intervening credits/debits, repeated and conflicting verdicts, and invalid references. |
| INTERNAL transfer settlement | VERIFIED | Immediate credit on approval, delayed credit on LEGIT, no credit on release, and paired updates under injected failure. |
| Hourly capacity and fallback | VERIFIED | Event timestamp chooses the dated Dhaka bucket. Exhaustion and zero capacity convert HOLD to APPROVE with preserved facts and matches. Resolution never returns a slot. |
| FREEZE and exceptions | VERIFIED | Final matched DECLINE freezes the source. Later outgoing is rejected before funds. Incoming and INTERNAL receiver credits still apply. |
| Confirmed-fraud payees | VERIFIED | FRAUD on approved, held, or declined TRANSFER marks the payee per night. A rule can read it on later transfers. |
| No automatic hold expiry or end-of-night settlement | VERIFIED | Open holds remain reserved across clock hours, midnight, and SESSION_END. |
| Financial invariants, atomic publication and duplicate safety | VERIFIED | Reconciliation, failure injection, retry, duplicate HOLD, concurrent overspending, and competing verdict tests. The 30-request reversed wave reconciled all three sessions. |

## Prompt 04 requirements

| Requirement | Classification | Evidence |
| --- | --- | --- |
| Production local compiler and Groq fallback | VERIFIED | Production Night 0 compiled locally. A live synthetic translation and its equality boundary evaluated successfully through Groq. |
| General English paraphrases and semantic equivalence | PARTIALLY IMPLEMENTED | The deterministic parser covers recognized language and delegates the remaining wording. AST checks bound output structure and literals. Arbitrary semantic equivalence and unseen grader rules cannot be established from the provided corpus. |
| Typed AST operators, logical groups, strict/missing values, large integers and Unicode | VERIFIED | Targeted evaluator, parser, Unicode and AST rejection tests. |
| Priority, ID tie breaking, enabled rules, stop, defaults and facts after stop | VERIFIED | Deterministic evaluator tests cover ordering, early stop, metadata preservation and fact collection. |
| Conflicting continuing outcomes and duplicate reason ordering | PARTIALLY IMPLEMENTED | The first matching decision and ordered reasons are deterministic and tested. The supplied documents do not settle the aggregation policy. |
| Official event fields, all 49 expanded history features and eight built-ins | VERIFIED | Keyword coverage matrix and per-feature tests cover inclusive windows and current inclusion. Night 0 confirms history remains visible through rule updates. |
| Pre-event financial facts and immutable compiled rule caching | VERIFIED | Tests cover balance before posting, cache reuse without changing rule metadata, and banking pipeline effects. |
| Central provider and secret handling | VERIFIED | Three credentials detected without printing values. Mock tests cover numeric ordering, duplicates, redaction, and the lone primary selection. Only the central client sends Groq requests. |
| Shared quota, cooldown, retry ceilings, and half-open recovery | VERIFIED | Mock tests cover 429 and reset headers, malformed output and exhausted quota, transient failures, network timeout, no automatic SDK retry multiplication, and a single recovery probe. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Groq project limits](https://console.groq.com/docs/projects) |
| Credential switching for a distinct, explicitly authorized quota scope | MISSING | This checkout has no proof of distinct eligible credential scopes or a documented authorization to rotate after a restriction. It conservatively shares quota state across configured credentials. Mocked 401, 403, billing, and 429 tests verify that no alternate is used to bypass a block. |
| Alternate credential validity and account-specific limits | IMPLEMENTED BUT UNVERIFIED | Discovery and numbering work. The single live smoke test exercised the primary credential. |
| Full official Night 0 fixture | VERIFIED | Existing production application and compiler used. A test guard disallows provider calls. All statuses, decision fields, actions, balances and graded facts matched. |
| Eight-second deadline in measured scenarios | VERIFIED | Across two runs, the 30-request reversed wave across three sessions peaked at 35.53 ms. A full HTTP gap of approximately 1.5 s plus a mock stalled provider returned and cached HTTP 422 in 7,795.00–7,811.10 ms. Provider cancellation, the subsequent decision, and untouched ledger state were verified. |
| Hosted production latency and sustained availability | IMPLEMENTED BUT UNVERIFIED | Local HTTP and deadline checks passed. Deployment, sustained traffic and the official hosting availability window were not measured in this audit. |

## Night 0 checkpoint

Sequence 6 returned HOLD, ACCOUNT_TAKEOVER, matched rule R-ATO-03, no actions and 65,000 Taka available. Posted funds remained at 80,000 and the OPEN reservation was 15,000. The four expected facts were SIM swap 15 minutes ago, new payee true, zero previous outgoing payments in the 10-minute window, and two failed logins in the 45-minute window. Sequence 7 ACK left the hold open. No discrepancies were found across the seven deliveries.

## Files changed by this audit

- `app/services/event_processor.py`, `rule_text.py`, `groq_client.py`
- `tests/test_acceptance.py`, `test_concurrency.py`, `test_groq_provider.py`, `test_night_0.py`, `test_rule_language.py`
- `docs/NIGHT_WATCH_ACCEPTANCE_AUDIT.md`
