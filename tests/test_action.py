"""Synthetic offline tests only; all HTTP requests are replaced with a fake."""
import base64, contextlib, importlib.util, io, json, os, sys, tempfile, unittest
import urllib.error, urllib.parse
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('app', ROOT/'scripts/intelligence_online_qa.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class Response:
    def __init__(self, status, raw): self.code, self.raw = status, raw
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, size): return self.raw[:size]

class Fake:
    def __init__(self, change=None, status=200, raw=None, error=None, http_error=False):
        self.change, self.status, self.raw, self.error = change, status, raw, error
        self.http_error, self.requests = http_error, []
    def open(self, request, timeout):
        self.requests.append(request)
        if self.error: raise self.error
        f = urllib.parse.parse_qs(request.data.decode())
        body = dict(status=dict(code=300), risk=dict(level='medium-high', recommendation='block', score=765),
                    reference_id='A'*32, external_id=f['external_id'][0], excluded='RAW-MUST-NOT-APPEAR')
        if self.change: self.change(body)
        raw = self.raw if self.raw is not None else json.dumps(body).encode()
        if self.http_error:
            raise urllib.error.HTTPError(request.full_url, self.status, 'hidden', {}, io.BytesIO(raw))
        return Response(self.status, raw)

class Tests(unittest.TestCase):
    def case(self, fake=None, override=None, remove=(), actions=True):
        fake = fake or Fake()
        with tempfile.TemporaryDirectory() as d:
            o, s = Path(d)/'outputs', Path(d)/'summary'
            env = dict(TELESIGN_CUSTOMER_ID='synthetic-customer', TELESIGN_API_KEY='synthetic-key+/=',
                       TEST_PHONE_NUMBER='+15555550199', TS_ACCOUNT_LIFECYCLE_EVENT='create')
            if actions: env.update(GITHUB_ACTIONS='true', GITHUB_OUTPUT=str(o), GITHUB_STEP_SUMMARY=str(s))
            env.update(override or {})
            for k in remove: env.pop(k, None)
            buf = io.StringIO()
            with patch.dict(os.environ, env, clear=True), patch.object(app, 'OPENER', fake), contextlib.redirect_stdout(buf):
                code = app.main()
            out = o.read_text() if o.is_file() else ''
            summary = s.read_text() if s.is_file() else ''
            for secret in ('synthetic-customer', 'synthetic-key+/=', '15555550199', 'RAW-MUST-NOT-APPEAR'):
                self.assertNotIn(secret, buf.getvalue()+out+summary)
            return code, json.loads(buf.getvalue()), out, summary, fake

    def test_success_exports_exactly_five_outputs_even_when_block(self):
        code, r, out, summary, f = self.case()
        self.assertEqual(code, 0)
        self.assertEqual(r['result'], 'PASS')
        self.assertEqual(set(dict(x.split('=', 1) for x in out.splitlines())), set(app.OUTPUT_NAMES))
        self.assertIn('risk_score=765\n', out)
        self.assertIn('recommendation=block\n', out)
        self.assertIn('PASS', summary)
        self.assertEqual(len(f.requests), 1)

    def test_all_lifecycle_events_and_default(self):
        for event in app.LIFECYCLE_EVENTS:
            with self.subTest(event=event):
                code, _, _, _, f = self.case(override={'TS_ACCOUNT_LIFECYCLE_EVENT': event})
                self.assertEqual(code, 0)
                self.assertEqual(urllib.parse.parse_qs(f.requests[0].data.decode())['account_lifecycle_event'], [event])
        _, _, _, _, f = self.case(remove=('TS_ACCOUNT_LIFECYCLE_EVENT',))
        self.assertEqual(urllib.parse.parse_qs(f.requests[0].data.decode())['account_lifecycle_event'], ['create'])

    def test_missing_inputs_never_prompt_or_send(self):
        for key in ('TELESIGN_CUSTOMER_ID', 'TELESIGN_API_KEY', 'TEST_PHONE_NUMBER'):
            with self.subTest(key=key), patch.object(app.getpass, 'getpass', side_effect=AssertionError('prompt')):
                code, _, _, _, f = self.case(remove=(key,))
                self.assertEqual(code, 1)
                self.assertFalse(f.requests)

    def test_invalid_inputs_rejected_before_network(self):
        cases = [('TS_ACCOUNT_LIFECYCLE_EVENT', 'bad\n::error::x'), ('TELESIGN_CUSTOMER_ID', 'bad:customer'),
                 ('TELESIGN_API_KEY', ''), ('TELESIGN_API_KEY', 'key\r\nX: value'),
                 ('TEST_PHONE_NUMBER', 'not-a-number'), ('TEST_PHONE_NUMBER', '1'*16)]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                code, _, _, _, f = self.case(override={key:value})
                self.assertEqual(code, 1)
                self.assertFalse(f.requests)

    def test_request_format_basic_fixed_https_endpoint(self):
        _, _, _, _, f = self.case()
        r = f.requests[0]
        expected = base64.b64encode(b'synthetic-customer:synthetic-key+/=').decode()
        self.assertEqual(r.get_header('Authorization'), 'Basic '+expected)
        self.assertEqual(r.full_url, 'https://detect-qa.telesign.com/intelligence/phone')
        self.assertEqual(r.get_method(), 'POST')
        self.assertEqual(r.get_header('Content-type'), 'application/x-www-form-urlencoded')
        self.assertEqual(urllib.parse.parse_qs(r.data.decode())['phone_number'], ['15555550199'])

    def test_http_failure_preserves_correlation_not_risk(self):
        code, r, out, summary, _ = self.case(Fake(change=lambda b:b.update(status={'code':10028}), status=401, http_error=True))
        self.assertEqual(code, 1)
        self.assertEqual(r['diagnostics']['intelligence_http_status'], 401)
        self.assertEqual(r['diagnostics']['intelligence_status_code'], 10028)
        self.assertIn('reference_id=', out)
        self.assertNotIn('risk_score=', out)
        self.assertIn('technical error', summary)

    def test_partial_or_wrong_status_fails(self):
        for status in (301, 500, '300', None):
            with self.subTest(status=status):
                self.assertEqual(self.case(Fake(change=lambda b:b.update(status={'code':status})))[0], 1)

    def test_missing_risk_and_invalid_enums(self):
        for change in (lambda b:b.pop('risk'), lambda b:b['risk'].pop('level'),
                       lambda b:b['risk'].update(level='unknown'), lambda b:b['risk'].update(recommendation='unknown')):
            self.assertEqual(self.case(Fake(change=change))[0], 1)

    def test_score_bounds_and_types(self):
        for score, expected in ((0,0), (1000,0), (-1,1), (1001,1), (True,1), ('765',1)):
            with self.subTest(score=score):
                self.assertEqual(self.case(Fake(change=lambda b:b['risk'].update(score=score)))[0], expected)

    def test_external_id_must_match(self):
        code, _, out, _, _ = self.case(Fake(change=lambda b:b.update(external_id='wrong')))
        self.assertEqual(code, 1)
        self.assertNotIn('external_id=', out)

    def test_output_and_markdown_injection_refused(self):
        for ref in ('abc\nrisk_score=0', '[click](<redacted URL>)', 'X'*129):
            with self.subTest(ref=ref):
                code, _, out, summary, _ = self.case(Fake(change=lambda b:b.update(reference_id=ref)))
                self.assertEqual(code, 1)
                self.assertNotIn('reference_id=', out)
                self.assertNotIn('<redacted URL>', summary)
                self.assertNotIn('risk_score=0', out)

    def test_malformed_and_oversized_response(self):
        for raw in (b'<html>error</html>', b'[]', b'null', b'not-json', b'x'*(app.MAX_RESPONSE_BYTES+1)):
            self.assertEqual(self.case(Fake(raw=raw))[0], 1)

    def test_network_failure_has_no_retry(self):
        code, _, _, _, f = self.case(Fake(error=urllib.error.URLError('synthetic-key+/=')))
        self.assertEqual(code, 1)
        self.assertEqual(len(f.requests), 1)
        self.assertIsNone(app.NoRedirect().redirect_request(None, None, 302, '', {}, '<redacted URL>'))

    def test_local_cli_mode_retained(self):
        code, r, out, summary, _ = self.case(actions=False)
        self.assertEqual(code, 0)
        self.assertEqual(r['result'], 'PASS')
        self.assertEqual(out+summary, '')

    def test_runner_file_errors_fail_safely(self):
        code, _, _, _, f = self.case(remove=('GITHUB_OUTPUT',))
        self.assertEqual(code, 1)
        self.assertFalse(f.requests)
        with tempfile.TemporaryDirectory() as d:
            code, r, _, _, _ = self.case(override={'GITHUB_OUTPUT':d})
        self.assertEqual(code, 1)
        self.assertEqual(r['stage'], 'runner_outputs')

    def test_yaml_contract_static(self):
        a = (ROOT/'action.yml').read_text()
        w = (ROOT/'.github/workflows/intelligence-poc.yml').read_text()
        self.assertIn('using: composite', a)
        self.assertIn('ACTION_ROOT: ${{ github.action_path }}', a)
        self.assertIn('uses: ./\n        env:\n          TELESIGN_API_KEY: ${{ secrets.TELESIGN_API_KEY }}', w)
        for key in app.OUTPUT_NAMES:
            self.assertIn('${{ steps.assess.outputs.'+key+' }}', a)
            self.assertIn('${{ steps.intelligence.outputs.'+key+' }}', w)
        for key in ('customer-id', 'phone-number', 'account-lifecycle-event'):
            self.assertIn('  '+key+':', a)
            self.assertIn(key+': ${{ inputs.'+key.replace('-', '_')+' }}', w)
        # Static string contract checks, NOT a YAML parser or GitHub validation.

if __name__ == '__main__': unittest.main()
