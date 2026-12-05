# Trust boundaries and release gates

| Threat | Control | Verification |
| --- | --- | --- |
| Stolen or forged session | Verify asymmetric signature, expiry, issuer, audience and authenticated user identity. Keep private signing keys at the identity provider. | Invalid token and wrong-issuer tests plus a real identity-provider login before release |
| Tenant ID substitution | Resolve workspace from authenticated key or membership. Scope each query and protect child resources with composite foreign keys. | Two-workspace tests on reads, mutations, analytics and invocation |
| Leaked programmatic key | Generate a high-entropy secret, retain a digest, disclose once, revoke or rotate transactionally. | Test old keys after rotation and check listings |
| Duplicate generation | Reserve idempotency key before external I/O. Persist outcome even on failure. | Concurrent and replayed submissions |
| Prompt or credential disclosure | Keep upstream URL server-controlled. Omit prompt, output, authorization header and provider credentials from logs. | Inspect both error responses and persisted metadata |
| Resource exhaustion | Enforce byte and token limits, quotas and concurrency before provider work. Workers need process-level CPU/memory isolation. | Boundary, timeout and cancellation tests |
| Shared deployment credentials | Isolate the legacy preview. Require individual identity for platform administration. | Independent sign-in and least-privilege deployment rehearsal |

Production gates include TLS, authenticated email delivery, secret rotation, database backups with a restore drill, rate limits at ingress, and review of retention and incident procedures. Authentication configuration and operational controls need verification in their target environment.

### Workspace permissions

| Operation | Viewer | Developer | Administrator | Owner |
| --- | --- | --- | --- | --- |
| Read schemas, providers, deployment history and usage | Yes | Yes | Yes | Yes |
| Edit and publish schemas, invoke, evaluate | | Yes | Yes | Yes |
| Manage deployments, provider credentials, workers and API keys | | | Yes | Yes |
| Read audit events | | | Yes | Yes |
| Invite, remove and change workspace members | | | | Yes |

An owner can issue a time-limited invitation bound to an email address and share its one-time token. The recipient signs in with the matching email and accepts it. Require confirmed email at the identity provider. Key permissions come from the explicit scopes granted at issue time. Workers have dedicated credentials for their own job queue. Stored evaluation datasets contain content by design. Establish tenant deletion and retention procedures before accepting customer datasets.
