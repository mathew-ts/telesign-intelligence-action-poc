#!/usr/bin/env python3
"""QA OAuth2 Client Credentials PoC; Python 3.10+; requires Authlib and requests.
Local CLI: prompt for Client ID and client authentication method when their
input environment values are absent; secretly prompt for Client Secret and phone.
The OAuth token URL and scope MUST be supplied as TELESIGN_OAUTH_TOKEN_URL and
TELESIGN_OAUTH_SCOPE. Neither value has an interactive prompt or default.
GitHub Actions: map workflow/Action inputs for Client ID and Method to
TELESIGN_OAUTH_CLIENT_ID and TELESIGN_OAUTH_AUTH_METHOD. Map repository/environment
variables for URL and scope and a Secret for TELESIGN_OAUTH_CLIENT_SECRET.
GitHub Actions never prompts interactively.
OAuth and Bearer support on this Intelligence endpoint require provider approval.
PASS requires HTTP 2xx, status.code=300, and the five existing validated outputs.
Contract rules remain PoC assumptions, not an approved API specification.
No API-key fallback, retries, token persistence, or risk-blocking policy.
"""
import getpass
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
import warnings
from dataclasses import dataclass, field

TELESIGN_OAUTH_TOKEN_URL = "https://detect-qa.telesign.com/intelligence/phone"
TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 1024 * 1024
LIFECYCLE_EVENTS = ("create", "sign-in", "transact", "update", "delete")
RISK_LEVELS = ("low", "medium-low", "medium", "medium-high", "high")
RECOMMENDATIONS = ("allow", "flag", "block")
OAUTH_AUTH_METHODS = ("client_secret_basic", "client_secret_post")
OUTPUT_NAMES = (
    "risk_level", "recommendation", "risk_score", "reference_id", "external_id"
)
CORRELATION_OUTPUTS = ("reference_id", "external_id")
API_SUCCESS_CODE = 300
API_PARTIAL_SUCCESS_CODE = 301
IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9-]{1,128}")
BEARER_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/-]+=*")


class TestFailure(Exception):
    pass


@dataclass(frozen=True, repr=False)
class OAuthConfig:
    # Avoid accidental credential representations in debugging.
    token_url: str = field(repr=False)
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)
    auth_method: str = field(repr=False)
    scope: str = field(repr=False)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect())


def in_actions():
    return os.environ.get("GITHUB_ACTIONS") == "true"


def read_input(name, prompt, *, hidden=True):
    value = os.environ.get(name)
    if value is None:
        if in_actions() or not sys.stdin.isatty():
            raise TestFailure("Missing input: " + name)
        try:
            if hidden:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    value = getpass.getpass(prompt)
            else:
                value = input(prompt)
        except (getpass.GetPassWarning, EOFError):
            raise TestFailure("Interactive input unavailable: " + name) from None
    if not value:
        raise TestFailure("Empty input: " + name)
    if "\r" in value or "\n" in value:
        raise TestFailure("Input contains a line break: " + name)
    return value


def read_token_url():
    """Validate syntax, not issuer identity; only use an approved issuer URL.
    Credentials will be sent to this URL; do not use untrusted workflow inputs.
    """
    token_url = os.environ.get("TELESIGN_OAUTH_TOKEN_URL", "").strip()
    try:
        parsed = urllib.parse.urlsplit(token_url)
        port = parsed.port
        valid = (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
            and not any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in token_url)
            and (port is None or 1 <= port <= 65535)
        )
    except ValueError:
        valid = False
    if not valid:
        raise TestFailure(
            "Set TELESIGN_OAUTH_TOKEN_URL to the approved HTTPS token endpoint; "
            "userinfo, query strings, and fragments are not accepted"
        )
    return token_url


def read_scope():
    """Read required scope only from configuration; never prompt or default."""
    value = os.environ.get("TELESIGN_OAUTH_SCOPE", "")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise TestFailure("TELESIGN_OAUTH_SCOPE must not contain control characters")
    scope = value.strip()
    if not scope:
        raise TestFailure("Set TELESIGN_OAUTH_SCOPE to the approved OAuth scope")
    return scope


def read_oauth_config():
    # Validate noninteractive configuration before prompting for any credentials.
    token_url = read_token_url()
    scope = read_scope()
    client_id = read_input(
        "TELESIGN_OAUTH_CLIENT_ID", "OAuth Client ID: ", hidden=False
    ).strip()
    auth_method = read_input(
        "TELESIGN_OAUTH_AUTH_METHOD",
        "OAuth Method (client_secret_basic / client_secret_post): ",
        hidden=False,
    ).strip()
    if not client_id:
        raise TestFailure("Empty input: TELESIGN_OAUTH_CLIENT_ID")
    if auth_method not in OAUTH_AUTH_METHODS:
        raise TestFailure(
            "OAuth Method must be client_secret_basic or client_secret_post; "
            "this is not the HTTP method (the token request uses POST)"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in client_id):
        raise TestFailure("Client ID must not contain control characters")
    client_secret = read_input(
        "TELESIGN_OAUTH_CLIENT_SECRET", "OAuth Client Secret (hidden): "
    )
    return OAuthConfig(token_url, client_id, client_secret, auth_method, scope)


