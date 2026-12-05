# Security

Report vulnerabilities privately to the repository maintainers. Use GitHub's private vulnerability reporting when it is enabled, or contact the maintainer through a private channel before sharing technical details. Include the affected version, platform, configuration, impact, and a minimal reproduction using synthetic data.

The optional inference server binds to loopback by default. It enforces limits on input size, parsing work, token count, queue size, and active workers. Model calls and other synchronous work stop cooperatively. The server does not provide built-in authentication. An authenticated service boundary is required if an operator exposes it to other users.

The browser playground is opt-in. Its diagnostic responses can contain token fragments, scores, and generated text. Standard telemetry omits prompt and output contents. Treat traces and request-scoped caches according to the sensitivity of the local workload.

Generated JSON and EBNF-constrained strings are untrusted application input. Grammar acceptance describes the recognized language. Authorization, data access, tool execution, and SQL execution remain application responsibilities.
