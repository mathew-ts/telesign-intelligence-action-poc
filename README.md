# Intelligence QA — reusable composite Action PoC

Internal QA diagnostic package, prepared 2026-12-30. **Not published to GitHub or
Marketplace. Not an OAuth implementation or an approved replacement for OAuth.**

Uses the Basic-authenticated QA flow that succeeded locally. The script is an
adapted version of the earlier diagnostic: endpoint configured, lifecycle event
read from the environment, and allowlisted GitHub outputs/summary added. The
original local file is not modified by downloading this package.

## Files and placement

Copy these contents to the root of the intended **authorized private** repository:

```text
action.yml
scripts/intelligence_online_qa.py
.github/workflows/qa-smoke.yml
tests/test_action.py
README.md
SOURCES.md
VALIDATION.txt
.gitignore
```

This is a **composite Action**, invoked in a job with `uses: ./` or later with an
approved repository/ref. It is not a `workflow_call` reusable workflow. Runner,
permissions, checkout and Python installation belong to the caller workflow.
Python 3.10+ and Bash are required. The supplied example uses Python 3.11 on a
Linux runner; the local tests ran on Python 3.12. Windows was not validated.
No pip dependencies are required for the Action or the test suite.

## Inputs

| Action input | Required/default | Source in the example |
| --- | --- | --- |
| `customer-id` | Required | Secret `TELESIGN_CUSTOMER_ID` |
| `api-key` | Required | Secret `TELESIGN_API_KEY` |
| `phone-number` | Required | Secret `TEST_PHONE_NUMBER` |
| `account-lifecycle-event` | Default `create` | Manual choice |

Use Customer ID + API key from the **same QA account**. Do not use OAuth Client
ID/secret here. The API key is used exactly as supplied, not decoded first.
The phone input is an authorized international QA test number with country code,
digits only, optionally prefixed by `+`. It is not collected as a visible manual
workflow input, because manual dispatch inputs are not a secret store.

Lifecycle values: `create`, `sign-in`, `transact`, `update`, `delete`. These come
from the input specification; forwarding/validation was tested offline. Only
`create` has the previously reported real QA evidence.
The Action validates required values itself; missing inputs never cause a prompt
in GitHub Actions. Inputs enter the script via `env`, not shell interpolation.

## Set up the first GitHub run

1. Copy the package into the authorized repository, reviewing any existing files
   before replacing them. Do not publish this QA PoC to a public repo by default.
2. Configure three repository or authorized organization secrets:
   `TELESIGN_CUSTOMER_ID`, `TELESIGN_API_KEY`, `TEST_PHONE_NUMBER`.
   Do not commit credentials, a real number, cookies, or response bodies.
3. Confirm an approved runner with DNS, routing, HTTPS egress and trusted TLS for
   `https://detect-qa.telesign.com/intelligence/phone`. Local success does not
   establish runner connectivity. Do not disable TLS, use `/etc/hosts` workarounds,
   or run untrusted pull-request code on a privileged self-hosted runner.
4. Optionally set repository variable `INTELLIGENCE_QA_RUNNER_LABELS` to a JSON
   array containing the **actual approved runner labels**. With no variable,
   the example attempts `ubuntu-latest`; this is not a claim that hosted runners
   can access QA. The runner must also support checkout/setup-python or an
   approved preinstalled-Python alternative.
5. The example uses checkout@v4 and setup-python@v5 as explicit example versions,
   not a claim about latest versions. Replace these with reviewed immutable full
   commit SHAs before release under your supply-chain policy.
6. Commit the workflow to the default branch and start **Intelligence QA smoke
   test** manually with `create`. Each invocation makes one real request, subject
   to account permissions and potential charges. No automatic retries or PR
   triggers are configured.

For a different repository layout, replace `uses: ./` with the actual directory
containing `action.yml`. After an approved remote release, consumers can use the
actual owner/repository and a reviewed immutable commit SHA instead. This package
does not invent a corporate organization, repository, runner label or release.

## Use in a caller workflow

The full caller is `.github/workflows/qa-smoke.yml`. Its central step is:

