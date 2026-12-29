"""The browser, GUI and provider discovery are always mocked in launcher tests."""
import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop
import workspace_app


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "project folder" / "MERIT.db"
        remember=desktop._remember_address
        self.enterContext(patch.object(desktop, "_remember_address",
            side_effect=lambda port: remember(port) if desktop.DATABASE == self.path.resolve() else None))
        self.open = self.enterContext(patch.object(desktop.webbrowser, "open", return_value=True))
        self.alert = self.enterContext(patch.object(desktop, "alert"))
        self.discover = self.enterContext(patch.object(desktop.consult, "discover", return_value={}))
        self.enterContext(patch.object(desktop.connections, "restore", return_value={}))

    def test_alias_is_only_a_direct_desktop_redirect(self):
        with workspace_app.server(self.path,0) as srv:
            thread=threading.Thread(target=srv.serve_forever,args=(.03,),daemon=True)
            thread.start()
            def get(path="/", **headers):
                conn=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=4)
                try:
                    conn.request("GET",path,headers={"Host":"merit.localhost:"+str(srv.server_port),**headers})
                    r=conn.getresponse()
                    return r.status,r.getheader("Location"),r.read()
                finally:
                    conn.close()
            try:
                self.assertEqual(get()[0],403)
                srv.desktop=True
                self.assertEqual(get(),(302,srv.origin+"/",b""))
                for path in ["/api/state","/api/run","/app.js","/?next=remote","//other"]:
                    self.assertEqual(get(path)[0],403)
                self.assertEqual(get(Origin="http://other.invalid")[0],403)
                self.assertEqual(get(**{"Sec-Fetch-Site":"cross-site"})[0],403)
                srv.phone_login=True
                self.assertEqual(get()[0],403)
            finally:
                srv.shutdown()
                thread.join()

    def test_app_only_opens_matching_private_session(self):
        import merit_app
        env={"desktop":True,"rooms":{},"connection_mode":"hybrid"}
        port=desktop.APP_PORT
        with patch.object(desktop,"running",return_value=env), patch.object(
                desktop,"_remember_address"), patch.object(merit_app,"app_browser",
                return_value=Path("msedge.exe")), patch.object(merit_app.subprocess,"Popen") as spawn:
            merit_app.show(port)
            self.assertIn("--app=http://127.0.0.1:8768/",spawn.call_args.args[0])
            spawn.reset_mock()
            env["connection_mode"]="custom"
            with self.assertRaises(desktop.LaunchError):
                merit_app.show(port)
            with self.assertRaises(desktop.LaunchError):
                merit_app.show(8766)
            spawn.assert_not_called()

    def test_address_contains_only_loopback_and_port(self):
        self.path.parent.mkdir()
        with patch.object(desktop, "DATABASE", self.path.resolve()):
            desktop._remember_address(52104)
            desktop._remember_address(51321)
            self.assertEqual((self.path.parent/"last-session.txt").read_text(),"http://127.0.0.1:51321/\n")

    def test_defaults_and_gui_errors(self):
        self.enterContext(patch.object(desktop, "_listening",return_value=False))
        with patch.object(desktop, "launch", side_effect=desktop.LaunchError("Test error")) as launch:
            self.assertEqual(desktop.main([], graphical=True), 1)
            launch.assert_called_once_with(Path(desktop.__file__).resolve().parent / "data" / "MERIT.db", 8766)
            self.alert.assert_called_once_with("Test error")

    def test_click_launch_reopen_and_stop(self):
        def visit(url, new):
            self.assertEqual(new, 2)
            port = int(url.rsplit(":", 1)[1].rstrip("/"))
            self.assertEqual(url, f"http://127.0.0.1:{port}/")
            state = desktop.running(self.path, port)
            self.assertTrue(state["desktop"])
            self.assertEqual(state["runs"], [])
            with patch.object(desktop.webbrowser, "open", return_value=True) as again:
                desktop.launch(self.path, port)
                again.assert_called_once_with(url, new=2)
            with self.assertRaises(desktop.LaunchError):
                desktop.stop(self.path.with_name("different.db"), port)
            with self.assertRaises(ValueError):
                desktop._request(port, "wrong-token")
            self.assertTrue(desktop.running(self.path, port)["desktop"])
            self.assertEqual(desktop.main(["--stop","--db",str(self.path),"--port",str(port)]), 0)
            return True

        self.open.side_effect = visit
        desktop.launch(self.path, 0)
        self.open.assert_called_once()
        self.discover.assert_called_once_with(True, True, isolated=True)
        self.alert.assert_not_called()

    def test_shutdown_forbidden_for_console(self):
        with workspace_app.server(self.path, 0) as srv:
            worker = threading.Thread(target=srv.serve_forever, args=(.03,), daemon=True)
            worker.start()
            try:
                port = srv.server_port
                with self.assertRaisesRegex(desktop.LaunchError, "console"):
                    desktop.stop(self.path, port)
                with self.assertRaises(ValueError):
                    desktop._request(port, srv.token)
                self.assertFalse(desktop.running(self.path, port)["desktop"])
            finally:
                srv.shutdown()
                worker.join()

    def test_timeout_does_not_report_a_different_workspace(self):
        with patch.object(desktop, "_listening", return_value=True), \
                patch.object(desktop, "_request", side_effect=TimeoutError) as probe:
            with self.assertRaisesRegex(desktop.LaunchError, "could not verify.*8766") as failure:
                desktop.launch(self.path, 8766)
            self.assertNotIn("already in use", str(failure.exception))
            probe.assert_called_once_with(8766)
            self.open.assert_not_called()
            self.assertFalse(self.path.exists())

    def test_reject_conflict_without_opening_browser(self):
        for response in ({}, {"instance": "another database"}, http.client.BadStatusLine("invalid")):
            with patch.object(desktop, "_listening", return_value=True), \
                 patch.object(desktop, "_request", return_value=response,
                              side_effect=response if isinstance(response, Exception) else None):
                with self.assertRaisesRegex(desktop.LaunchError, "already in use"):
                    desktop.launch(self.path, 8766)
                self.open.assert_not_called()
                self.assertFalse(self.path.exists())

    def test_unavailable_browser_closes_local_listener(self):
        self.open.return_value = False
        with self.assertRaisesRegex(desktop.LaunchError, "default browser"):
            desktop.launch(self.path, 0)
        url = self.open.call_args.args[0]
        port = int(url.rsplit(":", 1)[1].rstrip("/"))
        self.assertFalse(desktop._listening(port))

    def test_launcher_syntax_and_mac_line_endings(self):
        base = Path(desktop.__file__).resolve().parent
        compile((base/"Open-MERIT.pyw").read_text(encoding="utf-8"), "Open-MERIT.pyw", "exec")
        command = (base/"Open-MERIT.command").read_bytes()
        self.assertTrue(command.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", command)


if __name__ == "__main__":
    unittest.main()
