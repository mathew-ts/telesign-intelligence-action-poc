# Telesign Intelligence GitHub Action — QA PoC

A reusable **composite action** that queries Telesign Intelligence from GitHub Actions and makes the risk assessment available to downstream steps and jobs.

> **Status:** This QA proof of concept (PoC) uses **HTTP Basic Authentication with a Customer ID and API key**. It does not implement OAuth or automatically approve or block requests. Do not present it as a production integration or as an action published on GitHub Marketplace.

## Functional validation

A live request from the local script returned HTTP `200`, product code `300`, and all five results. The GitHub Actions workflow subsequently ran successfully and displayed the results in the run summary.

The test returned `risk_level: medium-high`, `recommendation: block`, and `risk_score: 765`. These values are specific to that request. **Do not expect the same results for every phone number.**

Displaying results in the summary is separate from making them available as outputs. Before distributing the action, verify that both a downstream step and a workflow in another repository can read the outputs.

## Scope and limitations

- Current environment: **QA**.
- Authentication: **Basic**, using a Customer ID and API key.
- The action runs non-interactively in GitHub Actions.
- It provides five outputs for downstream use.
- A `block` recommendation **does not cause the workflow to fail on its own**.
- Handle technical errors separately from valid risk assessments.
- This validation does not cover OAuth, risk policy, or production use.
- Neither publication on GitHub Marketplace nor use of a release from another repository has been verified.

## Prerequisites

1. A QA account authorized to query Intelligence.
2. A valid Customer ID and API key for the same account and environment.
3. A phone number approved for testing, including the country code.
4. Python 3 and all dependencies required by the script, installed on the runner.
5. Network access from the runner to the QA service, subject to all applicable access controls.

**Product provisioning during testing:** The test account had **SMS and PhoneID** enabled before the successful run. This records what changed; **it does not establish that Intelligence requires both products**. Confirm the provisioning requirements for each account.

A successful local request does not guarantee that a GitHub-hosted runner can access QA. Use a runner authorized by your organization. Do not bypass network restrictions.

## Package structure

```text
action.yml
scripts/
  intelligence_online_qa.py
.github/
  workflows/
    intelligence-poc.yml
tests/
VALIDATION.txt
README.md
```

- **`action.yml`**: Defines the action's metadata, inputs, outputs, and execution steps.
- **`scripts/intelligence_online_qa.py`**: Sends the request and integrates with the runner.
- **`.github/workflows/intelligence-poc.yml`**: Runs the local composite action on demand.
- **`tests/`**: Contains offline tests that use mock responses. These tests do not replace a live QA request or run automatically just because they are in the repository.
- **`VALIDATION.txt`**: Records checks and limitations. It does not run tests or update automatically with each workflow run.

Review the code and CI configuration to see which tests actually run.

## Action inputs

Use the following hyphenated names under `with:` when calling the action.

| Input | Purpose |
| --- | --- |
| `customer-id` | Customer ID for the QA account. |
| `phone-number` | Authorized test phone number, including the country code. |
| `account-lifecycle-event` | Account lifecycle event sent to Intelligence. The example uses `create`. |

The action reads the API key from the `TELESIGN_API_KEY` environment variable, not from `with:`.

## Handling manual inputs securely

The manual workflow accepts the **Customer ID and phone number as visible inputs**. Store the QA API key as a GitHub Actions repository secret named `TELESIGN_API_KEY`.

**A `workflow_dispatch` input of type `string` is neither a password field nor a GitHub secret.** Never enter production credentials. Use a dedicated QA key approved for this purpose under your organization's policies.

Masking logs after submission does not turn an input into a secret or retroactively protect it everywhere it may have been recorded. Keep sensitive inputs out of step names, logs, summaries, and artifacts.

When distributing or sharing the action, **store credentials in GitHub Secrets**, even if the phone number remains a visible input. Phone numbers are also personal data. Handle them according to applicable policies.

## Running the PoC manually

1. Place the package at the root of the authorized repository.
2. Review `.github/workflows/intelligence-poc.yml` and select a runner authorized to access QA.
3. Make sure Python and the script's dependencies are available on the runner.
4. Go to **Actions → Intelligence QA smoke test → Run workflow**.
5. Enter the Customer ID, authorized phone number, and account lifecycle event.
6. Submit a request and review the job and its summary.

**Requests may incur charges depending on the account.** Do not assume a request is free just because it comes from the portal, a PoC, or a workflow.

### Mapping workflow inputs to action inputs

The manual workflow uses underscores in input names. Map them to the action's hyphenated names as follows:

