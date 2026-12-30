# Source references

- Earlier diagnostic script (retrieved source, not a read of Mateo's modified
  local file): https://telesign.atlassian.net/artifacts/800d1455-9f29-4328-98ca-ec814391f8e1
- SPIKE, scope, QA result, pending OAuth and runner dependencies:
  https://telesign.atlassian.net/wiki/spaces/EOA/pages/2622947490
- Intelligence input/output specification, lifecycle enum and response mapping:
  https://telesign.atlassian.net/wiki/spaces/SENG/pages/355041460
- User-provided successful local QA report, 2026-12-30: Basic; HTTP 200; code 300;
  all five outputs validated. No credentials or real phone are included here.

The original downloadable diagnostic contained a placeholder URL; this package
uses the QA endpoint the user confirmed working. The local user file itself was
not provided. Changes beyond the retrieved source are documented in README.md.
Attempts to retrieve public GitHub metadata and workflow-command documentation
were not verified by the reader. GitHub syntax is therefore not presented as
freshly source-verified or runner-validated; verify it during the first GitHub run.
