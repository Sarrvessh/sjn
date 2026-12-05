# Repository audit

Baseline commit `1ec0cbd` on main. The working tree was clean. The source package, API entry points, browser assets, packaging, test inventory, research reports and deployment configuration were inspected before adding the platform.

| Area | Finding | Decision |
| --- | --- | --- |
| Grammar runtime | EBNF lowers to CFG, Earley recognizes byte prefixes, reference and trie paths calculate token masks. The generation loop samples masked logits through the Backend protocol. | Preserve the package and its public Python interfaces. |
| Schema compiler | Closed objects use declaration order. Optional fields, arrays, enums and local references are supported. Unknown assertions can raise compilation errors. | Preserve field order in storage and hash inputs. Require compilation before publication. |
| Provider path | The playground sends an object schema to a fixed OpenRouter endpoint with required parameters. It checks the provider finish reason, normalizes object order and validates locally. | Attribute enforcement to the provider. Treat completion and independent validation separately. |
| Server | Native generation and SSE use a bounded worker pool. The password guard wraps ASGI request handling even when disabled. | Test disconnects directly and keep authentication for the new service independent. |
| Web | The shipped browser edits prompt and schema. It has no account identity, membership, schema history or deployment pin. | Give the platform a separate entry point. |
| Persistence | No application database, migrations, durable jobs or tenant model in the baseline. | Introduce workspace ownership and transactions before shared generation. |
| Operations | Root Vercel entry requires a shared secret. Existing CI exercises Python across Windows and Linux. | Treat the existing endpoint as legacy during migration. Any production cutover needs authorization. |
| Benchmarks | The committed 0.1.0 report records 3/3 valid optimized classification outputs and 0/3 complete nested outputs on one CPU configuration with a 16-token cap. | Retain trial data. These measurements do not predict platform latency. |

The local virtual environment initially imported an older installed package, causing two collection errors. Set `PYTHONPATH=src` or install the checkout editable before reproducing the baseline. See [execution results](IMPLEMENTATION_STATUS.md) and the [original benchmark report](../research-report.md).
