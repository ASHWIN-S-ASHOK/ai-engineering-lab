# labkit

Shared plumbing for every Python lab in this repo, consumed through a
[uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/).

## Why it exists

The first pass of this repo copy-pasted a ~150-line `ResilientHttpTransport` into eight
projects and hard-coded model IDs in nine `config.py` files. When models were retired, every
lab went stale at once. `labkit` fixes that:

| Module | What it owns | Consumers |
| --- | --- | --- |
| `labkit.http` | Bounded-retry async JSON POST, 429/5xx/timeout classification, latency + attempt telemetry. Labs subclass it to plug in their own exception types. | 02-exp01/02/03, 03-exp01/02, 04-exp01/02, 06-poc01 |
| `labkit.models` | Default chat/embedding model IDs, base URLs, and which providers need keys. One-line bumps. | all labs |
| `labkit.redaction` | PII masking: email, UPI VPA, PAN, Aadhaar, Luhn-validated cards, Indian and international phone numbers. | 06-poc01 BFF |
| `labkit.testing` | Auto-loaded pytest plugin that scrubs provider env vars, so a developer shell exporting `ANTHROPIC_BASE_URL` can't flip test results. | all labs |

`01-python-ai-fundamentals/exp-01` deliberately keeps its own hand-written client. That lab
is where the transport was first built from scratch, so it stays self-contained.

## Run

```bash
uv run --package labkit pytest packages/labkit
```