```yaml
- name: Assess authorized QA number
  id: intelligence
  uses: ./
  env:
    TELESIGN_API_KEY: ${{ secrets.TELESIGN_API_KEY }}
  with:
    customer-id: ${{ inputs.customer_id }}
    phone-number: ${{ inputs.phone_number }}
    account-lifecycle-event: ${{ inputs.account_lifecycle_event }}
```

This snippet assumes that `workflow_dispatch` declares the inputs and that earlier steps have checked out the repository and set up Python. It is not a complete workflow.

`uses: ./` runs the action from the checked-out repository. It does not test installation from GitHub Marketplace or use from another repository.

## Outputs

| Output | Description |
| --- | --- |
| `risk_level` | Risk level returned by Intelligence. |
| `recommendation` | Recommendation returned by Intelligence, such as `block`. |
| `risk_score` | Risk score. GitHub exposes it as a string, so convert it to a number before making numeric comparisons. |
| `reference_id` | Transaction reference ID used to correlate records. |
| `external_id` | External ID associated with the request. |

Do not treat empty outputs or outputs from a failed run as a valid risk assessment.

### Using outputs in a downstream step

Reference the **step ID (`id: intelligence`)**, not the job name.

The following step verifies that all five outputs are available without printing their values:

```yaml
- name: Validate reusable outputs
  env:
    RISK_LEVEL: ${{ steps.intelligence.outputs.risk_level }}
    RECOMMENDATION: ${{ steps.intelligence.outputs.recommendation }}
    RISK_SCORE: ${{ steps.intelligence.outputs.risk_score }}
    REFERENCE_ID: ${{ steps.intelligence.outputs.reference_id }}
    EXTERNAL_ID: ${{ steps.intelligence.outputs.external_id }}
  shell: bash
  run: |
    python - <<'PY'
    import os

    names = (
        'RISK_LEVEL', 'RECOMMENDATION', 'RISK_SCORE',
        'REFERENCE_ID', 'EXTERNAL_ID',
    )
    missing = [name for name in names if not os.environ.get(name, '').strip()]
    if missing:
        raise SystemExit('Missing Action outputs: ' + ', '.join(missing))
    print('All five Action outputs are available to downstream steps.')
    PY
```

This step checks only that the outputs are present. It does not validate their meaning, check the score range, or enforce a risk policy. It assumes that `python` is available on the runner, for example after a Python setup step.

### Sharing outputs with other jobs

Add the following output mappings to the job that runs the action:

```yaml
jobs:
  intelligence:
    # Keep this job's runs-on setting and setup steps.
    outputs:
      risk_level: ${{ steps.intelligence.outputs.risk_level }}
      recommendation: ${{ steps.intelligence.outputs.recommendation }}
      risk_score: ${{ steps.intelligence.outputs.risk_score }}
      reference_id: ${{ steps.intelligence.outputs.reference_id }}
      external_id: ${{ steps.intelligence.outputs.external_id }}
    # Keep the steps section, including the step with id: intelligence.
```

A dependent job that declares `needs: intelligence` can read the outputs using these expressions:

```yaml
${{ needs.intelligence.outputs.risk_level }}
${{ needs.intelligence.outputs.recommendation }}
${{ needs.intelligence.outputs.risk_score }}
${{ needs.intelligence.outputs.reference_id }}
${{ needs.intelligence.outputs.external_id }}
```

These snippets illustrate how to integrate the action. They do not replace a complete workflow. GitHub may omit outputs it identifies as secrets. Never expose credentials or phone numbers as outputs.

## Where to find the results

- **Summary:** Open the workflow run in Actions and review the section written to `$GITHUB_STEP_SUMMARY`.
- **Logs:** Open the job and the relevant steps to view sanitized diagnostics.
- **Downstream steps:** Use `steps.<step_id>.outputs.<output_name>`.
- **Other jobs:** Declare job outputs and read them using `needs.<job_id>.outputs.<output_name>`.

Writing to `$GITHUB_OUTPUT` **does not automatically create a visible table**. Explicitly use the same results to populate both the summary and the reusable outputs.

## Interpreting results

| Observation | Interpretation |
| --- | --- |
| HTTP `200`, product code `300`, and valid outputs in the recorded test | The QA request succeeded. |
| `recommendation: block` | This is a risk recommendation, not an integration error. |
| Successful job | The steps that ran completed successfully. This alone does not verify all distribution requirements. |
| Results visible in the summary | The summary was generated. Verify separately that downstream steps can read the outputs. |
| Offline tests passed | The tests verified only the behavior they cover, not live authentication or QA availability. |

