"""Exercise the demo server's actual allowlist and all three decision stages."""
from contextlib import closing
import http.client
import gzip
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import review_demo as demo


class DemoTest(unittest.TestCase):
    def test_static_delivery_and_review(self):
        fixture=demo.FIXTURE
        app=demo.app
        d=self.enterContext(tempfile.TemporaryDirectory())
        path=Path(d)/"fixture.db"
        srv=self.enterContext(app.server(path,0,fixture))
        srv.desktop=True
        srv.RequestHandlerClass=demo.DemoHandler
        with closing(app.merit.connect(path,True)) as db:
            run=app.rooms.create(db,dict(mode="selected",members=list(fixture),title="test"),fixture)["run"]
        self.enterContext(patch.object(app.consult,"ask",side_effect=demo.fake))
        self.enterContext(patch.object(app.connections,"claude_signed_in",return_value=True))
        threading.Thread(target=srv.serve_forever,args=(.01,),daemon=True).start()
        self.addCleanup(srv.shutdown)
        def req(route,data=None,status=200,encoding="gzip"):
            with closing(http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=12)) as c:
                if data is None:
                    c.request("GET",route,headers={"Accept-Encoding":encoding})
                else:
                    c.request("POST",route,json.dumps(data),{"Origin":srv.origin,
                        "Content-Type":"application/json","X-Merit":srv.token})
                r=c.getresponse()
                body=r.read()
                self.assertEqual(r.status,status,route)
                self.assertEqual(int(r.getheader("Content-Length")),len(body))
                if route=="/team.js":
                    self.assertEqual(r.getheader("Vary"),"Accept-Encoding")
                if r.getheader("Content-Encoding"):
                    self.assertEqual(encoding,"gzip")
                    self.assertEqual(r.getheader("Content-Encoding"),"gzip")
                    self.assertNotEqual(route,"/api/state")
                    body=gzip.decompress(body)
                elif route=="/team.js" and encoding=="gzip":
                    self.fail("Missing negotiated compression")
                if route=="/":
                    self.assertIn(b"council.js",body)
                    self.assertTrue(r.getheader("Content-Security-Policy"))
                return json.loads(body) if route.startswith("/api/") else body
        for asset,(name,_) in app.STATIC.items():
            with self.subTest(asset=asset):
                self.assertEqual(req(asset),(app.HERE/"web"/name).read_bytes())
        self.assertEqual(req("/team.js",encoding="identity"),req("/team.js"))
        self.assertEqual(req("/team.js",encoding="gzip;q=0"),req("/team.js"))
        req("/api/operations",{},403)
        req("/api/participant-memory",{},403)
        epoch=req("/api/state")["epoch"]
        base=dict(run=run,epoch=epoch)
        board=req("/api/council",dict(base,op="create",members=list(fixture),question="Check recovery"))
        for stage in range(3):
            self.assertEqual(len(board["jobs"]),3)
            for job in board["jobs"]:
                req("/api/consult",dict(job,native_consent=True))
            board=req("/api/council",dict(base,op="status"))
        self.assertEqual(board["counts"],{"APPROVE":2,"REVISE":1,"ABSTAIN":0})

    def test_static_threshold_and_private_response(self):
        from io import BytesIO
        from email.message import Message
        for route,mime,size,expected in [
                ("/team.js","text/javascript",16384,False),
                ("/team.js","text/javascript",16385,True),
                ("/api/state","application/json",20000,False),
                ("/snapshot","text/html",20000,False)]:
            handler=object.__new__(demo.DemoHandler)
            handler.headers=Message()
            handler.headers["Accept-Encoding"]="gzip"
            handler.path=route
            handler.wfile=BytesIO()
            handler.send_response=lambda status:None
            handler.end_headers=lambda:None
            headers={}
            handler.send_header=headers.__setitem__
            handler.reply("a"*size,mime=mime)
            wire=handler.wfile.getvalue()
            self.assertEqual("Content-Encoding" in headers,expected)
            self.assertEqual(len(wire),int(headers["Content-Length"]))
            if expected:
                self.assertEqual(gzip.decompress(wire),b"a"*size)
