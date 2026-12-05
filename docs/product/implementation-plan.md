# Implementation plan

| Phase | Deliverable | Acceptance evidence |
| --- | --- | --- |
| 0 | Baseline, repository audit, threat model, schema design | Reproduce the existing suite against this checkout |
| 1 | Individual identity, role checks, workspaces, scoped revocable keys | Second tenant cannot access first tenant resources, revoked key fails immediately |
| 2 | Draft contracts and immutable publications | Changes to drafts preserve published grammar and key order |
| 3 | Provider invocation and explicit validation | Invalid or truncated output fails, no fallback |
| 4 | Deployment pins and REST clients | Invoke a revision, publish a new contract and roll back the deployment |
| 5 | Tenant-scoped request and usage records | Failed and successful requests appear without content |
| 6 | Persistent datasets and evaluation runs | Compare real outcomes, export results and reproduce scoring |
| 7 | Independently authenticated native workers | Verify actual token masking, timeouts and cancellation on pinned hardware |
| 8 | Batch, webhook delivery, entitlements | Retry-safe accounting and bounded dispatch |
| 9 | Public site, CI, operations and release | Execute end-to-end suite, verify backup restoration and authorize cutover |

Use [implementation status](IMPLEMENTATION_STATUS.md) for executed work. Each phase needs acceptance evidence before release.
