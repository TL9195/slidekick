# S5-R01-T1 — Release candidate scope and ownership

**Owner:** R01 (Joon Rho)
**Status:** Prepared for team review; **not frozen or approved yet**.

## Freeze procedure

1. Review `S5-R01-T1-release-candidate-scope.csv` with the named owners. The owner column is a **proposal**, not a record of acceptance. Confirm or replace each owner.
2. Decide each `Release decision`: **Candidate**, **Deferred**, or **Blocked**, recording the reason and linking the relevant Jira work item. Do not claim a feature is demo-ready based on unit tests alone.
3. Run `python scripts/audit_s5_release_scope.py` to catch missing links/fields. This check does not execute tests or validate product behavior.
4. Run Python and frontend quality gates listed below, record the exact timestamp, commit SHA and results in the individual Sprint 5 evidence submission.
5. Obtain team approval of the final candidate list before announcing a scope freeze; record reviewer names and decision date in Jira or the group artifact.

## Current release boundary

The repository contains saved gesture-to-command profiles and an activation API, but changing profiles while a session is RUNNING is rejected. The supported workflow is **Pause → Activate → Resume**. The current profile API does not guarantee custom recognition model swaps or persisted last-selected profile after restart. Those capabilities should be deferred unless separately demonstrated and accepted.

The existing Sprint 3 gap analysis lists numeric slide jump as unimplemented. Confirm whether it remains out of scope. Model training, camera performance and external slideshow control require manual or end-to-end verification. The matrix is a code-and-test inventory, **not a passing test report**.

## Reproducible checks

```powershell
Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'
git rev-parse --short HEAD
python scripts/audit_s5_release_scope.py
python -m ruff check .
python -m ruff format --check .
python -m pytest -q tests/unit tests/integration
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run test
npm --prefix frontend run build
```

Capture failures as well as successes. Record the CI run URL and compare its SHA to the tested commit.

## Freeze decision record (complete with the team)

| Decision | Value |
|---|---|
| Proposed freeze version / commit | Pending |
| Team review date | Pending |
| Accepted owners | Pending |
| Included scope | Pending |
| Deferred scope | Pending |
| Blocking issues | Pending |
| Approver / sign-off | Pending |

**Completion gate:** No one should mark S5-R01-T1 done until owners, statuses, scope decisions and sign-off are documented.
