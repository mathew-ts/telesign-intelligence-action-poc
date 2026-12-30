#!/usr/bin/env python3
"""QA Basic-auth PoC; Python 3.10+ standard library. Not an OAuth implementation.
Local CLI: hidden prompts or environment inputs. GitHub: noninteractive inputs,
five allowlisted outputs and a sanitized summary. No retries or risk policy.
"""
import base64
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

INTELLIGENCE_URL = "https://detect-qa.telesign.com/intelligence/phone"
TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 1024 * 1024
LIFECYCLE_EVENTS = ("create", "sign-in", "transact", "update", "delete")
OUTPUT_NAMES = ("risk_level", "recommendation", "risk_score", "reference_id", "external_id")

class TestFailure(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = urllib.request.build_opener(NoRedirect())

def in_actions():
    return os.environ.get("GITHUB_ACTIONS") == "true"

def read_input(name, prompt):
    value = os.environ.get(name)
    if value is None:
        if in_actions() or not sys.stdin.isatty():
            raise TestFailure("Missing input: " + name)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass(prompt)
        except (getpass.GetPassWarning, EOFError):
            raise TestFailure("Hidden input unavailable: " + name) from None
    if not value:
        raise TestFailure("Empty input: " + name)
    if "\r" in value or "\n" in value:
        raise TestFailure("Input contains a line break: " + name)
    return value

def make_request(fields, customer_id, api_key):
    encoded = base64.b64encode((customer_id + ":" + api_key).encode("utf-8")).decode("ascii")
    return urllib.request.Request(INTELLIGENCE_URL,
        data=urllib.parse.urlencode(fields).encode("utf-8"), method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded",
                 "Authorization": "Basic " + encoded})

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

def publish_actions(report):
    entries = []
    for key in OUTPUT_NAMES:
        value = report["outputs"].get(key)
        if value is None:
            continue
        text = str(value)
        if not text or len(text) > 128 or not re.fullmatch(r"[A-Za-z0-9-]+", text):
            raise TestFailure("Unsafe output refused")
        entries.append((key, text))
    success = report["result"] == "PASS"
    if success and len(entries) != len(OUTPUT_NAMES):
        raise TestFailure("Required outputs unavailable")
    heading = "PASS — valid QA assessment" if success else "FAIL — technical error, not a valid risk assessment"
    lines = ["## Intelligence QA PoC", "", heading, "",
             "Authentication: API key Basic. OAuth and risk policy were not tested.", ""]
    for label in ("intelligence_http_status", "intelligence_status_code"):
        value = report["diagnostics"].get(label)
        if type(value) is int:
            lines.append(f"- {label}: `{value}`")
    if entries:
        lines.extend(["", "| Output | Value |", "| --- | --- |"])
        lines.extend(f"| {key} | `{value}` |" for key, value in entries)
    # File paths are supplied by the runner, never by Action inputs.
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        handle.write("".join(f"{key}={value}\n" for key, value in entries))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

def main():
    report = {"result": "FAIL", "stage": "inputs", "outputs": {},
              "diagnostics": {"authentication_mode": "api_key_basic", "environment": "qa"}}
    diagnostics = report["diagnostics"]
    try:
        if in_actions() and not all(os.environ.get(n) for n in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")):
            raise TestFailure("GitHub runner output files are unavailable")
        customer_id = read_input("TELESIGN_CUSTOMER_ID", "QA Customer ID (hidden): ").strip()
        api_key = read_input("TELESIGN_API_KEY", "QA API key (hidden): ")
        phone = read_input("TEST_PHONE_NUMBER", "Authorized QA test phone, country code included (hidden): ").strip()
        event = os.environ.get("TS_ACCOUNT_LIFECYCLE_EVENT", "create")
        if event not in LIFECYCLE_EVENTS:
            raise TestFailure("Invalid account_lifecycle_event")
        if not customer_id or ":" in customer_id:
            raise TestFailure("Customer ID is empty or contains an invalid colon")
        if not re.fullmatch(r"\+?[1-9][0-9]{1,14}", phone):
            raise TestFailure("Use an international phone number, digits only with an optional leading +")
        external_id = "online-qa-" + uuid.uuid4().hex
        report["stage"] = "intelligence"
        request = make_request({"phone_number": phone.lstrip("+"), "account_lifecycle_event": event,
                                "external_id": external_id}, customer_id, api_key)
        del customer_id, api_key, phone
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
        api_status = body.get("status")
        api_code = api_status.get("code") if isinstance(api_status, dict) else None
        if type(api_code) is int:
            diagnostics["intelligence_status_code"] = api_code
        risk = body.get("risk")
        risk = risk if isinstance(risk, dict) else {}
        level, recommendation, score = risk.get("level"), risk.get("recommendation"), risk.get("score")
        reference_id = body.get("reference_id")
        outputs = {
            "risk_level": level if level in ("low", "medium-low", "medium", "medium-high", "high") else None,
            "recommendation": recommendation if recommendation in ("allow", "flag", "block") else None,
            "risk_score": score if type(score) is int and 0 <= score <= 1000 else None,
            "reference_id": reference_id if isinstance(reference_id, str) and re.fullmatch(r"[A-Za-z0-9-]{1,128}", reference_id) else None,
            "external_id": external_id if body.get("external_id") == external_id else None,
        }
        report["outputs"] = outputs
        del body, risk
        if not 200 <= status < 300:
            raise TestFailure("Intelligence returned a non-success HTTP status")
        if api_code == 301:
            raise TestFailure("Partial success is not a fully passed integration test")
        if type(api_code) is not int or api_code != 300:
            raise TestFailure("Intelligence did not report status.code=300")
        invalid = [key for key, value in outputs.items() if value is None]
        if invalid:
            diagnostics["missing_or_invalid_outputs"] = invalid
            raise TestFailure("Missing or invalid required outputs")
        report["result"], report["stage"] = "PASS", "complete"
        diagnostics["message"] = "Real QA transaction completed using API key Basic authentication; all five outputs validated. OAuth and risk policy were not tested."
        exit_code = 0
    except TestFailure as error:
        diagnostics["message"], exit_code = str(error), 1
    except KeyboardInterrupt:
        diagnostics["message"], exit_code = "Interrupted", 130
    except Exception as error:
        diagnostics.update(message="Unexpected local error; sensitive details suppressed", exception_type=type(error).__name__)
        exit_code = 1
    if report["result"] != "PASS":
        report["outputs"] = {key: value for key, value in report["outputs"].items()
                             if key in ("reference_id", "external_id") and value is not None}
    if in_actions():
        try:
            publish_actions(report)
        except Exception:
            report["result"], report["stage"] = "FAIL", "runner_outputs"
            diagnostics["message"] = "Could not publish GitHub outputs or summary; details suppressed"
            exit_code = 1
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return exit_code

if __name__ == "__main__":
    sys.exit(main())
