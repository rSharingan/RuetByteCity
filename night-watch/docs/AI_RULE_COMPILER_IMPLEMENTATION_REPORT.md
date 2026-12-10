# Night Watch AI rule compiler implementation

Night Watch is a Python 3.11+ FastAPI application with Pydantic event models and a single-process, per-night event processor. The baseline compiler sorted no English rules and the feature engine exposed only the amount. The project already used HTTPX and had no Groq SDK dependency or outbound AI integration. The new centralized client uses HTTPX directly. Provider detected: **Groq**. Configured credentials: **3**.

## Compilation and execution

`SESSION_START` and `RULES_UPDATE` compile enabled rules. The local parser recognizes defined desk phrases, including equivalent comparison boundaries and condition-first and outcome-first wording. Other English goes through a batched Groq translation containing only rule text and registry definitions. The provider cannot read events, balances, memos, verdicts or ledger state.

The validator checks JSON structure and duplicate keys, typed AST operators and literals, maximum nesting, outcome enums, FREEZE eligibility, identifiable source outcomes, quoted strings and explicit numbers. Rule IDs and priorities come from the original input. A bounded in-memory cache stores validated immutable rule bodies using compiler, grammar, registry, prompt, provider and model revisions plus exact text. Concurrent identical unresolved batches share one translation. A failure preserves the official start default or preceding ruleset, consumes the sequence, and replays the original HTTP 422 on retry.

The evaluator runs locally with strict types and no code execution. Every enabled rule contributes requested known facts to the response, including rules skipped after a matching stop. History uses accepted events and event timestamps. The [keyword matrix](KEYWORD_COVERAGE_MATRIX.md) enumerates the implemented fields, built-ins and time windows. The banking pipeline continues to own system declines, capacity, FREEZE, and atomic ledger publication. The rule evaluator sees the pre-event available balance. Holds retain their existing release and capture lifecycle.

**Provisional multi-match behavior.** The official materials and checkout give priority order, stopping behavior, and output ordering but no rule for combining conflicting continuing outcomes or repeating reason codes. `aggregate_matches` uses the first matched decision by priority then ID, keeps all matched IDs and reasons in order including duplicates, and carries any matched DECLINE freeze flag for the final banking pipeline to apply. That policy has targeted tests and remains subject to an official clarification.

## Verification

| Check | Result |
| --- | --- |
| Baseline before the compiler integration | 75 passed, 0 failed, 0 skipped in 3.54 s |
| Full integrated suite | 164 passed, 0 failed, 0 skipped in 14.68 s |
| Targeted compiler, Groq, banking, concurrency and Night 0 suite | 111 passed, 0 failed, 0 skipped in 1.97 s |
| Official Night 0 production replay | Passed all seven responses including the seq 4-before-3 wave and all graded fields. Seq 6 was HOLD with ACCOUNT_TAKEOVER, R-ATO-03, empty actions, balance 65,000, and all four expected facts. |
| Environment | Portable Python 3.11.9. The baseline used an isolated temporary environment. The final suite ran from the ignored project `.venv`. |
| Runtime warning | Current Starlette warns that its TestClient integration with HTTPX is deprecated. |
| Live Groq smoke test | One request with synthetic rule text passed. The evaluator held at an available balance of 42,000 and applied the configured default at 42,001. |
| Security | Local environment ignored. No Groq key-shaped strings found in tracked files, tracked history, or scanned source outside the local environment. Only the centralized client calls Groq. |
| Patch whitespace check | `git diff --check` passed. |

## Latency

In-process ASGI measurements used 30 concurrent requests per batch across 30 sessions. Groq was mocked with 25 ms transport delay per attempt. Values below are milliseconds with nearest-rank P95/P99. Cold compilation coalesced into one mock call, and the retry recovered from one mock 503 in two calls. There were **3 mock provider calls**, **0 live calls**, and **0 eight-second deadline violations** in the measured sample.

| Path | N | Min | Median | P95 | P99 | Max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mock provider transient failure and retry | 1 | 76.630 | 76.630 | 76.630 | 76.630 | 76.630 |
| Cold compilation with request coalescing | 30 | 35.405 | 49.850 | 65.517 | 66.520 | 66.520 |
| Compiler cache hit | 30 | 3.828 | 13.220 | 20.932 | 21.800 | 21.800 |
| Local deterministic compilation | 30 | 7.557 | 16.969 | 24.915 | 25.502 | 25.502 |
| Banking with compiled rules | 30 | 4.320 | 13.058 | 21.435 | 22.286 | 22.286 |

## Remaining verification and limits

The smoke test verified the selected primary credential. Alternate credentials, organization-specific limits and production latency remain unverified. Local parsing covers supported wording. AST validation and independent literal checks reduce translation errors but cannot prove equivalence for arbitrary English handled by Groq. The benchmark measures one process with mock inference. See [credential handling and recovery](API_KEY_MANAGEMENT.md) for documented provider policy and retry behavior.

## Files changed in this phase

- Configuration and setup: `.env.example`, `.gitignore`, `README.md`.
- Application and services: `app/main.py`, `app/services/banking_engine.py`, `event_processor.py`, `feature_engine.py`, `groq_client.py`, `rule_ast.py`, `rule_compiler.py`, `rule_engine.py`, `rule_text.py`.
- Tests: `tests/test_events.py`, `test_night_0.py`, `test_groq_provider.py`, `test_rule_language.py`.
- Reports: `docs/API_KEY_MANAGEMENT.md`, `AI_RULE_COMPILER_IMPLEMENTATION_REPORT.md`, `BANKING_ACTIONS_IMPLEMENTATION_REPORT.md`, `KEYWORD_COVERAGE_MATRIX.md`.

Changes from the API and banking phases were already present in the worktree.
