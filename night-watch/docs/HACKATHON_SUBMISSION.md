# Night Watch final submission runbook

**Status:** The local package and Render Blueprint passed verification. GitHub's public `main` has moved ahead of the local base, so the release needs reconciliation and a fresh test run before approval to publish and deploy.

## Verification on this checkout

| Check | Result |
| --- | --- |
| Python and pinned requirements | Python 3.11.9. The direct requirements resolved in the project environment, and `pip check` passed. |
| Production startup command | The exact command in the Blueprint passed a Bash syntax check. Uvicorn started using the same application, port and worker flags on loopback and reached a healthy response in 1,628.86 ms. |
| Single-worker deployment | Blueprint sets one Render instance and passes explicit `--workers 1` to Uvicorn. Auto-deploys are off. |
| Blueprint schema | Validated locally against Render's published JSON Schema. Account-specific checks in the Render Dashboard are pending. |
| Local happy path | Five GET /health calls returned HTTP 200 with `{"status":"ok"}`. The seven official Night 0 deliveries passed with zero mismatches on the actual local HTTP server. |
| Test suite | 176 passed, 0 failed, 0 skipped in 17.94 s. The existing Starlette TestClient deprecation warning remains. |
| Credentials | `.env` and `.env.local` are ignored. No dotenv files requiring secrets were tracked. No Groq key-shaped strings matched in checked source, local tracked history, or the public upstream snapshot and history. |
| Public deployment | Pending approval, upstream reconciliation, and a successful Render deployment. Public HTTPS, public replay and public latency remain unverified. |

| Loopback endpoint | Samples | Min | Median | P95 | Max |
| --- | ---: | ---: | ---: | ---: | ---: |
| GET /health | 5 | 2.53 ms | 3.09 ms | 39.99 ms | 39.99 ms |
| POST /decide | 7 | 2.66 ms | 3.62 ms | 87.59 ms | 87.59 ms |

These are client-observed loopback times. Sequence 4 includes the intentional gap while waiting for sequence 3. With these sample sizes the nearest-rank P95 is the maximum. They do not characterize public latency or sustained uptime.

## GitHub release gate

An unauthenticated clone of `rSharingan/RuetByteCity` confirmed public access. The remote `main` was at `6830a34`, while the local worktree was based on `8850127`. All ten changed upstream paths also have local edits. An upstream patch dry-run failed in the three service files `event_processor.py`, `feature_engine.py`, and `history_manager.py` and seven test files. The local worktree and Git index were preserved. [GitHub repository](https://github.com/rSharingan/RuetByteCity)

Before publishing:

1. Reconcile the tested work with upstream `main` on a separate integration branch. Review the overlapping service and test changes with their authors. Rerun the full suite and fixture replay from the merged commit.
2. Review the exact candidate commit. Include the application, requirements, tests, README, runbook and root `render.yaml`. Ensure the official fixture is available for verification and follow the organizer's distribution rules for event materials. Keep local dotenv files, runtime binaries and logs outside the commit. The credential template contains placeholders.
3. After approval to publish, push the reviewed commit and verify the commit hash on GitHub. Keep the repository public or ensure the organizer account has access if visibility changes. Deploy the verified commit after deployment approval.

## Render rollout

I selected **Render Starter in Singapore** for the runbook. It is a paid plan. A Free instance can spin down while idle, which would clear this application's sessions. The supplied Blueprint configures a single public web service and leaves billing and service creation to the approval step. [Blueprint](../../render.yaml) · [Render free instance limits](https://render.com/docs/free) · [Render web services](https://render.com/docs/web-services)

Once approved:

1. In [Render Dashboard](https://dashboard.render.com/), choose **New → Blueprint**. Connect `rSharingan/RuetByteCity` and select the reconciled `main` commit. Select root `render.yaml`. Verify the service is **Web Service**, **Python**, **Singapore**, **Starter**, **one instance**, with auto-deploys **Off**. Confirm the plan cost before applying.
2. Confirm the service root is `night-watch` and the health check path is `/health`. The built-in `PORT` environment variable supplies the listen port. Build and startup commands are:

   ```sh
   python -m pip install -r requirements.txt && python -m pip check
   exec python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 1
   ```

3. The Blueprint sets `PYTHON_VERSION=3.11.9` and prompts for `GROQ_API_KEY`. Enter an authorized replacement credential in Render's secret field. Update the service's Environment settings directly when rotating a key on an existing service. The app defaults to `qwen/qwen3.8-27b`, with the timeouts and retry policy in the [environment template](../.env.example) and [Groq key policy](API_KEY_MANAGEMENT.md). [Render Python version](https://render.com/docs/python-version) · [Render Blueprint secrets](https://render.com/docs/blueprint-spec#prompting-for-secret-values)
4. Apply the Blueprint to start the initial build. In **Deploys**, verify the live commit matches the reviewed GitHub SHA. Use Render's assigned `https://<service>.onrender.com` origin. Render terminates TLS. Send requests directly to HTTPS and keep certificate verification enabled. [Render managed TLS](https://render.com/docs/tls)

### Public verification after deployment

From `night-watch` in PowerShell, substitute the assigned HTTPS origin:

```powershell
$ServiceUrl = 'https://<service>.onrender.com'
.\.venv\Scripts\python.exe scripts\replay_night_0.py $ServiceUrl
```

The command sends five health requests followed by all seven [official fixture](../Night_Watch_Night_0.json) events. The first POST opens an isolated synthetic session. Only the session ID is changed so repeated probes measure fresh decisions. The script sends sequence 4 before sequence 3 without waiting for sequence 4's response. It checks exact graded fields and a nonempty explanation where present. It uses an eight-second wall-clock timeout per request, exits nonzero on mismatches, and reports min, median, P95 and maximum latency separately for each route. It sends no provider credential. [Replay script](../scripts/replay_night_0.py)

Save the output with the public URL, commit SHA, client location and run time. A submission candidate should show seven passing fixture replies, zero mismatches and each response within the official deadline. The fixture is sufficient to verify this scenario. Live provider translation latency requires separate measurement with an authorized synthetic rule that uses the Groq fallback.

## Restart and uptime risks

A restart, manual deploy, failover or instance replacement clears active rules, sequence and replay records, balances, holds and provider cooldown. Even a platform deployment that keeps HTTP available can start a new worker with empty banking state. Keep one replica running throughout evaluation, avoid deliberate restarts or deploys, and monitor the health endpoint and Render events. Health indicates process readiness. It cannot prove an active session survived or that Groq is available. The 48-hour availability window remains unmeasured. [Problem Statement §§12–13](../Night_Watch_Problem_Statement.pdf)

## Presentation script

> Night Watch takes the bank's overnight event stream through one FastAPI endpoint. Each night has its own sequence buffer and response cache, so out-of-order deliveries are handled and retries cannot move money twice. When analysts update the rules, we compile the English once. The local parser handles supported phrasing, with Groq available for unresolved rules and a validated rule tree as its output. Decisions run locally over historical facts and the sender's available balance. The ledger applies holds, releases, captures and freezes before committing the response. In the official demo, sequence 4 arrives ahead of sequence 3. We process them in order, apply the rule update, and reserve 15,000 Taka from 80,000, leaving 65,000 available.
