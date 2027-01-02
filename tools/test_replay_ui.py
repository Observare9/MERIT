"""Check the offline panel data, limits and temporary desktop sample."""
import json
from http.client import HTTPConnection
from contextlib import closing
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_ui as ui


class Panel(unittest.TestCase):
    def test_frame_sequence(self):
        data = ui.frames()
        rows = data["rows"]
        self.assertEqual(len(rows), data["limit"])
        self.assertEqual(rows[4]["prompt"], ui.demo.TASK)
        self.assertEqual(rows[-1]["links"], [[2, 3], [4, 5], [1, 6]])
        for n, row in enumerate(rows, 1):
            self.assertEqual(row["calls"], n)
            self.assertEqual(row["state"], "active" if n < 7 else "candidate")
            self.assertEqual(row["speaker"], "ABABCBA"[n] if n < 7 else None)
        for row in rows[5:]:
            self.assertIn(data["task"], row["prompt"])
            self.assertIn("151 seconds", row["prompt"])

    def test_no_remote_assets(self):
        html = ui.render()
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn(' src="', html)
        self.assertIn((ui.WEB / "discussion.js").read_text("utf8"), html)
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("/*DATA*/", html)
        self.assertNotIn("location.reload(", html)
        self.assertNotIn(".requestSubmit(", html)
        self.assertIn("form.checkValidity()", html)

    def test_incomplete_panel_template_cannot_build(self):
        original = ui.SHELL
        for marker in ("/*DATA*/", "/*CLIENT*/", "/*STYLES*/", "<!--PANEL-->"):
            for damaged in (original.replace(marker, ""),
                            original.replace(marker, marker + marker),
                            original.replace(marker, "") + "\n" + marker):
                with self.subTest(marker=marker, count=damaged.count(marker)), \
                        patch.object(ui, "SHELL", damaged):
                    with self.assertRaisesRegex(ValueError, "panel template"):
                        ui.render()

    def test_inserted_client_is_not_treated_as_a_data_placeholder(self):
        read = Path.read_text

        def read_client(path, *args, **kwargs):
            content = read(path, *args, **kwargs)
            return content + "\n/*DATA*/" if path == ui.WEB / "discussion.js" else content

        with patch.object(Path, "read_text", read_client):
            self.assertIn("\n/*DATA*/\nel('open').click();", ui.render())

    def test_failed_render_leaves_the_export_path_available(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "panel.html"
            with patch.object(ui, "render", side_effect=ValueError("Replay diverged")):
                with self.assertRaisesRegex(ValueError, "Replay diverged"):
                    ui.export(target)
            self.assertFalse(target.exists())
            ui.export(target)
            self.assertEqual(target.read_text("utf8"), ui.render())
            with self.assertRaises(FileExistsError):
                ui.export(target)

    def test_stop_releases_the_waiting_turn_and_allows_close(self):
        # Run the exported script with stand-ins for the panel elements.
        script = ui.render().split("<script>", 1)[1].split("</script>", 1)[0]
        harness = r"""
const assert = require('node:assert/strict');
const window = {}, location = {hash:'#3'}, nodes = new Map();
const requestAnimationFrame = fn => fn();
class Option {}
function element(){
 return {value:'',dataset:{},children:[],childNodes:[],content:{cloneNode:element},
  add(){},focus(){},setCustomValidity(){},checkValidity(){return true},
  cloneNode:element,replaceWith(node){nodes.set('discuss-panel',node)},
  showModal(){this.open=true},close(){this.open=false},click(){this.onclick()},
  replaceChildren(){this.children=[]},append(...items){this.children.push(...items)}};
}
const document = {createElement:element,createTextNode:s=>s,getElementById(id){
 if(!nodes.has(id))nodes.set(id,element());
 return nodes.get(id);
}};
"""
        checks = r"""
setImmediate(async()=>{
 assert.equal(el('meter').value,3);
 assert.equal(el('panel').open,true);
 $('advance').click();
 await new Promise(setImmediate);
 assert.equal(el('meter').value,4);
 await el('stop').onclick();
 await new Promise(setImmediate);
 assert.equal($('counter').textContent,'STOPPED');
 assert.match(el('status').textContent,/^Stopped/);
 assert.equal(el('meter').value,4);
 assert.equal(el('stop').hidden,true,'Stop should finish the pending turn');
 el('close').click();
 assert.equal(el('panel').open,false);
});
"""
        subprocess.run(["node", "-"], input=(harness + script + checks).encode(),
                       check=True, timeout=10)

    def test_temporary_chat(self):
        from desktop_sample import sample
        with sample() as url:
            target = urlsplit(url)
            self.assertEqual(target.hostname, "127.0.0.1")
            with closing(HTTPConnection(target.hostname, target.port, timeout=5)) as conn:
                conn.request("GET", "/api/run?id=" + target.fragment)
                events = json.loads(conn.getresponse().read())["events"]
                self.assertTrue(any("11 seconds left" in event["body"] for event in events))
                conn.request("POST", "/api/consult", body=b"{}")
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                self.assertIn(b"Read-only sample", response.read())


if __name__ == "__main__":
    unittest.main()