Any policy that blocks the pipeline based on the recommendation or score must be designed, approved, and tested separately.

## Troubleshooting

### HTTP 401 or code 10028

Verify that the Customer ID and API key belong to the same account and environment, that the credentials are valid, and that the account has the required services enabled. If the issue persists, request a backend review and provide the reference ID and exact timestamp, including the time zone.

The code alone does not prove that the header is malformed or that a specific product is missing. Do not print the `Authorization` header or share the API key when debugging.

### The request works locally but fails on the runner

Check the runner's network access, DNS, certificates, and access restrictions. Verify that Python and the required dependencies are available. Do not disable TLS validation or expand allowlists without following the approved process.

### The summary appears, but an output is empty

Check the step that writes to `$GITHUB_OUTPUT`, its `id`, the output mappings in `action.yml`, and the job output mappings, if applicable. Use the validation step above to identify missing outputs.

## Before publishing the action or using it from another repository

- Obtain approval for the owning organization, public visibility, license, and maintenance plan.
- Review the files and repository history to avoid publishing credentials, phone numbers, internal configuration, or sensitive test evidence.
- Confirm which endpoint and configuration details you can share with external users.
- Verify that the action locates its files through `github.action_path` without relying on the calling repository's directory.
- Document or automate the setup of Python and its dependencies.
- Run the offline tests and the authorized live test.
- Test the action from another repository, initially pinning it to a full commit SHA.
- Verify all five outputs in a downstream step, not just in the summary.
- Keep the QA-only and Basic authentication limitations explicit until you implement and validate broader support.
- Create a release and check the current GitHub Marketplace requirements before publishing it.

## Example: consuming the action from another repository

The [local PoC workflow](.github/workflows/intelligence-poc.yml) checks out this repository and runs `uses: ./`. A consumer can reference the action directly instead. GitHub downloads the action, so this example does not need a checkout step.

1. In the consuming repository, add `TELESIGN_CUSTOMER_ID` and `TELESIGN_API_KEY` as GitHub Actions secrets for the same QA account.
2. Save the workflow below as `.github/workflows/intelligence-qa.yml` on the default branch. Replace `FULL_COMMIT_SHA` with the full SHA of a reviewed commit that the consuming repository can access.
3. If `ubuntu-latest` cannot reach QA, set the `INTELLIGENCE_QA_RUNNER_LABELS` repository variable to a JSON array of approved runner labels, such as `["self-hosted", "linux", "approved-qa-runner"]`.
4. Go to **Actions → Intelligence QA assessment → Run workflow** and enter an authorized test number. The number is visible in the run inputs.

```yaml
name: Intelligence QA assessment

on:
  workflow_dispatch:
    inputs:
      phone_number:
        description: Authorized QA test phone number including country code
        required: true
        type: string

permissions:
  contents: read

jobs:
  intelligence:
    runs-on: ${{ fromJSON(vars.INTELLIGENCE_QA_RUNNER_LABELS || '["ubuntu-latest"]') }}
    timeout-minutes: 5
    steps:
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Assess authorized QA number
        id: intelligence
        uses: mathew-ts/telesign-intelligence-action-poc@FULL_COMMIT_SHA
        env:
          TELESIGN_API_KEY: ${{ secrets.TELESIGN_API_KEY }}
        with:
          customer-id: ${{ secrets.TELESIGN_CUSTOMER_ID }}
          phone-number: ${{ inputs.phone_number }}
```

Only `phone_number` appears in the form. The action uses its default `account-lifecycle-event` (`create`) and writes the results to the run summary. To let users choose another event, follow the input mapping in the local PoC workflow.

Later steps in the same job can read `steps.intelligence.outputs.recommendation` directly. Declare [job outputs](#sharing-outputs-with-other-jobs) only when another job needs the results.

## Data protection and support

- Never print credentials, tokens, the `Authorization` header, phone numbers, or the full Intelligence response.
- Sanitize diagnostics and verify masking before sharing logs.
- Keep sensitive data out of tests, documentation, artifacts, and repository history.
- Manage visible QA credentials according to applicable access, retention, and revocation policies.
- When contacting support, use authorized channels and share only the sanitized error, environment, reference ID, and timestamp with time zone.

## About this README

This README reflects the action's interface and the results reported during the investigation. It does not replace a review of the exact `action.yml`, Python script, and workflow added to the repository. It does not certify a release or confirm publication on GitHub Marketplace.
