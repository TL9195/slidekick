# SCRUM-226 - CI/CD Hardening and Release Security

## 1. Overview

- Sprint: 6
- Contributor: Geon Ko
- Ticket: SCRUM-226
- Repository: TL9195/slidekick
- Feature branch: scrum-226-ci-cd-hardening
- Target branch: develop

## 2. Objective

Restore and strengthen the inherited CI/CD infrastructure,
improve Windows development environment compatibility,
and verify automated quality and security gates.

## 3. Initial Findings

- Existing pull requests had no reported CI checks.
- The inherited workflow initially had no execution history.
- Branch protection was not enabled on develop.
- Several GitHub Actions used deprecated Node.js 20 runtimes.
- Windows subprocess output decoding could raise a
  CP949 UnicodeDecodeError during environment checks.
- The environment checker could still report success
  despite the subprocess reader-thread exception.

## 4. CI Workflow Restoration

Successfully verified all three workflow trigger types:

- Manual workflow_dispatch execution.
- Automatic feature branch push execution.
- Automatic pull request execution.

Existing team pull requests were reopened to trigger
their missing CI checks.

PR #1 reported four successful checks.
PR #2 reported eight successful checks.

Automatic CI execution following merges into develop
was also verified.

## 5. Branch Protection

Collaborated with the repository owner to enable
branch protection on develop.

Required status checks:

1. Lint and Unit Tests
2. Gesture Smoke Tests
3. Frontend Lint, Tests and Build
4. Security Checks

The required peer approval policy was verified using
SCRUM-224. The merge button remained unavailable
until the required approval was received.

Status-check enforcement applies to non-administrators.

## 6. GitHub Actions Modernization

| Action | Previous | Updated |
|---|---|---|
| actions/checkout | v4 | v5 |
| actions/setup-python | v5 | v6 |
| actions/setup-node | v4 | v5 |
| actions/upload-artifact | v4 | v6 |
| gitleaks/gitleaks-action | v2 | v3 |

Updated 11 action references across the workflow.

Preserved:

- Python 3.11 project requirement.
- Node.js 20 project requirement.
- Existing workflow triggers.
- Existing job names and required status checks.
- Existing security scanning policies.
- Read-only workflow contents permission.

No Node.js 20 action runtime deprecation warnings
were reported in the updated CI run summary.

## 7. Windows Encoding Compatibility

Defect CI-01:

The environment checker used the operating system's
default encoding when capturing subprocess output.

On Windows with CP949 encoding, UTF-8 subprocess output
could raise UnicodeDecodeError in the reader thread.

Implemented:

- Explicit UTF-8 subprocess output decoding.
- Replacement handling for invalid byte sequences.
- Preservation of subprocess return codes.

Verified all 11 environment checks with PYTHONUTF8=0
and no subprocess decoding exceptions.

Added three permanent regression tests:

1. Valid UTF-8 output decoding.
2. Invalid UTF-8 byte handling.
3. Preservation of subprocess failure exit codes.

## 8. Security Verification

| Security Tool | Purpose | Result |
|---|---|---|
| Gitleaks | Secret detection | Passed |
| pip-audit | Python dependency auditing | Passed |
| Bandit | Python static security analysis | Passed |
| npm audit | Frontend dependency auditing | Passed |

The Gitleaks summary reported no leaks detected.

The existing npm audit high-severity threshold was
preserved.

Security findings and dependency auditing remain
subject to the configured scanner policies and exclusions.

## 9. Verification Results

| Verification | Result |
|---|---|
| Windows environment checks | 11/11 passed |
| Encoding regression tests | 3/3 passed |
| Environment test suite | 17/17 passed |
| Ruff lint | Passed |
| Ruff formatting | 166 files compliant |
| Modernized remote CI jobs | 4/4 passed |
| Frontend tests | 143/143 passed |
| Frontend test files | 18/18 passed |
| Security scanning steps | 4/4 passed |
| Updated CI workflow duration | 34 seconds |

## 10. Release Artifact Verification

The updated CI workflow successfully generated:

- frontend-dist: 214 KB
- gitleaks-results.sarif: 6.61 KB

Artifact generation, sizes, and SHA-256 digest
availability were verified through GitHub Actions.

Artifact contents and independent digest verification
were not evaluated during this task.

## 11. Performance Observations

Previous automatic push CI execution: 43 seconds.
Updated automatic push CI execution: 34 seconds.

Observed duration reduction: approximately 20.9%.

These are individual workflow execution measurements,
not a controlled performance benchmark.

The updated CI also reported:

- Recognition-to-command median latency: 0.054 ms.
- Recognition-to-command p95 latency: 0.064 ms.
- Samples: 300.
- Warm-up: 20.

These measurements do not represent complete physical
camera-to-slideshow end-to-end latency.

## 12. Evidence and Traceability

Initial manual CI:
https://github.com/TL9195/slidekick/actions/runs/48274913294

Automatic push verification:
https://github.com/TL9195/slidekick/actions/runs/48275307853

Automatic PR verification:
https://github.com/TL9195/slidekick/actions/runs/48275636969

Modernized CI:
https://github.com/TL9195/slidekick/actions/runs/48668607729

Relevant commits:

- c7b853e: Automatic CI push trigger verification.
- 3b95a3b: CI modernization and Windows encoding improvements.

## 13. Modified Files

- .github/workflows/ci.yml
- scripts/check_env.py
- tests/environment/test_check_env_encoding.py

## 14. Known Limitations

- Administrator bypass restrictions were not independently
  verified.
- Security scanner failure scenarios were not deliberately
  triggered.
- Passing security scans do not guarantee the absence
  of every possible vulnerability.
- Invalid subprocess output bytes may be represented
  using replacement characters.
- Production release deployment remains pending final
  team integration and system QA.
- Artifact generation was verified, but complete release
  installation and artifact contents were not tested.

## 15. Conclusion

The inherited CI/CD workflow was restored and modernized.

Required quality gates, peer approval, Windows encoding
compatibility, automated regression testing, security
scanning, and build artifact generation were verified.

Implementation and feature-branch CI verification
are complete.

Final pull request review and merge into develop
remain pending.