def new_oauth_session(config):
    """Use a maintained OAuth library rather than constructing token auth."""
    try:
        from authlib.integrations.requests_client import OAuth2Session
    except ImportError:
        raise TestFailure(
            "Missing OAuth dependency: install Authlib and requests"
        ) from None
    return OAuth2Session(
        client_id=config.client_id,
        client_secret=config.client_secret,
        token_endpoint_auth_method=config.auth_method,
        scope=config.scope,
    )


def get_access_token(config, diagnostics):
    def check_token_response(response):
        diagnostics["oauth_http_status"] = response.status_code
        if response.status_code != 200:
            raise TestFailure("OAuth token endpoint returned a non-200 HTTP status")
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise TestFailure("OAuth token response exceeded the size limit")
        return response

    try:
        with new_oauth_session(config) as client:
            client.register_compliance_hook("access_token_response", check_token_response)
            token = client.fetch_token(
                config.token_url,
                grant_type="client_credentials",
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
            )
            if not isinstance(token, dict):
                raise TestFailure("OAuth server did not return a token object")
            access_token = token.get("access_token")
            token_type = token.get("token_type")
            if (
                not isinstance(access_token, str)
                or len(access_token) > 16384
                or not BEARER_TOKEN_PATTERN.fullmatch(access_token)
                or not isinstance(token_type, str)
                or token_type.lower() != "bearer"
            ):
                raise TestFailure("OAuth server did not return a valid Bearer token")
            expires_in = token.get("expires_in")
            if expires_in is not None:
                if type(expires_in) is not int or expires_in <= 0:
                    raise TestFailure("OAuth server returned an invalid token lifetime")
            if client.token.is_expired(leeway=0):
                raise TestFailure("OAuth server returned an already expired token")
            diagnostics["oauth_token_obtained"] = True
            return access_token
    except TestFailure:
        raise
    except Exception:
        raise TestFailure(
            "OAuth token request failed; sensitive details suppressed"
        ) from None


def make_request(fields, access_token):
    return urllib.request.Request(
        INTELLIGENCE_URL,
        data=urllib.parse.urlencode(fields).encode("utf-8"),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Bearer " + access_token,
        },
    )


def read_response(response):
    try:
        with response:
            status = response.code
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except (OSError, ValueError, http.client.HTTPException):
        raise TestFailure("Could not read the HTTP response") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TestFailure("Response exceeded the size limit")
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError):
        body = None
    return status, body if isinstance(body, dict) else None


def validated_output_values(values):
    """Allowlist five keys; invalid values become None; score stays an int."""
    level = values.get("risk_level")
    recommendation = values.get("recommendation")
    score = values.get("risk_score")
    result = {
        "risk_level": level
        if isinstance(level, str) and level in RISK_LEVELS else None,
        "recommendation": recommendation
        if isinstance(recommendation, str) and recommendation in RECOMMENDATIONS
        else None,
        "risk_score": score
        if type(score) is int and 0 <= score <= 1000 else None,
    }
    for name in CORRELATION_OUTPUTS:
        value = values.get(name)
        result[name] = (
            value if isinstance(value, str)
            and IDENTIFIER_PATTERN.fullmatch(value) else None
        )
    return result


def extract_outputs(body, expected_external_id):
    """Explicit response-to-output mapping; require the correlation ID echo."""
    risk = body.get("risk")
    risk = risk if isinstance(risk, dict) else {}
    outputs = validated_output_values({
        "risk_level": risk.get("level"),
        "recommendation": risk.get("recommendation"),
        "risk_score": risk.get("score"),
        "reference_id": body.get("reference_id"),
        "external_id": body.get("external_id"),
    })
    if outputs["external_id"] != expected_external_id:
        outputs["external_id"] = None
    return outputs


def validate_assessment(http_status, api_code, outputs, diagnostics):
    if type(http_status) is not int or not 200 <= http_status < 300:
        raise TestFailure("Intelligence returned a non-success HTTP status")
    if type(api_code) is int and api_code == API_PARTIAL_SUCCESS_CODE:
        raise TestFailure("Partial success is not a fully passed integration test")
    if type(api_code) is not int or api_code != API_SUCCESS_CODE:
        raise TestFailure("Intelligence did not report status.code=300")
    checked = validated_output_values(outputs)
    invalid = [name for name in OUTPUT_NAMES if checked[name] is None]
    if invalid:
        diagnostics["missing_or_invalid_outputs"] = invalid
        raise TestFailure("Missing or invalid required outputs")


