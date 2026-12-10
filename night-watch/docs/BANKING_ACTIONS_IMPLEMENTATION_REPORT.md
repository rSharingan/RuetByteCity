# Banking Actions implementation report

Prompt 04 subsequently ran the banking regressions and full production Night 0 replay in a working Python environment. See the [latest verification results](AI_RULE_COMPILER_IMPLEMENTATION_REPORT.md).

The Night Watch service now prepares and commits whole-Taka banking effects in the existing ordered event processor. This phase implements the money pipeline, financial ledger, HOLD lifecycle, analyst capacity, verdicts, FREEZE, and the financial context passed to compiled rules. The production English compiler still returns the documented compilation failure for enabled rules it cannot translate.

Authority: [Problem Statement §§7–8, 10–12](../Night_Watch_Problem_Statement.pdf), [Rule Language §§1.5–1.6 and 1.8](../Night_Watch_Rule_Language.pdf), and [Night 0](../Night_Watch_Night_0.json). The [audit](BANKING_ACTIONS_AUDIT.md) describes the earlier implementation.

## Financial model

Each session owns an isolated ledger with account identity, frozen state and immutable balance records. The ledger keeps holds by original sequence, issuance counts by dated Dhaka hour, confirmed fraudulent payees, total external credits and finalized external debits. The session's available balance view is derived from the ledger.

| Amount | Calculation |
| --- | --- |
| Posted balance | Opening balance plus credits minus finalized debits |
| Reserved balance | Sum of the account's open outgoing holds |
| Available balance | Posted balance minus reserved balance |
| Session posted total | Sum of opening balances plus external credits minus finalized external debits |

The API uses whole-Taka integers and requires nonnegative opening balances to establish the opening invariant. Each proposed money event or verdict is checked before publication for nonnegative available and reserved balances, account reservations matching open holds, cumulative hourly issuance matching hold history, and session-wide posting conservation. INTERNAL settlements debit and credit the same amount in one candidate ledger. Reservations alone leave the posted total unchanged.

## Decision pipeline

1. Credit salary or remittance and return APPROVE/NONE, including for a frozen account.
2. Decline frozen senders with ACCOUNT_FROZEN before checking funds or rules.
3. Decline when available funds are below the amount. An amount equal to available funds reaches the active rules.
4. Evaluate the active compiled rules with the pre-event context.
5. Convert a candidate HOLD to APPROVE when capacity is exhausted. Keep evaluated facts and matched rule IDs, replace reasons with HOLD_CAPACITY_EXCEEDED, and apply standard approval effects.
6. Freeze on a final DECLINE when at least one matched DECLINE rule requested FREEZE. Emit one action. Frozen accounts can still receive ordinary credits and INTERNAL settlements.
7. Apply the financial effect, serialize the response with the new available balance, and publish the ledger and original response before completing the pending request.

System declines skip rule evaluation and have empty matched rules and actions. Non-money events return ACK. Analyst verdicts use their own lifecycle operation.

## Hold and verdict lifecycle

A final HOLD records the original night, sequence, sender, amount, event type and event time, plus rail and INTERNAL receiver when applicable. It reserves the sender's funds immediately. Creating an OPEN hold also consumes one capacity slot. The bucket comes from the validated event timestamp, which is already in Dhaka time, and includes the local calendar date.

- **OPEN → RELEASED.** A FRAUD verdict removes the reservation and restores available funds. Posted balances and the receiver stay unchanged.
- **OPEN → CAPTURED.** A LEGIT verdict removes the reservation and debits posted funds. The sender's available balance stays at its pre-verdict value. An INTERNAL receiver receives the held amount on capture.
- **Other references.** Missing, skipped, future, non-money, non-HOLD and previously resolved references have no monetary effect. A FRAUD verdict on an earlier processed TRANSFER records its payee independently of the original decision and hold state. Rules can read that fact on future transfers.

The hourly issuance count survives either transition. OPEN holds survive time passing and SESSION_END. Freeze stays attached to the account for the life of the night. A fresh session starts with its own accounts, hold records, counters, payees, and freeze state.

