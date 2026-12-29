"""Real desktop HTTP boundary with fake accounts. No real profiles, apps, or external requests."""
import json
import os
import unittest
from unittest.mock import patch

import chatgpt_plan
import connections as c
import consult
import model_setup
import workspace_app as app
import test_workspace


class ConnectionTests(unittest.TestCase):
    setUpServer = test_workspace.WorkspaceTests.setUp
    req = test_workspace.WorkspaceTests.req
    events = test_workspace.WorkspaceTests.events

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY":"ambient-synthetic-only",
                                                 "MERIT_OPENAI_MODEL":"chat"}, clear=True))
        for module, field, value in (
            ("chatgpt_plan","models",["gpt-5.4-mini"]),
            ("chatgpt_plan","catalog",[{"slug":"gpt-5.4-mini","display_name":"GPT 5.4 Mini"}]),
            ("chatgpt_plan","account","private-account"),
            ("chatgpt_plan","connection_id","testgrant"),
            ("chatgpt_plan","connected",True),
            ("chatgpt_plan","login",None),
            ("consult","claude_path","claude.exe"),
            ("antigravity","path","agy.exe"),
            ("codex_agent","path","codex.exe"),
        ):
            self.enterContext(patch(module+"."+field,return_value=value))
        self.api = self.enterContext(patch.object(consult,"_api",side_effect=AssertionError("API fallback")))
        self.setUpServer()
        self.profile = self.srv.dbpath.parent/"shared"/"model-menu-v1.json"
        self.enterContext(patch.object(c,"menu_path",return_value=self.profile))
        self.srv.desktop=True
        self.base={"ollama:local":("local","local","digest"),**consult.discover(True)}
        c.attach(self.srv,self.base)

    def change(self, action, status=200, **kw):
        return self.req("/api/connections",dict(action=action,**kw),status)

    def send(self,pid,status=200,**kw):
        return self.req("/api/consult",dict(provider=pid,request_id="trial",run=self.rid,
                                            text="private prompt",**kw),status)

    def test_version_discovery_is_explicit_and_not_a_send(self):
        with patch("antigravity.catalog",return_value=["gemini-4-neon","gemini-3.8-flash"]) as catalog:
            self.change("catalog",400,provider="agy",native_consent=True)
            self.change("enable",provider="agy",native_consent=True)
            self.change("catalog",400,provider="agy")
            catalog.assert_not_called()
            result=self.change("catalog",provider="agy",native_consent=True)
            self.assertEqual(result["gemini_versions"],catalog.return_value)
            self.assertIn("agy:gemini-4-neon",self.srv.providers)
            self.assertEqual(self.events(),[])

    def test_desktop_menu_survives_a_new_install_without_grants(self):
        import desktop
        self.srv.model_preferences={}
        versions=["gemini-4-neon","gemini-4-carbon"]
        c.remember_versions(self.srv,versions)
        with desktop._desktop_models(self.srv.dbpath, {}):
            c.attach(self.srv,consult.discover(True))
            menu=self.change("status")["menu"]
            self.assertEqual(menu["claude"],list(c.DESKTOP_CLAUDE))
            self.assertEqual(menu["gemini"],[])
            menu["gemini"]=versions
            opts=dict(include_cache=True,menu=menu)
            self.change("remember_menu",400,**opts)
            self.change("remember_menu",400,native_consent=True,include_cache=True,
                        menu=dict(menu,gemini=versions[:1]))
            self.assertFalse(self.profile.exists())
            self.change("remember_menu",native_consent=True,**opts)
        self.assertEqual(json.loads(self.profile.read_text()),menu)
        self.assertEqual(self.events(),[])
        new=self.srv.dbpath.parent/"next"/"data"/"MERIT.db"
        with app.server(new,0) as srv,patch("antigravity.catalog") as catalog:
            srv.desktop=True
            srv.model_preferences=c.model_menu()
            with desktop._desktop_models(new,srv.model_preferences):
                c.attach(srv,consult.discover(True))
                self.assertEqual(c.menu_choices(srv),menu)
                self.assertNotIn("openai",srv.providers)
                self.assertIn("agy:default",srv.providers)
                for k,spec in srv.providers.items():
                    if k.startswith("claude"):
                        self.assertEqual(consult._configured("claude")[k],consult.describe(k,spec)["model"])
            catalog.assert_not_called()
        with patch("antigravity.ask") as ask:
            self.send("agy:gemini-4-neon",400)
            ask.assert_not_called()
        self.assertEqual(self.events(),[])
        self.change("forget_menu")
        self.assertEqual(c.model_menu(),dict(claude=[],gemini=[]))

    def test_reject_invalid_or_unreviewed_model_choices(self):
        self.srv.model_preferences={}
        menu=self.change("status")["menu"]
        for bad in (dict(menu,claude=["--bad"]), dict(menu,gemini=["claude"]),
                    dict(menu,token="invalid"),dict(menu,claude=[{}]),dict(menu,gemini=["gemini-a"]*32)):
            self.change("remember_menu",400,menu=bad)
            with self.assertRaises(ValueError):
                c.save_menu(bad)
        self.profile.parent.mkdir()
        for body in ("{", " "*9000, '{"claude":["--bad"],"gemini":[]}'):
            self.profile.write_text(body)
            self.assertEqual(c.model_menu(),{})
        self.srv.phone_login=True
        self.change("remember_menu",403,menu=menu)
        self.assertEqual(c.model_menu(),{})

    def test_missing_agent_does_not_erase_other_choices(self):
        self.srv.model_preferences=dict(claude=["opus"],gemini=["gemini-4-neon"])
        with patch("antigravity.path",return_value=None):
            c.attach(self.srv,self.base)
            self.assertIn("claude",self.srv.providers)
            self.assertNotIn("agy:default",self.srv.providers)
        self.srv.phone_login=True
        c.attach(self.srv,self.base)
        self.assertNotIn("agy:default",self.srv.providers)

    def test_cached_models_require_review_and_match(self):
        versions = ["gemini-4-neon", "gemini-3.8-flash"]
        c.remember_versions(self.srv, versions)
        self.assertEqual(self.change("status")["cached_gemini"], versions)
        opts = dict(provider="agy", restore_versions=True, versions=versions)
        with patch("antigravity.catalog", side_effect=AssertionError("unexpected catalog")):
            self.change("enable", 400, **opts)
            self.change("enable", provider="agy", native_consent=True)
            self.assertNotIn("agy:gemini-4-neon", self.srv.providers)
            self.change("disable", provider="agy")
            opts["native_consent"] = True
            self.change("enable", 400, **opts, model="gemini-4-neon")
            self.change("enable", 400, **dict(opts, versions=versions[:1]))
            self.assertNotIn("agy:default", self.srv.providers)
            self.change("enable", **opts)
            self.assertIn("agy:default", self.srv.providers)
            self.assertIn("agy:gemini-4-neon", self.srv.providers)
            self.assertEqual(self.events(), [])

    def test_claude_restore_is_bounded_and_respects_explicit_setting(self):
        import desktop
        from contextlib import closing
        with closing(app.merit.connect(self.srv.dbpath, True)) as db:
            db.execute("INSERT INTO room_teams(id,mode) VALUES('t','selected')")
            for kind, model in (("claude","claude-opus-5-6"), ("claude","claude-sonnet-5-6"),
                                ("anthropic","claude-fable-5"), ("claude","--unsafe"),
                                ("claude","claude-unlisted")):
                db.execute("INSERT INTO room_members VALUES('t',?,?)",
                           (json.dumps([kind,model],separators=(",",":")), "untrusted"))
            db.commit()
        key = "MERIT_CLAUDE_MODEL"
        with desktop._desktop_models(self.srv.dbpath):
            specs = consult.claude_specs()
            self.assertEqual(set(specs), {"claude:claude-opus-5-6","claude:claude-sonnet-5-6"})
            for pid, spec in specs.items():
                self.assertEqual(consult._configured("claude")[pid], spec[2])
        self.assertNotIn(key,os.environ)
        with patch.dict(os.environ,{key:"claude-haiku-5-5"}), desktop._desktop_models(self.srv.dbpath):
            self.assertEqual(consult._configured("claude"),{"claude":"claude-haiku-5-5"})

    def test_mode_and_stale_menu(self):
        self.assertNotIn("openai",self.srv.providers)
        self.change("mode",400,mode="custom")
        c.attach(self.srv,self.base,allow_api=True)
        self.assertIn("openai",self.srv.providers)
        self.change("mode",mode="hybrid")
        self.send("openai",400)
        self.change("mode",mode="plans")
        self.assertEqual(set(self.srv.providers),{"claude"})
        self.change("mode",mode="local")
        self.assertEqual(set(self.srv.providers),{"ollama:local"})
        self.send("claude",400)
        self.assertEqual(self.events(),[])
        self.api.assert_not_called()

    def test_desktop_auth_boundary(self):
        payload=dict(action="login",provider="chatgpt")
        for h in [{"Origin":"https://example.test"},{"X-Merit":"mismatch"}]:
            self.req("/api/connections",payload,403,**h)
        self.srv.phone_login=True
        self.req("/api/connections",payload,403)
        self.srv.phone_login=False
        self.srv.desktop=False
        self.req("/api/connections",payload,403)
        chatgpt_plan.login.assert_not_called()

    def test_plan_recall_is_partitioned_and_does_not_export_identity(self):
        self.change("login",provider="chatgpt")
        chatgpt_plan.login.assert_called_once()
        key="chatgpt:gpt-5.4-mini:testgrant"
        spec=self.srv.providers[key]
        self.assertIn("GPT 5.4 Mini",spec[0])
        self.assertNotIn("private-account",json.dumps(self.req("/api/state")))
        self.assertEqual(consult.describe(key,spec)["access"],"plan")
        with patch("chatgpt_plan.ask",return_value=("ChatGPT-plan","one-shot","OK",{"model":"gpt-5.4-mini"})) as ask:
            self.send(key)
            ask.assert_called_once_with("private prompt","gpt-5.4-mini","default",expected_connection="testgrant")
        with patch("chatgpt_plan.connection_id",return_value="newgrant"):
            self.change("enable",provider="chatgpt")
        new="chatgpt:gpt-5.4-mini:newgrant"
        self.assertNotEqual(app.scope(key,spec),app.scope(new,self.srv.providers[new]))
        self.send(key,400)
        self.assertNotIn("private-account",json.dumps(self.events()))
        self.change("disable",provider="chatgpt")
        self.assertNotIn(new,self.srv.providers)

    def test_agent_two_consents_and_mode(self):
        for kind in c.AGENTS:
            self.change("enable",400,provider=kind)
            self.change("enable",provider=kind,native_consent=True)
            self.send(kind+":default",400)
            self.send(kind+":default",400,native_consent=1)
        self.assertEqual(self.events(),[])
        with patch("antigravity.ask",return_value=("Antigravity","test","OK",{"model":"gemini"})) as ask:
            self.send("agy:default",native_consent=True)
            ask.assert_called_once_with("private prompt","default","default")

    def test_limit_never_routes_to_api(self):
        c.attach(self.srv,self.base,allow_api=True)
        self.change("enable",provider="chatgpt")
        with patch("chatgpt_plan.ask",side_effect=ValueError("synthetic account limit")):
            self.send("chatgpt:gpt-5.4-mini:testgrant",400)
        self.api.assert_not_called()

    def test_claude_rejects_other_billing(self):
        with patch("connections.claude_signed_in",return_value=False), patch.object(consult,"_claude") as send:
            self.send("claude",400)
            send.assert_not_called()
        self.assertEqual(self.events(),[])

    def test_setup_rows_no_secret_and_optional(self):
        self.assertEqual(model_setup.settings({}),{})
        for kind,model in (("chatgpt","gpt-5.4-mini"),("codex","default"),("agy","default")):
            self.assertEqual(model_setup.settings({kind:(model,"")}),{"MERIT_"+kind.upper()+"_MODEL":model})
            with self.assertRaises(ValueError):
                model_setup.settings({kind:(model,"synthetic-key")})
        with self.assertRaises(ValueError):
            model_setup.settings({"chatgpt":("other","")})
        with self.assertRaises(ValueError):
            c.plan_specs("agy",["--option"])

if __name__=="__main__":
    unittest.main()