def failure_outputs(outputs):
    checked = validated_output_values(outputs)
    return {
        name: checked[name] for name in CORRELATION_OUTPUTS
        if checked[name] is not None
    }


def serialize_actions_outputs(report):
    checked = validated_output_values(report["outputs"])
    success = report["result"] == "PASS"
    if success and any(checked[name] is None for name in OUTPUT_NAMES):
        raise TestFailure("Required outputs unavailable")
    return {
        name: str(checked[name])
        if checked[name] is not None and (success or name in CORRELATION_OUTPUTS)
        else ""
        for name in OUTPUT_NAMES
    }


def publish_actions(report):
    values = serialize_actions_outputs(report)
    success = report["result"] == "PASS"
    heading = (
        "PASS — valid QA assessment" if success
        else "FAIL — technical error, not a valid risk assessment"
    )
    lines = [
        "## Intelligence QA PoC", "", heading, "",
        "Authentication configured: OAuth2 Client Credentials, then Bearer. "
        "Risk policy was not tested.", "",
    ]
    diagnostics = report["diagnostics"]
    for label in (
        "oauth_http_status", "intelligence_http_status", "intelligence_status_code"
    ):
        value = diagnostics.get(label)
        if type(value) is int:
            lines.append(f"- {label}: `{value}`")
    if diagnostics.get("oauth_token_obtained") is True:
        lines.append("- OAuth Bearer token obtained; value not displayed.")
    if not success:
        lines.extend([
            "", "Risk outputs are empty. Any correlation IDs below are diagnostic only."
        ])
    lines.extend(["", "| Output | Value |", "| --- | --- |"])
    for name, value in values.items():
        display = f"`{value}`" if value else "(empty)"
        lines.append(f"| {name} | {display} |")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        handle.write("".join(f"{name}={value}\n" for name, value in values.items()))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main():
    report = {
        "result": "FAIL", "stage": "inputs", "outputs": {},
        "diagnostics": {
            "authentication_mode": "oauth2_client_credentials", "environment": "qa"
        },
    }
    diagnostics = report["diagnostics"]
    try:
        if in_actions() and not all(
            os.environ.get(name) for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")
        ):
            raise TestFailure("GitHub runner output files are unavailable")
        config = read_oauth_config()
        phone = read_input(
            "TEST_PHONE_NUMBER", "Authorized QA test phone, country code included (hidden): "
        ).strip()
        event = os.environ.get("TS_ACCOUNT_LIFECYCLE_EVENT", "create")
        if event not in LIFECYCLE_EVENTS:
            raise TestFailure("Invalid account_lifecycle_event")
        if not re.fullmatch(r"\+?[1-9][0-9]{1,14}", phone):
            raise TestFailure("Use an international phone number, digits only with an optional leading +")
        external_id = "online-qa-" + uuid.uuid4().hex
        report["stage"] = "oauth_token"
        access_token = get_access_token(config, diagnostics)
        del config
        report["stage"] = "intelligence"
        request = make_request({
            "phone_number": phone.lstrip("+"),
            "account_lifecycle_event": event,
            "external_id": external_id,
        }, access_token)
        del access_token, phone
        try:
            response = OPENER.open(request, timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            response = error
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            raise TestFailure("Network, DNS, TLS or timeout error") from None
        diagnostics["intelligence_http_status"] = response.code
        status, body = read_response(response)
        del request
        if body is None:
            raise TestFailure("Intelligence did not return a JSON object")
        report["stage"] = "contract"
        api_status = body.get("status")
        api_code = api_status.get("code") if isinstance(api_status, dict) else None
        if type(api_code) is int:
            diagnostics["intelligence_status_code"] = api_code
        report["outputs"] = extract_outputs(body, external_id)
        del body
        validate_assessment(status, api_code, report["outputs"], diagnostics)
        report["result"], report["stage"] = "PASS", "complete"
        diagnostics["message"] = (
            "QA transaction completed using OAuth2 Client Credentials and Bearer; "
            "all five outputs validated. Risk policy was not tested."
        )
        exit_code = 0
    except TestFailure as error:
        diagnostics["message"], exit_code = str(error), 1
    except KeyboardInterrupt:
        diagnostics["message"], exit_code = "Interrupted", 130
    except Exception as error:
        diagnostics.update(
            message="Unexpected local error; sensitive details suppressed",
            exception_type=type(error).__name__,
        )
        exit_code = 1
    if report["result"] != "PASS":
        report["outputs"] = failure_outputs(report["outputs"])
    if in_actions():
        try:
            publish_actions(report)
        except Exception:
            report["result"], report["stage"] = "FAIL", "runner_outputs"
            report["outputs"] = failure_outputs(report["outputs"])
            diagnostics["message"] = "Could not publish GitHub outputs or summary; details suppressed"
            exit_code = 1
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())