## Atomicity and idempotency

The existing per-session worker supplies the next accepted event. Banking reads the committed ledger and prepares a new ledger with immutable records and read-only maps. Invariant checks and response serialization run before publication. The worker publishes the ledger and event history entry, including original HTTP status and response bytes, under the session condition without yielding to other requests. The existing gap wait releases the condition, and compiler calls run outside banking mutation.

Duplicates by `(session_id, seq)` either join the in-flight result or replay the stored reply. A changed payload returns PAYLOAD_MISMATCH. Invalid events leave ledger and sequence untouched. A failure before publication leaves the prior ledger and history intact and permits a retry of the selected event. A resolved original HOLD's cached balance and decision remain the values first returned.

Isolation and atomicity apply within the existing single application process. Restart clears in-memory nights. Serving a night across multiple workers would require a shared transactional state store. Candidate reconciliation scans the account and hold records. Burst latency and the eight-second request budget still need measurement.

## Rule integration

`CompiledRules.evaluate(event, context)` receives the accepted money-out event and a `RuleContext` with the pre-event available balance, a read-only view of prior committed history for the duration of the synchronous call, and the session's confirmed fraudulent payees. `context.banking_fact` supplies `account.balance` and, on transfers, `counterparty.confirmed_fraud`. The evaluator returns its candidate decision, ordered reasons and matched rule IDs, matched DECLINE freeze signal, and evaluated facts. It selects the facts to emit based on active rules. The banking layer applies system precedence and owns all financial effects.

No API key is required for banking tests. The injected test rules exercise official outcomes. Production compilation failure handling is inherited from Prompt 02, including caching HTTP 422 and preserving the prior active ruleset after a failed update.

## Changed files

| Change | Files |
| --- | --- |
| New financial domain | `app/models/ledger.py` |
| Session and request models | `app/models/event.py`, `app/models/session.py` |
| Banking and integration | `app/services/banking_engine.py`, `app/services/event_processor.py`, `app/services/rule_engine.py`, `app/services/session_manager.py` |
| Banking, API and compiler regressions | `tests/test_api.py`, `tests/test_banking.py`, `tests/test_concurrency.py`, `tests/test_events.py`, `tests/test_night_0.py`, `tests/test_rules.py` |
| Documentation | `README.md`, `docs/BANKING_ACTIONS_IMPLEMENTATION_REPORT.md` |

The existing Prompt 02 worktree changes were present before this phase. This file list describes only Prompt 03 edits.

## Verification

| Check | Result |
| --- | --- |
| Baseline `python -m pytest -q` | Could not start. Windows resolved `python` to an inaccessible app alias. `py -3.11`, `where.exe python`, `where.exe py`, and virtual-environment checks found no working interpreter. |
| Targeted banking, concurrency and Night 0 tests | Same interpreter failure before collection. |
| Final full suite | Same interpreter failure before collection. |
| Test counts | Total collected unknown. Zero executed. No observed passes, test failures or skips. Baseline failures and new regressions cannot be determined. |
| Mandatory A–J and regression vectors | Test code covers the ten vectors, replay, Dhaka hour and midnight boundaries, zero capacity, frozen receivers, indefinite open holds, competing verdicts and injected failures. Runtime invariant and concurrency outcomes remain unverified. |
| Night 0 | Verified the fixture statically. The wave is 4 then 3, and 80,000 minus the 15,000 reservation yields the expected 65,000. The test checks the decision, reason, matched rule, actions and balance at seq 6 using an injected HOLD. Application replay could not run. |
| `git diff --check` | Passed. |

## Remaining work

The production English compiler, historical fact calculations, and full official rule evaluation are required for a full Night 0 replay. The fixture's seq 6 facts include SIM-swap timing, new-payee status, prior outgoing count and failed logins. The banking checkpoint test injects the rule outcome and does not verify those historical facts. Compiler aggregation questions documented in the audit remain with that phase.

The next phase should start by running the baseline and updated suites in a working Python 3.11+ environment, then implement the full compiler and fact engine and replay Night 0 end to end.
