"""Synthetic fixtures only. Real profiles, browser UI and internet requests are excluded."""
import ctypes as ct
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import chatgpt_plan as plan


def token(**extra):
    data = dict(token_type="Bearer", access_token="synthetic-access", refresh_token="synthetic-refresh",
                scope=plan._SCOPE, expires_in=3600, id_token="synthetic-jwt")
    return {**data, **extra}


def events(*items):
    return BytesIO(b"".join(b"data: "+json.dumps(i).encode()+b"\r\n\r\n" for i in items))


class PlanTests(unittest.TestCase):
    def stub(self, name, **props):
        mock = patch(name, **props)
        self.addCleanup(mock.stop)
        return mock.start()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stub("chatgpt_plan._PATH", new=Path(tmp.name)/"test.dpapi")
        self.browser = self.stub("chatgpt_plan._open_browser")
        self.conn = self.stub("chatgpt_plan.http.client.HTTPSConnection")
        if os.name != "nt":
            from contextlib import nullcontext
            self.stub("chatgpt_plan._exclusive", new=nullcontext)
            self.stub("chatgpt_plan._dpapi", new=lambda x, protect: x)

    def test_uuid_registration_has_urn_prefix_and_upgrades_bare_uuid(self):
        bare = "12345678-abcd-4def-8901-0123456789ab"
        self.assertEqual(plan._host_uri(bare), "urn:uuid:" + bare)
        first = plan._host_uri()
        self.assertRegex(first, r"^urn:uuid:[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")
        self.assertEqual(plan._host_uri(first), first)

    def test_callback(self):
        path = "/auth/callback?code=once&state=match"
        self.assertEqual(plan._callback(path, "match", "saved"), ("saved", "once"))
        self.assertEqual(plan._callback(path+"&client_id=issued", "match", None), ("issued","once"))
        self.assertIsNone(plan._callback(path+"&error=access_denied", "match", None))
        for value, saved in [(path,None), (path+"&state=match","saved"),
                             (path+"&client_id=other","saved"),
                             (path+"&client_id=dynamic_agent_client",None),
                             (path.replace("match","wrong"),"saved"),
                             ("https://example.net"+path,"saved")]:
            with self.assertRaises(ValueError):
                plan._callback(value, "match", saved)

    def test_no_inference_if_connection_changed(self):
        self.simulate_login()
        before = self.http.call_count
        with self.assertRaisesRegex(ValueError,"connection changed"):
            plan.ask("Hello","available",expected_connection="wrong")
        self.assertEqual(self.http.call_count,before)

    def test_pkce_authorization_without_browser_or_socket(self):
        fake = self.stub("chatgpt_plan.HTTPServer").return_value.__enter__.return_value
        fake.server_port = 54321
        def capture_request():
            url = urlsplit(self.browser.call_args.args[0])
            query = parse_qs(url.query)
            self.assertEqual(url.netloc, "auth.openai.com")
            self.assertEqual(query["redirect_uri"],["http://127.0.0.1:54321/auth/callback"])
            self.assertEqual(query["code_challenge_method"],["S256"])
            self.assertEqual(query["client_id"],["dynamic_agent_client"])
            self.assertEqual(query["agent_name_hint"],["MERIT"])
            self.assertEqual(query["ext_agent_host_id"],[host])
            self.assertNotIn("client_secret", query)
            self.assertNotIn("code_verifier", query)
            raise TimeoutError("synthetic")
        fake.handle_request.side_effect = capture_request
        with self.assertRaises(TimeoutError):
            host = plan._host_uri()
            plan._authorize({"host":host})

    def test_discovery_refuses_wrong_origin_and_redirects(self):
        resp = self.conn.return_value.getresponse.return_value
        resp.status = 200
        for url in ("https://auth.openai.com.evil.example/keys", "http://auth.openai.com/x",
                    "https://auth.openai.com@evil.example/keys", "https://auth.openai.com//other"):
            resp.read.return_value = json.dumps(dict(issuer=plan._ISSUER,jwks_uri=url)).encode()
            with self.assertRaises(ValueError):
                plan._http(plan._AUTH, plan._discovery_path("jwks_uri"))
        resp.status = 302
        with self.assertRaises(ValueError):
            plan._http(plan._AUTH, plan._TOKEN, form={"code":"fake"})
        self.assertTrue(all(c.args[0] == "auth.openai.com" for c in self.conn.call_args_list))

    def test_identity_and_claim_checks(self):
        self.stub("chatgpt_plan._discovery_path", return_value="/keys")
        self.stub("chatgpt_plan._http", return_value={"keys":[{"kid":"k","kty":"RSA"}]})
        verifier = self.stub("chatgpt_plan._verify_rsa")
        fields = dict(iss=plan._ISSUER,aud="issued",nonce="test",sub="account",iat=50,exp=101)
        def verify(alg="RS256", **changes):
            header = plan._b64(json.dumps(dict(alg=alg,kid="k")).encode())
            body = plan._b64(json.dumps({**fields,**changes}).encode())
            return plan._identity(header+"."+body+".YWJj","issued","test",100)
        self.assertEqual(verify()["sub"],"account")
        verifier.assert_called_once()
        for change in ({"alg":"none"}, {"aud":["issued","other"]}, {"aud":"other"},
                       {"iss":"https://not-openai.example"}, {"sub":""}, {"azp":"other"},
                       {"exp":99},{"nonce":"wrong"},{"iat":200},{"nbf":200}):
            with self.assertRaises(ValueError):
                verify(**change)
        verifier.side_effect = ValueError("invalid signature")
        with self.assertRaises(ValueError):
            verify()

    @unittest.skipUnless(os.name=="nt", "Windows native CNG test")
    def test_real_cng_signature_verification_with_ephemeral_fixture(self):
        cng = ct.WinDLL("bcrypt.dll", winmode=0x800)
        alg, key = ct.c_void_p(), ct.c_void_p()
        self.assertEqual(cng.BCryptOpenAlgorithmProvider(ct.byref(alg),"RSA",None,0),0)
        self.addCleanup(cng.BCryptCloseAlgorithmProvider,alg,0)
        self.assertEqual(cng.BCryptGenerateKeyPair(alg,ct.byref(key),2048,0),0)
        self.addCleanup(cng.BCryptDestroyKey,key)
        self.assertEqual(cng.BCryptFinalizeKeyPair(key,0),0)
        pub, size = ct.create_string_buffer(1024), ct.c_uint32()
        self.assertEqual(cng.BCryptExportKey(key,None,"RSAPUBLICBLOB",pub,1024,ct.byref(size),0),0)
        _,_,el,nl,_,_ = struct.unpack("<6I",pub.raw[:24])
        jwk = {"e":plan._b64(pub.raw[24:24+el]), "n":plan._b64(pub.raw[24+el:24+el+nl])}
        padding = ct.c_wchar_p("SHA256")
        raw = b"generated-test-message"
        buf = ct.create_string_buffer(256)
        self.assertEqual(cng.BCryptSignHash(key,ct.byref(padding),hashlib.sha256(raw).digest(),
                                            32,buf,256,ct.byref(size),2),0)
        plan._verify_rsa(jwk,raw,buf.raw)
        with self.assertRaises(ValueError):
            plan._verify_rsa(jwk,b"different",buf.raw)

    def test_complete_inference_or_fail_closed(self):
        first = dict(type="response.output_text.delta",delta="hello")
        self.assertEqual(plan._consume(events(first,dict(type="response.completed")))[0],"hello")
        for terminal in ("response.failed", "response.incomplete", "error", "no-completion"):
            with self.assertRaises(ValueError):
                plan._consume(events(first, dict(type=terminal)))

    def test_masks_private_stream_content_and_scopes_observers(self):
        records, inner = [], []
        wire = events({"type":"response.created"},
                      {"type":"response.reasoning_text.delta", "delta":"private"},
                      {"type":"response.output_text.delta", "delta":"A"},
                      {"type":"response.output_text.delta", "delta":"BC"},
                      {"type":"response.completed"})
        with plan.report_progress(lambda *r: records.append(r)):
            with plan.report_progress(lambda *r: inner.append(r)):
                self.assertEqual(plan._consume(BytesIO(b": private\n\n"+wire.getvalue()))[0],"ABC")
            with self.assertRaises(plan._Failure):
                plan._consume(events({"type":"response.in_progress"},{"type":"error"}))
        self.assertEqual(inner,[("streaming",0), ("accepted",0), ("streaming",0),
                                ("receiving",1), ("receiving",3), ("complete",3)])
        self.assertEqual(records,[("accepted",0)])
        self.assertIsNone(plan._PROGRESS.get())
        def broken(*_):
            raise RuntimeError("UI gone")
        with plan.report_progress(broken):
            self.assertEqual(plan._consume(BytesIO(wire.getvalue()))[0],"ABC")

    def test_size_incomplete_and_protocol_failures_are_not_auth_errors(self):
        def delta(s):
            return {"type":"response.output_text.delta","delta":s}
        large = "X"*65536
        self.assertEqual(plan._consume(events(delta(large),{"type":"response.completed"}))[0],large)
        cases = [
            (events(delta(large),delta("x")), "65,536"),
            (events({"type":"response.incomplete","response":{
                "incomplete_details":{"reason":"max_output_tokens"}}}),"output limit"),
            (events({"type":"response.completed","response":{"status":"failed"}}),"completed"),
            (events({"type":"response.completed"}),"no usable"),
            (events(delta("private")), "before completion"),
            (BytesIO(b"data: private\n\n"),"unreadable"),
            (BytesIO(b"data: "+b"x"*2_000_000),"size limit"),
        ]
        for wire, expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(plan._Failure,expected) as error:
                    plan._consume(wire)
                self.assertNotRegex(str(error.exception),r"private|Sign in")

    def test_absolute_deadline_even_with_stream_heartbeats(self):
        self.stub("chatgpt_plan._access",return_value="synthetic")
        # Start, preflight, post-request, first keepalive and expiry.
        self.stub("chatgpt_plan.time.monotonic",side_effect=[0,1,2,299,300])
        timer = self.stub("chatgpt_plan.threading.Timer")
        conn = self.conn.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.getheader.return_value = "text/event-stream"
        response.readline.side_effect = [b": heartbeat\n",b": next\n"]
        with self.assertRaisesRegex(plan._Failure,"5 minutes"):
            plan.ask("Hello","available")
        conn.request.assert_called_once()
        timer.assert_called_once_with(298,plan._expire,(conn.sock,))
        timer.return_value.start.assert_called_once()
        timer.return_value.cancel.assert_called_once()
        conn.close.assert_called_once()
        plan._expire(conn.sock)
        conn.sock.shutdown.assert_called_once_with(plan.socket.SHUT_RDWR)
        conn.sock.shutdown.side_effect = OSError("already closed")
        plan._expire(conn.sock)

    def test_stream_socket_and_profile_errors_never_echo_untrusted_details(self):
        conn = self.conn.return_value
        access = self.stub("chatgpt_plan._access",side_effect=TimeoutError("private"))
        with self.assertRaisesRegex(plan._Failure,"question was not sent"):
            plan.ask("Hello","available")
        conn.request.assert_not_called()
        access.side_effect = None
        access.return_value = "synthetic"
        for exc, expected in ((TimeoutError("private"), "stopped responding"),
                              (ConnectionResetError("private"),"before completion"),
                              (plan.http.client.IncompleteRead(b"private"),"before completion")):
            conn.reset_mock()
            conn.getresponse.side_effect = exc
            with self.assertRaisesRegex(plan._Failure,expected) as failure:
                plan.ask("Hello","available")
            self.assertNotRegex(str(failure.exception),r"private|Sign in")
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    def simulate_login(self):
        self.authorize = self.stub("chatgpt_plan._authorize",
            return_value=("issued","code","http://127.0.0.1:51800/auth/callback","verify","nonce"))
        self.identity = self.stub("chatgpt_plan._identity", return_value={"sub":"one","name":"Test"})
        self.http = self.stub("chatgpt_plan._http", side_effect=[
            token(), {"models":[{"slug":"available","visibility":"list","display_name":"Example"},
                                {"slug":"private","visibility":"hide"}]}])
        plan.login()

    def test_login_stream_payload_and_logout(self):
        self.simulate_login()
        self.assertTrue(plan.connected())
        self.assertEqual(plan.models(),["available"])
        self.assertEqual(plan.account(),"Test")
        self.assertTrue(plan.connection_id())
        self.assertNotIn("client_secret",self.http.call_args_list[0].kwargs["form"])
        if os.name=="nt":
            self.assertNotIn(b"synthetic-",plan._PATH.read_bytes())
        self.http.side_effect=[("Answer",dict(model="returned",usage={"input_tokens":4}))]
        with self.assertRaises(ValueError):
            plan.ask("Hello","private")
        result=plan.ask("Hello","available","medium")
        self.assertEqual(result[2],"Answer")
        self.assertEqual(result[3]["input"],4)
        self.assertEqual(self.http.call_args.args,(plan._API,"/v1/responses"))
        payload=self.http.call_args.kwargs["stream"]
        self.assertIs(payload["store"],False)
        self.assertIs(payload["stream"],True)
        self.assertEqual(payload["reasoning"]["effort"],"medium")
        self.http.side_effect=[{"issuer":plan._ISSUER,"revocation_endpoint":plan._ISSUER+"/revoke"},{}]
        plan.disconnect()
        self.assertEqual(self.http.call_args.args,(plan._AUTH,"/revoke"))
        self.assertFalse(plan.connected())
        self.assertEqual(plan.connection_id(),"")
        self.assertEqual(set(plan._load()),{"host","client","sub","connection"})

    def test_refresh_and_rotation_retry(self):
        self.simulate_login()
        prior = plan.connection_id()
        plan._store(dict(plan._load(),expires=time.time()-30))
        self.http.side_effect=[token(access_token="new",refresh_token="rotated")]
        self.identity.side_effect=[OSError("test"), {"sub":"one"}]
        with self.assertRaises(ValueError):
            plan.ask("hello","available")
        self.assertIn("pending",plan._load())
        self.assertEqual(plan._access("available"),"new")
        self.assertEqual(plan._load()["refresh"],"rotated")
        self.assertEqual(plan.connection_id(),prior)
        self.assertEqual(self.http.call_count,3)

    def test_denied_grant_and_sanitized_errors(self):
        for invalid in (token(scope="openid"),token(token_type="not-bearer"),
                        token(expires_in=0),token(refresh_token="")):
            with self.assertRaises(ValueError):
                plan._credentials(invalid)
        self.simulate_login()
        self.http.side_effect = OSError("synthetic secret payload")
        self.stub("chatgpt_plan.time.sleep")
        with self.assertRaisesRegex(ValueError, "Signed out locally"):
            plan.disconnect()
        self.assertFalse(plan.connected())


if __name__ == "__main__":
    unittest.main()
