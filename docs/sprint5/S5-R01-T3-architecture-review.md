# S5-R01-T3 — Architecture conformance and peer review

**Owner:** R01 (Joon Rho)
**Status:** Architecture walkthrough prepared; peer approvals pending.

## Implemented design for Sprint 5 report

SlideKick retains the layered event boundary: React dashboard → local Flask API → session coordinator → gesture command controller → presentation adapter. Recognition produces gesture events; the coordinator permits commands only in the RUNNING state. The controller maps the active profile's validated gesture IDs to allowed commands, and the adapter issues keyboard operations. Profile JSON is read and validated by `gesture_profile.py` and `profile_store.py`. The backend's profile API activates stored mappings only while the session is not RUNNING, so the user pauses before switching and resumes afterward.

The current profile support is binding-only. The profile schema uses a name and mappings rather than the proposed stable identifiers and model revisions. ML model activation is owned by a separate recognition path; **atomic profile/model activation is not guaranteed by this implementation**. The older Sprint 1 architecture note also describes some now-obsolete placeholder behavior; the current modules and `docs/gesture-profile-architecture.md` are authoritative for current profile behavior.

## Conformance checklist

| Check | Evidence in repository | Review status |
|---|---|---|
| UI does not execute presentation keystrokes | `frontend/src/settings/GestureProfileSection.tsx`; `src/slidekick/api_server.py` | Code inspected; peer review pending |
| Profile validation separated from recognition | `gesture_profile.py`; `profile_store.py` | Code inspected; peer review pending |
| Commands gated by session state | `session_coordinator.py`; session tests | Code inspected; tests must be rerun |
| Commands restricted to allowed policy | `command_policy.py`; `gesture_command_controller.py` | Code inspected; tests must be rerun |
| Incomplete adapter does not break unrelated command | `test_s5_r01_controller_dispatch.py` | New regression; CI review pending |
| Profile/model atomic activation | R01/R03 proposed integration contract | Not implemented / defer or track |
| Full camera/slideshow path | Manual demo procedure | Not verified here |

## Peer review requests and outcomes

Record **actual** reviewer names, PR URLs, feedback and resolution; do not fill this table with assumed approvals.

| Reviewer / team | PR URL | Focus | Review outcome / date |
|---|---|---|---|
| R03 recognition owner | Pending | Recognition event and model/profile contract | Pending |
| R02 frontend owner | Pending | Settings states and API error surfacing | Pending |
| R04 adapter owner | Pending | Optional method handling and adapter contract | Pending |

## Required report/PR attachments

- Link this architecture summary in the team's Sprint 5 final report.
- Link the scope matrix and the release freeze decision record from S5-R01-T1.
- Link the defect explanation and regression test result from S5-R01-T2.
- Attach reviewer decisions; only then mark S5-R01-T3 complete.

## Unresolved review items

1. Choose a stable profile ID and authoritative persistence for the active profile/model pair.
2. Agree with recognition owners on validation, activation acknowledgements and rollback handling.
3. Reconcile the legacy architecture note with the current integrated API and dashboard.
4. Confirm live/demo readiness on the target Windows or macOS hardware.
