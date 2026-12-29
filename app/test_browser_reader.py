"""Synthetic DNS, TLS and HTTP. All network entry points are replaced."""
from io import BytesIO
import socket
import unittest
from unittest.mock import MagicMock, patch

import browser_reader as reader
from browser_session import BrowserSessions


BASE = "https://docs.example.org/"
PUBLIC = "93.184.216.34"


def dns(ip=PUBLIC):
    if ":" in ip:
        return (socket.AF_INET6,socket.SOCK_STREAM,6,"",(ip,443,0,0))
    return (socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,443))


def wire(body=b"hello", *, status=200, mime="text/html", headers=""):
    if isinstance(body, str):
        body = body.encode()
    kind = f"Content-Type: {mime}\r\n" if mime else ""
    return BytesIO(f"HTTP/1.1 {status} Status\r\n{kind}{headers}\r\n".encode() + body)


def redirect(url):
    return wire(status=302, headers=f"Location: {url}\r\n")


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch.object(socket,"getaddrinfo",return_value=[dns()]))
        self.socket = self.enterContext(patch.object(socket,"socket"))
        self.tcp = self.socket.return_value.__enter__.return_value
        self.context = self.enterContext(patch.object(reader.ssl, "create_default_context")).return_value
        self.tls = self.context.wrap_socket.return_value
        self.tls.makefile.return_value = wire()

    def test_public_address_pinned_once_and_verified_by_name(self):
        page = reader.fetch("HTTPS://Docs.Example.org:443/intro?ref=ok#first")
        self.assertEqual(page["url"], BASE+"intro?ref=ok#first")
        self.assertEqual(page["text"], "hello")
        self.assertEqual(page["title"], "docs.example.org")
        self.resolve.assert_called_once_with("docs.example.org.",443,type=socket.SOCK_STREAM,proto=6)
        self.tcp.connect.assert_called_once_with((PUBLIC,443))
        self.context.wrap_socket.assert_called_once_with(self.tcp, server_hostname="docs.example.org")
        request = self.tls.sendall.call_args.args[0]
        self.assertTrue(request.startswith(b"GET /intro?ref=ok HTTP/1.1\r\n"))
        self.assertIn(b"Host: docs.example.org\r\n", request)
        for field in (b"#first", b"Authorization:", b"Cookie:", b"Referer:", b"Proxy-"):
            self.assertNotIn(field, request)

    def test_stop_while_resolving_or_completing_tls_prevents_http(self):
        control = reader.ReadControl()
        def lookup(*args, **kwargs):
            control.cancel()
            return [dns()]
        self.resolve.side_effect = lookup
        with self.assertRaisesRegex(ValueError, "cancelled"):
            reader.fetch(BASE, control=control)
        self.tcp.connect.assert_not_called()
        self.resolve.side_effect = None
        control = reader.ReadControl()
        def handshake(*args, **kwargs):
            control.cancel()
            return self.tls
        self.context.wrap_socket.side_effect = handshake
        with self.assertRaisesRegex(ValueError, "cancelled"):
            reader.fetch(BASE, control=control)
        self.tls.sendall.assert_not_called()
        self.tcp.shutdown.assert_called_once()

    def test_last_moment_double_approval_rebinding_has_no_second_connection(self):
        clock = [0]
        api = BrowserSessions(lambda: clock[0], require_choice=True)
        self.tls.makefile.return_value = wire('<a href="/move">Move</a>')
        self.resolve.side_effect = [[dns()], [dns("127.0.0.1")]]
        def owner(action, **kw):
            return api.handle(dict(run="r",action=action,**kw),{"one"},reader.fetch)
        original = owner("open", url=BASE, version=0)
        grant = owner("claim", version=original["version"], member="one")
        clock[0] = 59.9
        creds = dict(actor="one",token=grant["token"])
        choice = api.choose(dict(run="r",version=grant["version"],**creds), {"one"}, lambda _: "0")
        for _ in range(2):
            with self.assertRaises(ValueError):
                api.act(dict(action="follow",**choice),{"one"},reader.fetch,**creds)
        self.assertEqual(self.resolve.call_count,2)
        self.assertEqual(self.tcp.connect.call_count,1)
        self.assertEqual(self.tls.sendall.call_count,1)
        self.assertIsNone(owner("status")["controller"])

    def test_invalid_addresses_rejected_before_dns(self):
        for value in ("", None, 1, {}, "http://example.org", "file:///secret", "data:text/html,hello",
                      "//example.org", "https://example.org:444/", "https://localhost", "https://pi.local",
                      "https://host.home.arpa/", "https://server.corp/", "https://printer.internal/",
                      "https://192.168.0.1", "https://8.8.8.8/", "https://0x7f.0x0.0x0.0x1/",
                      "https://[::1]", "https://[2606:4700:4700::1111]", "https://host.localhost",
                      "https://user:pw@example.org/", "https://@example.org", "https://example.org\\@host.org",
                      BASE+"\tpath", BASE+"\r\nHeader: value", BASE+"x"*4096, BASE+"/example.org/",
                      "https://host%2elocal", "https://bad.host./", "https://bad..host/",
                      "https://a.\u202eorg/", BASE+"\ud800", "https://[host.org"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                reader.fetch(value)
        for suffix in ("?query=yes","#fragment"):
            with self.assertRaises(ValueError):
                reader.fetch(BASE+suffix, automated=True)
        self.resolve.assert_not_called()
        self.socket.assert_not_called()

    def test_nonpublic_answers_including_mixed_sets_reject_before_connect(self):
        for ip in ("127.0.0.1", "10.2.3.4", "100.64.0.1", "0.0.0.0", "192.168.1.1", "172.17.0.1",
                   "169.254.169.254", "192.0.2.3", "224.0.0.1", "::1", "::", "fe80::44", "fd00::1",
                   "ff02::1", "::ffff:8.8.8.8", "2002:7f00:1::1", "64:ff9b::7f00:1"):
            for rows in ([dns(ip)], [dns(),dns(ip)]):
                with self.subTest(ip=ip, mixed=len(rows)>1), self.assertRaises(ValueError):
                    self.resolve.return_value = rows
                    reader.fetch(BASE)
        self.socket.assert_not_called()

    def test_ipv6_and_fallback_stay_pinned_to_the_original_resolution(self):
        dest = "2606:4700:4700::1111"
        self.resolve.return_value = [dns(),dns(dest)]
        self.tcp.connect.side_effect = [OSError, None]
        self.assertEqual(reader.fetch(BASE)["text"], "hello")
        self.resolve.assert_called_once()
        self.assertEqual([c.args[0] for c in self.tcp.connect.call_args_list],[(PUBLIC,443),(dest,443)])

    def test_redirects_require_human_and_revalidate_every_hop(self):
        self.tls.makefile.side_effect = [redirect("/two"), redirect("https://other.example.org/")]
        self.resolve.side_effect = [[dns()],[dns()],[dns("10.1.2.3")]]
        with self.assertRaises(ValueError):
            reader.fetch(BASE)
        self.assertEqual(self.tcp.connect.call_count, 2)
        self.assertEqual([c.args[0] for c in self.resolve.call_args_list],
                         ["docs.example.org.","docs.example.org.","other.example.org."])
        self.resolve.side_effect = None
        self.tls.makefile.side_effect = [redirect("/two")]
        with self.assertRaisesRegex(ValueError,"Redirect blocked"):
            reader.fetch(BASE, automated=True)
        self.assertEqual(self.tcp.connect.call_count, 3)
        self.tls.makefile.side_effect = [redirect("http://public.example.org")]
        with self.assertRaises(ValueError):
            reader.fetch(BASE)
        self.assertEqual(self.tcp.connect.call_count, 4)

    def test_redirect_limit_and_no_cookie_jar(self):
        self.tls.makefile.side_effect = [redirect("next"), redirect("/two"),
                 wire(status=301,headers="Location: /three\r\nSet-Cookie: secret=never\r\n"),wire()]
        self.assertEqual(reader.fetch(BASE)["url"],BASE+"three")
        self.assertNotIn(b"secret",self.tls.sendall.call_args.args[0])
        self.tls.makefile.side_effect = [redirect("next") for _ in range(4)]
        with self.assertRaisesRegex(ValueError,"Redirect blocked"):
            reader.fetch(BASE)
        self.assertEqual(self.resolve.call_count,8)

    def test_extract_visible_text_filter_links_and_never_load_subresources(self):
        self.tls.makefile.return_value = wire("""
            <head><title>Docs &amp; notes</title><base href="https://unrelated.org/">
            <meta http-equiv=refresh content="0;url=https://unrelated.org/"></head>
            <h1>Guide</h1><!-- HIDDEN -->
            <script>HIDDEN</script><style>HIDDEN</style><template>HIDDEN</template>
            <svg><a href="/bad">HIDDEN</a></svg><img alt="HIDDEN" src="/track">
            <iframe src="/track">HIDDEN</iframe><input value="HIDDEN">
            <form>HIDDEN<input><button>HIDDEN</button></form><textarea>HIDDEN</textarea>
            <div hidden><div>HIDDEN</div>HIDDEN<a href="/bad">HIDDEN</a></div>
            <span style="color:red;display: none !important">HIDDEN</span>
            <span aria-hidden=true>HIDDEN</span><div style="visibility:hidden">HIDDEN</div>
            <p>Visit <a href="next">Next <b>page</b></a>.</p>
            <a href="/next">Duplicate</a><a href="javascript:void(0)">Ignore</a>
            <a href="https://u:p@example.org">Credentials</a><a href="http://example.org">Unsafe</a>
            <a href="https://other.example.org">Across</a><a href="#same">Anchor</a>
            <a href="/query?x=1&amp;y=2">Query</a><a href="/h"><span hidden>HIDDEN</span></a>
        """)
        page = reader.fetch(BASE)
        self.assertEqual(page["title"], "Docs & notes")
        self.assertIn("Guide\nVisit Next page.",page["text"])
        self.assertNotIn("HIDDEN",str(page))
        self.assertEqual(page["links"],[{"url":BASE+"next","title":"Next page"},
                         {"url":"https://other.example.org/","title":"Across"},
                         {"url":BASE+"query?x=1&y=2","title":"Query"}])
        self.assertEqual(self.tcp.connect.call_count, 1)

    def test_size_text_and_encoding_limits(self):
        huge = b"x"*(reader.MAX_BYTES+1)
        for msg in (wire(huge), wire(mime=None), wire(mime="bad-type"),
                    wire(headers="Content-Encoding: identity\r\nContent-Encoding: gzip\r\n"),
                    wire(headers="Content-Disposition: inline\r\nContent-Disposition: attachment\r\n"),
                    wire(headers="Transfer-Encoding: chunked\r\nTransfer-Encoding: identity\r\n"), wire(mime="image/jpeg"), wire(mime="text/html; charset=utf-7"),
                    wire(headers="Content-Encoding: gzip\r\n"), wire(headers="Content-Length: 999999999\r\n"),
                    wire(headers="Content-Type: application/xml\r\n"), wire(headers="Content-Length: 20\r\n"),
                    wire(headers="Content-Disposition: attachment\r\n"), wire(b"\x00"),
                    wire("<script>only script</script>"), wire(status=500),wire(status=401)):
            self.tls.makefile.return_value = msg
            with self.assertRaises(ValueError):
                reader.fetch(BASE)
        self.tls.makefile.return_value = wire("<title>Title</title>"+"<a href='/{0}'>Read {0}</a>".format(0)+
            "".join(f"<a href='/{i}'>Read {i}</a>" for i in range(1,70))+"z"*30000)
        page = reader.fetch(BASE)
        self.assertEqual(len(page["text"]),24000)
        self.assertEqual(len(page["links"]),50)
        self.assertTrue(page["truncated"])
        self.tls.makefile.return_value = wire(b"<b>caf\xe9</b>",mime="text/plain; charset=iso-8859-1")
        plain = reader.fetch(BASE)
        self.assertEqual(plain["text"],"<b>café</b>")
        self.assertFalse(plain["truncated"])
        self.assertEqual(plain["links"],[])

    def test_timeout_tls_and_resolver_errors_are_sanitized(self):
        self.resolve.side_effect = socket.gaierror("internal private detail")
        with self.assertRaisesRegex(ValueError, "^Could not read this page securely"):
            reader.fetch(BASE)
        self.resolve.side_effect = None
        self.context.wrap_socket.side_effect = reader.ssl.SSLCertVerificationError("private detail")
        with self.assertRaisesRegex(ValueError, "^Could not read this page securely"):
            reader.fetch(BASE)
        self.context.wrap_socket.side_effect = None
        with patch.object(reader,"MAX_SECONDS",0), self.assertRaises(ValueError):
            reader.fetch(BASE)
        self.tls.sendall.assert_not_called()

    def test_session_handoff_follows_only_the_chosen_index_with_the_real_reader(self):
        self.tls.makefile.side_effect = [
            wire('<a href="/a">One</a> <a href="https://other.org/">Cross</a> <a href="/b">Two</a>'),
            wire("Arrived")]
        api, members = BrowserSessions(), {"first","second"}
        page = api.handle(dict(run="room", action="open", url=BASE, version=0), members, reader.fetch)
        self.assertEqual(page["eligible"], [0,2])
        grant = api.handle(dict(run="room", action="claim", member="first", version=page["version"]),
                           members, reader.fetch)
        creds = dict(actor="first", token=grant["token"])
        ask = MagicMock(return_value="2")
        choice = api.choose(dict(run="room",version=grant["version"],**creds),members,ask)
        ask.assert_called_once_with({0:"One",2:"Two"})
        landed = api.act(dict(choice, action="follow"), members, reader.fetch, **creds)
        self.assertEqual(landed["page"]["text"],"Arrived")
        self.assertEqual(landed["page"]["url"],BASE+"b")
        self.assertIsNone(landed["controller"])
        self.assertEqual(self.resolve.call_count,2)


if __name__ == "__main__":
    unittest.main()
