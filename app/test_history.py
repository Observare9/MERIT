"""Synthetic exports only. The archive tests never touch a real account or service."""
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
import zipfile
from unittest.mock import patch

import history as h
import history_sources as sources
import knowledge
import merit


def node(parent, role, text, **fields):
    return {"parent": parent, "message": {
        "author": {"role": role}, "content": {"parts": [text]}, **fields}}


def conversation():
    return {"title": "Synthetic project", "current_node": "end", "mapping": {
        "root": {"parent": None, "message": None},
        "system": node("root", "system", "system-sentinel"),
        "a": node("system", "user", "Did the winds change?"),
        "discarded": node("a", "assistant", "discarded-sentinel"),
        "hidden": node("a", "assistant", "hidden-sentinel",
                       metadata={"is_visually_hidden_from_conversation": True}),
        "analysis": node("hidden", "assistant", "analysis-sentinel", channel="analysis"),
        "tool": node("analysis", "assistant", "tool-sentinel", recipient="some-tool"),
        "end": node("tool", "assistant", "More wind at sea.")}}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        merit.initialize(self.path, "Lab")
        self.db = merit.connect(self.path, True)
        self.addCleanup(self.db.close)
        h.setup(self.db)
        h.setup(self.db)

    def test_chatgpt_current_branch_only(self):
        result = h.ingest(self.db, "auto", json.dumps([conversation()]))
        self.assertEqual((result["source"], result["messages"]), ("ChatGPT", 2))
        row = h.read(self.db, result["ids"][0])
        self.assertEqual(row["messages"], [{"role": "user", "text": "Did the winds change?"},
                                            {"role": "assistant", "text": "More wind at sea."}])
        self.assertFalse(h.search(self.db, "sentinel"))
        self.assertEqual(h.search(self.db, "winds")[0]["pos"], 1)
        self.assertEqual(h.search(self.db, "Synthetic")[0]["role"], "title")

    def test_chatgpt_no_guess_on_multiple_branches_or_cycle(self):
        data = conversation()
        data.pop("current_node")
        with self.assertRaises(ValueError):
            h.ingest(self.db, "chatgpt", json.dumps(data))
        data["current_node"] = "end"
        data["mapping"]["a"]["parent"] = "end"
        with self.assertRaises(ValueError):
            h.ingest(self.db, "auto", json.dumps(data))
        data["mapping"]["a"]["parent"] = "unknown"
        with self.assertRaises(ValueError):
            h.ingest(self.db, "auto", json.dumps(data))

    def test_claude_blocks_and_metadata(self):
        raw = [{"name": "Study", "chat_messages": [
            {"sender": "human", "text": "Run details", "attachments": ["private attachment"]},
            {"sender": "assistant", "text": "", "content": [
                {"type": "thinking", "text": "private"},
                {"type": "text", "text": "Test results"},
                {"type": "tool_use", "text": "private"}]}]}]
        res = h.ingest(self.db, "auto", json.dumps(raw))
        self.assertEqual(res["source"], "Claude")
        self.assertFalse(h.search(self.db, "private"))
        saved = h.read(self.db, res["ids"][0])
        self.assertEqual(saved["title"], "Study")
        self.assertEqual(saved["messages"][-1]["text"], "Test results")

    def test_takeout_keeps_activity_separate(self):
        raw = [{"header": "Gemini Apps", "title": "Prompted Wind forecast", "time": "2025-05-05",
                "safeHtmlItem": [{"html": "<p>West &amp; east</p><script>hidden()</script>"}]},
               {"products": ["Gemini Apps"], "title": "Prompted Snow"},
               {"header": "Search", "title": "Unrelated record"},
               {"header": "Gemini Apps", "title": "Used Gemini Apps"}]
        res = h.ingest(self.db, "auto", json.dumps(raw))
        self.assertEqual((res["conversations"], res["messages"], res["skipped"]), (2, 3, 2))
        self.assertEqual(h.read(self.db, res["ids"][0])["messages"][-1],
                         {"role": "assistant", "text": "West & east"})
        self.assertFalse(h.search(self.db, "hidden"))
        self.assertFalse(h.search(self.db, "unrelated"))

    def test_jsonl_grouping_and_plain_emoji(self):
        rows = [{"conversation_id": "a", "role": "human", "content": "α 🌵"},
                {"conversation_id": "b", "role": "human", "text": "Alpacas"},
                {"conversation_id": "a", "role": "model", "content": "β"}]
        res = h.ingest(self.db, "auto", "\n".join(map(json.dumps, rows)))
        self.assertEqual((res["conversations"], res["messages"]), (2, 3))
        self.assertEqual(h.read(self.db, res["ids"][0])["messages"][0]["text"], "α 🌵")
        item = h.ingest(self.db, "manual", "You: hi\nAssistant: hi\nline 2")
        self.assertEqual(h.read(self.db, item["ids"][0])["messages"][1]["text"], "hi\nline 2")
        self.assertEqual(h.ingest(self.db, "auto", "Plain free text")["messages"], 1)

    def test_repeat_and_changed_export(self):
        original = conversation()
        h.ingest(self.db, "auto", json.dumps(original))
        result = h.ingest(self.db, "chatgpt", json.dumps([original, original], indent=2))
        self.assertEqual(result["duplicates"], 2)
        self.assertEqual(result["conversations"], 0)
        original["mapping"]["end"]["message"]["content"]["parts"] = ["Updated"]
        new = h.ingest(self.db, "auto", json.dumps(original))
        self.assertEqual(new["conversations"], 1)
        self.assertEqual(len(h.listing(self.db)), 2)

    def test_private_archive_isolation_readonly_and_deletion(self):
        knowledge.setup(self.db)
        item = h.ingest(self.db, "text", "privateentry")
        key = item["ids"][0]
        ro = merit.connect(self.path)
        self.addCleanup(ro.close)
        self.assertEqual(h.read(ro, key)["count"], 1)
        self.assertEqual(len(h.search(ro, "privateentry")), 1)
        self.assertNotIn("privateentry", json.dumps(knowledge.export_bundle(ro)))
        self.assertFalse(knowledge.search(ro, "privateentry"))
        self.assertFalse(merit.query(ro, "merit_evidence", {"terms": "privateentry"})["matches"])
        self.assertTrue(h.remove(self.db, key)["removed"])
        self.assertFalse(h.search(ro, "privateentry"))
        self.assertFalse(h.listing(ro))
        with self.assertRaises(ValueError):
            h.remove(self.db, key)
        h.ingest(self.db, "text", "Another entry")
        self.assertFalse(h.search(ro, "privateentry"))

    def test_rollback_validation_and_hostile_terms(self):
        invalid = [("json", '{"a":1,"a":2}'), ("auto", '{"messages":false}'),
                   ("text", "bad\x00"), ("auto", '[{"unknown": 1}]'), ("chatgpt", "{}"),
                   ("auto", json.dumps([conversation(), {"messages": [None]}])),
                   ("unknown", "test"), ("jsonl", "invalid"), ("auto", "[]")]
        for fmt, text in invalid:
            with self.subTest(fmt=fmt), self.assertRaises(ValueError):
                h.ingest(self.db, fmt, text)
        self.assertFalse(h.listing(self.db))
        h.ingest(self.db, "text", "archive")
        self.assertFalse(h.search(self.db, 'archive" OR unrelated NOT'))
        with self.assertRaises(ValueError):
            h.remove(self.db, "' OR 1=1 --")
        self.assertEqual(len(h.listing(self.db)), 1)

    def test_detectable_token_skips_whole_thread(self):
        result = h.ingest(self.db, "text", "User: test\nAssistant: ghp_" + "x" * 32)
        self.assertEqual((result["sensitive"], result["skipped"]), (1, 1))
        self.assertFalse(h.listing(self.db))

    def test_scale_and_unique_ranking(self):
        chats = [{"title": f"Sample {i}", "messages": [{"role": "user", "text": "weather"},
                 {"role": "assistant", "text": "weather weather"}]} for i in range(560)]
        res = h.ingest(self.db, "json", json.dumps({"conversations": chats}))
        self.assertEqual((res["conversations"], res["messages"]), (560, 1120))
        self.assertEqual(len(h.listing(self.db)), 500)
        self.assertEqual(len(h.listing(self.db, offset=500)), 60)
        self.assertEqual(len({r["id"] for r in h.search(self.db, "weather")}), 50)

    @staticmethod
    def bundle(files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in files:
                z.writestr(name, json.dumps(data))
        return buf.getvalue()

    def test_cloud_zip_allowlist_and_content_deduplication(self):
        blob = self.bundle([
            ("export/conversations-000.json", [conversation()]),
            ("export/conversations-001.json", [conversation()]),
            ("other/conversations.json", [{"name": "Practice", "chat_messages": [
                {"sender": "human", "text": "What time?"}, {"sender": "assistant", "text": "Midday"}]}]),
            ("Takeout/My Activity/Gemini Apps/MyActivity.json", [
                {"header": "Gemini Apps", "title": "Prompted sunshine"}]),
            ("Takeout/My Activity/Search/MyActivity.json", [{"header": "Search", "title": "secretneedle"}]),
            ("user.json", {"email": "secretneedle"}), ("attachments/data.json", ["secretneedle"])])
        result = h.ingest_file(self.db, "auto", "archive.zip", blob)
        self.assertEqual((result["conversations"], result["duplicates"]), (3, 1))
        self.assertEqual({t["source"] for t in h.listing(self.db)}, {"ChatGPT", "Claude", "Gemini"})
        self.assertFalse(h.search(self.db, "secretneedle"))
        self.assertEqual(h.ingest_file(self.db, "auto", "duplicate.zip", blob)["duplicates"], 4)
        self.assertEqual(h.ingest(self.db, "chatgpt", json.dumps([conversation()]))["duplicates"], 1)

    def test_zip_no_path_access_no_partial_commit_and_limits(self):
        bad = self.bundle([("conversations-001.json", [conversation()]),
                           ("../conversations.json", [conversation()])])
        good = self.bundle([("conversations.json", [conversation()])])
        with self.assertRaises(ValueError):
            h.ingest_file(self.db, "auto", "export.zip", bad)
        with self.assertRaises(ValueError):
            h.ingest_file(self.db, "auto", "../directory.zip", good)
        with patch.object(sources, "_MAX_TEXT", 8), self.assertRaises(ValueError):
            h.ingest_file(self.db, "auto", "large.zip", good)
        with self.assertRaises(ValueError):
            h.ingest_file(self.db, "auto", "partial.zip", good[:-12])
        self.assertEqual(h.listing(self.db), [])

    def test_claude_code_skips_tools_and_non_visible_inputs(self):
        rows = [{"type": "queue-operation", "content": "hidden"},
                {"type": "user", "message": {"role": "user", "content": "Question"}},
                {"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "thinking", "thinking": "hidden"}, {"type": "tool_use", "text": "hidden"},
                    {"type": "text", "text": "Answer"}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": "hidden"}]}},
                {"type": "user", "isMeta": True, "message": {"content": "hidden"}},
                {"type": "user", "isSidechain": True, "message": {"content": "hidden"}},
                {"type": "user", "message": {"content": "<system-reminder>hidden"}}]
        result = h.ingest(self.db, "auto", "\n".join(map(json.dumps, rows)))
        self.assertEqual((result["source"], result["messages"]), ("Claude Code", 2))
        self.assertFalse(h.search(self.db, "hidden"))

    def test_codex_prefers_visible_event_messages(self):
        def event(kind, **fields):
            return {"type": "event_msg", "payload": dict(type=kind, **fields)}
        rows = [{"type": "session_meta", "payload": {"id": "session1", "instructions": "hidden"}},
                event("user_message", message="hello"), event("agent_reasoning", text="hidden"),
                event("agent_message", message="hidden", phase="commentary"),
                event("agent_message", message="visible answer", phase="final_answer"),
                {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                    "content": [{"type": "output_text", "text": "hidden duplicate"}]}},
                {"type": "session_meta", "payload": {"id": "session2"}},
                {"type": "response_item", "payload": {"type": "message", "role": "developer",
                    "content": [{"type": "input_text", "text": "hidden"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "second question"}]}}]
        blob = "\n".join(map(json.dumps, rows)).encode()
        result = h.ingest_file(self.db, "auto", "session.jsonl", blob)
        self.assertEqual((result["source"], result["messages"], result["conversations"]), ("Codex", 3, 2))
        self.assertFalse(h.search(self.db, "hidden"))
        self.assertTrue(h.search(self.db, "visible"))

    def test_compressed_native_jsonl(self):
        try:
            from compression import zstd
        except ImportError:
            self.skipTest("Python 3.14 zstd support required")
        source = self.path.with_name("session.jsonl.zst")
        blob = json.dumps({"type": "event_msg", "payload": {"type": "user_message",
                                                             "message": "visible input"}}).encode()
        source.write_bytes(zstd.compress(blob))
        self.assertEqual(h.ingest_path(self.db, "codex", source)["messages"], 1)
        self.assertEqual(h.ingest_file(self.db, "auto", "raw.jsonl", blob)["duplicates"], 1)
        with patch.object(sources, "_MAX_NATIVE_STREAM", 10), self.assertRaises(ValueError):
            h.ingest_path(self.db, "codex", source)

    def test_streaming_local_native_large_lines_and_invalid_controls(self):
        path = self.path.with_name("local.jsonl")
        tool = json.dumps(dict(type="response_item", payload=dict(type="function_call_output",
                                                                   output="hidden" * 45000)))
        user = json.dumps(dict(type="event_msg", payload=dict(type="user_message",
                                                              message="visible\x00\x1b\ud800\tline")))
        answer = json.dumps(dict(type="event_msg", payload=dict(type="agent_message",
                                                                message="final")))
        path.write_text("\n".join([user, tool, answer, tool]), encoding="utf-8")
        with patch.object(sources, "_MAX_TEXT", 50), patch.object(sources, "_MAX_LINE", 256):
            item = h.ingest_path(self.db, "codex", path)
            self.assertEqual(item["messages"], 2)
            self.assertEqual(item["normalized_messages"], 1)
            self.assertEqual(item["oversized_lines"], 2)
            self.assertEqual(h.ingest_path(self.db, "auto", path)["duplicates"], 1)
        self.assertFalse(h.search(self.db, "hidden"))
        row = h.read(self.db, item["ids"][0])
        self.assertEqual(row["messages"][0]["text"], "visible\ufffd\ufffd\ufffd\tline")
        self.assertEqual(row["messages"][1]["text"], "final")

    def test_streaming_claude_code_keeps_text_only(self):
        path = self.path.with_name("claude.jsonl")
        rows = [dict(type="user", message=dict(content="Hello")),
                dict(type="user", message=dict(content=[dict(type="tool_result", content="hidden"*2000)])),
                dict(type="assistant", message=dict(content=[dict(type="text", text="escape\x1b restored"),
                                                              dict(type="thinking", text="hidden")]))]
        path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        with patch.object(sources, "_MAX_TEXT", 10), patch.object(sources, "_MAX_LINE", 256):
            result = h.ingest_path(self.db, "claude-code", path)
        self.assertEqual((result["messages"], result["normalized_messages"], result["oversized_lines"]), (2, 1, 1))
        self.assertFalse(h.search(self.db, "hidden"))

    def test_hermes_snapshot_only_visible_text_and_standalone_memory(self):
        source = self.path.with_name("state.db")
        conn = sqlite3.connect(source)
        conn.executescript("""
            CREATE TABLE sessions(id TEXT PRIMARY KEY,source TEXT,title TEXT);
            CREATE TABLE messages(id INTEGER,session_id TEXT,role TEXT,content TEXT,active INTEGER,
                tool_calls TEXT,reasoning TEXT,api_content TEXT);
            INSERT INTO sessions VALUES('a','cli','Research'),('b','subagent','hidden');
            INSERT INTO messages VALUES(1,'a','user','Hello',1,NULL,'hidden','hidden'),
                (2,'a','assistant','[{"type":"text","text":"Reply"},{"type":"thinking","text":"hidden"}]',1,NULL,NULL,NULL),
                (3,'a','assistant','hidden',1,'[{"function":{}}]',NULL,NULL),
                (4,'a','tool','hidden',1,NULL,NULL,NULL),
                (5,'a','user','hidden',0,NULL,NULL,NULL),
                (6,'a','assistant','<think>hidden</think>',1,NULL,NULL,NULL),
                (7,'b','user','hidden',1,NULL,NULL,NULL);
        """)
        conn.close()
        raw = source.read_bytes()
        result = h.ingest_path(self.db, "hermes", source)
        self.assertEqual((result["source"], result["messages"]), ("Hermes", 2))
        self.assertEqual(h.ingest_file(self.db, "auto", source.name, raw)["duplicates"], 1)
        self.assertEqual(source.read_bytes(), raw)
        self.assertFalse(h.search(self.db, "hidden"))
        self.assertEqual(h.search(self.db, "reply")[0]["title"], "Research")
        Path(str(source)+"-wal").write_bytes(b"pending")
        with self.assertRaises(ValueError):
            h.ingest_path(self.db, "hermes", source)
        memory = h.ingest_file(self.db, "auto", "MEMORY.md", b"# Preference\nShort answers")
        self.assertEqual(memory["source"], "Hermes memory")
        self.assertEqual(h.ingest(self.db, "hermes-memory", "API_SERVER_KEY=" + "Z"*40)["sensitive"], 1)
        knowledge.setup(self.db)
        self.assertNotIn("Short answers", json.dumps(knowledge.export_bundle(self.db)))

    def test_hermes_sqlite_rejects_views(self):
        source = self.path.with_name("fake.db")
        conn = sqlite3.connect(source)
        conn.execute("CREATE VIEW messages AS SELECT 1 id,'a' session_id,'user' role,'fake' content")
        conn.close()
        with self.assertRaises(ValueError):
            h.ingest_path(self.db, "hermes", source)
        self.assertFalse(h.listing(self.db))


if __name__ == "__main__":
    unittest.main()