```yaml
- name: Assess authorized QA number
  id: intelligence
  uses: ./
  with:
    customer-id: ${{ secrets.TELESIGN_CUSTOMER_ID }}
    api-key: ${{ secrets.TELESIGN_API_KEY }}
    phone-number: ${{ secrets.TEST_PHONE_NUMBER }}
    account-lifecycle-event: create
```

Checkout and Python setup must already have run. The same step works from another
working directory because the Action resolves its script using `github.action_path`.
Only pass credential values via secrets. Do not echo them or enable shell tracing.

## Outputs

On complete success (HTTP 2xx, `status.code=300`, all five fields valid):

| Output | Source/validation |
| --- | --- |
| `risk_level` | `risk.level`: low, medium-low, medium, medium-high, high |
| `recommendation` | `risk.recommendation`: allow, flag, block |
| `risk_score` | `risk.score`: integer 0–1000; Action output is a string |
| `reference_id` | Validated service transaction ID |
| `external_id` | Fresh UUID-based ID generated by the script; API must echo it unchanged |

Read these with `${{ steps.intelligence.outputs.risk_level }}`, etc. To compare
`risk_score` numerically in expressions use `fromJSON` only after a successful
assessment/nonempty output check. The example also maps all five to job outputs
so a subsequent job can use `needs.assess.outputs.<name>` after success.

Only fixed output names and bounded single-line values reach `$GITHUB_OUTPUT`.
A readable summary goes to `$GITHUB_STEP_SUMMARY`. The script also prints its
restricted JSON report; it never prints the phone, credentials, Authorization
header or complete API response. Results and correlation IDs remain visible to
people with access to the run; these outputs are not a private secret store.

## Failure semantics and risk policy

- A completed assessment with recommendation `block` **does not fail this PoC**.
  It is an API result, not an approved workflow policy.
- If a business policy is approved, evaluate it in a **separate later step** so
  successful assessment outputs and the already-written summary are not lost.
  No arbitrary risk threshold or policy-failure option is introduced here.
- Authentication, DNS, TLS, timeout, malformed response, code 301/partial success,
  or missing/invalid required outputs fail the Action (exit 1). Interrupts exit 130.
- Technical failures do **not** export risk level/recommendation/score as a valid
  assessment. The restricted report and summary retain validated correlation IDs
  when available. Outputs of a failed composite step must not be assumed usable
  by downstream jobs; use the existing summary/logs for diagnosis, and never apply
  risk policy to an unsuccessful step.
- No cookies, OAuth requests, redirects, retries, arbitrary endpoint input,
  risk insights, location, carrier, PhoneID properties or raw-response artifacts.
  The fixed QA endpoint avoids accidentally forwarding credentials to a caller-
  controlled host. TLS certificate validation stays enabled.
- Summary/output-write errors fail the run rather than silently reporting success.

## Local CLI and offline tests

Local use remains supported:

```bash
python3 scripts/intelligence_online_qa.py
```

The local terminal asks for three hidden values if their env variables are absent.
`TS_ACCOUNT_LIFECYCLE_EVENT` defaults to `create`.

Run the synthetic suite without credentials or network calls:

```bash
python3 -m unittest discover -s tests -v
```

**Validation:** 16 offline tests passed; the report is `VALIDATION.txt`. Tests fake
all HTTP calls and cover inputs, lifecycle events, Basic request format, outputs,
correlation, code 301 and HTTP failures, enum/score validation, log data exclusion,
output-injection rejection and runner-file errors. YAML contract checks are static
string checks only: no YAML parser, actionlint, GitHub expression evaluation or
GitHub-hosted/self-hosted runner execution was available in this session.
No real transaction was made while building the package.

## Outstanding before external release

Validate on the authorized runner; decide whether this Basic diagnostic remains
internal or OAuth must be implemented for the actual delivery; verify OAuth scope
and contract when applicable; obtain Product policy, repository/license/support
and security approvals; review third-party pins; confirm customer-facing endpoint
and connectivity; validate current GitHub metadata/Marketplace requirements.
The retrieved SPIKE still requires OAuth for the intended delivery. Previously
reported SMS and PhoneID enablement is an observed account change, not proof that
both products are necessary or that the Action includes SMS/PhoneID functionality.
