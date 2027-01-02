"""Build an allowlisted source archive and verify it in a clean directory."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
import shutil
import build_travel

import merit
import workspace_app
import snapshot
import release_checks


def write_archive(target, files):
    """Stable ordering, timestamps and file modes for the same Python/zlib build."""
    if len({name.casefold() for name in files}) != len(files) or any(
        "\\" in name or ":" in name or set(name.split("/")) & {"", ".", ".."}
        for name in files
    ):
        raise ValueError("Invalid or duplicate release path.")
    with ZipFile(target, "x") as package:
        for name, source in sorted(files.items()):
            info = ZipInfo("MERIT/" + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if name == "Open-MERIT.command" else 0o100644) << 16
            package.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED)


def build(target):
    root = Path(__file__).resolve().parent
    import build_icons
    if (root / "web").resolve() != root / "web":
        raise ValueError("Unexpected web directory.")
    build_icons.build()
    paths = (".gitignore merit_app.py MeritWindow.cs Install-MERIT.cmd README.md DESIGN.md ARCHITECTURE.md Start-MERIT.cmd merit.py workspace_app.py "
             "consult.py github_evidence.py routing.py snapshot.py web/index.html web/app.js "
             "web/style.css test_merit.py test_routing.py test_workspace.py "
             "test_github_evidence.py verify_release.py desktop.py dispatch_recovery.py Open-MERIT.pyw Open-MERIT.command "
             "test_desktop.py local_engine.py context_pack.py knowledge.py test_consult.py test_knowledge.py "
             "test_context_pack.py test_local_engine.py web/portable.js test_portable.js test_shell.js build_travel.py test_travel_build.py").split()
    paths.extend(("history.py history_sources.py private_import.py test_history.py test_models.py web/fleet.js web/fleet.css "
                  "test_fleet.py test_voice.js phone.py PHONE.md test_phone.py Connect-Models.pyw "
                  "model_setup.py test_model_setup.py test_form.py connections.py test_connections.py "
                  "chatgpt_plan.py test_chatgpt_plan.py codex_agent.py test_codex_agent.py "
                  "antigravity.py test_antigravity.py").split())
    paths.extend(("rooms.py test_rooms.py teamwork.py test_teamwork.py hermes_link.py test_hermes_link.py HERMES.md "
                  "web/picker.js web/picker.css web/artifacts.js web/team.js web/team.css "
                  "web/manifest.webmanifest web/mark.svg web/icon192.png web/icon512.png web/merit.ico "
                  "test_picker.js test_chat.js test_team.js test_upgrade.py test_receipts.py test_responsiveness.js soak_merit.py").split())
    paths.extend(("operations.py budget.py test_operations.py test_budget.py release_checks.py "
                  "web/health.ts web/health.js build_health.js test_health.js "
                  "sentinel/window.hpp sentinel/test_window.cpp .github/workflows/verify.yml").split())
    paths.extend("participant_memory.py web/memory.js test_memory.js sentinel/outbox.hpp sentinel/__init__.py sentinel/receiver.py test_receiver.py".split())
    paths.extend(["memory_reader.py","test_memory_reader.py","sentinel/replay.cpp","replay_sensor.py","test_crash_recovery.py"])
    paths.extend("council.py test_council.py test_review_recovery.py review_demo.py web/council.js test_council.js DECISIONS.md".split())
    paths.extend("build_icons.py cli_models.py test_cli_models.py".split())
    paths.extend("benchmark.py test_benchmark.py test_integration.py".split())
    paths.extend("test_decisions.py evaluation.py test_evaluation.py workspaces.py test_workspaces.py".split())
    paths.extend("preflight.py test_preflight.py sentinel/telemetry.py test_telemetry.py provider_check.py test_provider_check.py".split())
    paths.extend("local_probe.py sentinel/handoff.py test_sentinel_handoff.py SENTINEL_HANDOFF.md".split())
    paths.extend("test_sensor_crash.py browser_checks.js verify_upgrade.py".split())
    paths.extend("test_talk.js test_artifacts.js perf_gate.py test_perf_gate.py bus_recovery.py test_bus_recovery.py test_integration_staging.py local_study.py test_local_study.py".split())
    paths.extend("ENGINEERING.md SECURITY.md THREAT_MODEL.md CHANGELOG.md".split())
    paths.extend("check_index.py test_source_policy.py test_demo_http.py sensor_review.py replay_lab.py test_replay_lab.py colosseum.py test_colosseum.py".split())
    paths.extend("skills/"+s["id"]+"/SKILL.md" for s in workspace_app.routing.catalog())
    paths.extend(("browser_reader.py browser_session.py test_browser_reader.py test_browser_session.py test_browser_http.py "
                  "test_live_surface.js test_screen_view.js test_browse.js test_page_action.js web/browse.js web/browse.css web/live_surface.js web/screen_view.js web/page_action.js").split())
    paths.extend("native_wire.py native_relay.py native_windows.py protected_text.py protected_team.py agy_probe.py model_profiles.py model_ledger.py test_protected_text.py".split())
    paths.append("protected_pipe.py")
    paths.extend(["live_dialogue.py","test_live_dialogue.py","web/discussion.js","thread_check.py","test_thread_check.py"])
    paths.append("test_discussion.js")
    paths.extend(["receipt_check.py","receipt_state.py","test_receipt_mutations.py",
                  "assignment_delivery.py","desktop_assignments.py","supervised_assignment.py","test_desktop_assignments.py",
                  "web/assignments.js","web/assignments.css","test_assignments.js"])
    paths.extend(["assignment_envelope.py","test_assignment_envelope.py","ASSIGNMENTS.md"])
    if len(paths) != len(set(paths)) or "MERIT-Travel.html" in paths:
        raise ValueError("Duplicate release path.")
    files = {rel: root / rel for rel in paths}
    workflow = ".github/workflows/verify.yml"
    if root.name == "app":
        files[workflow] = root.parent / workflow
    for rel, file in files.items():
        base = root.parent if root.name == "app" and rel == workflow else root
        if (file.resolve() != file or not file.is_relative_to(base)
                or ".." in Path(rel).parts or not file.is_file()):
            raise ValueError("Unexpected source path.")
    release_checks.audit(list(files.values()))
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        # A developer may have customized icons. Never package them by accident.
        build_icons.build(tmp)
        for icon in ("icon192.png", "icon512.png", "merit.ico"):
            if files["web/" + icon].read_bytes() != (tmp / icon).read_bytes():
                raise ValueError("Build from a clean checkout with generated icons.")
        files["MERIT-Travel.html"] = tmp / "MERIT-Travel.html"
        build_travel.build(files["MERIT-Travel.html"])
        local = tmp/"MERIT.zip"
        write_archive(local, files)
        with ZipFile(local) as package:
            if package.testzip() is not None:
                raise ValueError("Archive integrity error.")
            for item in package.namelist():
                path=Path(item)
                if "data" in path.parts or path.suffix.lower() in (".sqlite",".db",".json",".jsonl",".log",".pem") or path.name.startswith(".env"):
                    raise ValueError("Private file found in release.")
                raw=package.read(item).lower()
                if any(p in raw for p in (str(Path.home()).encode().lower(),b"-----begin "+b"private key-----")):
                    raise ValueError("Review personal path or private material in "+item)
            package.extractall(tmp)
        work=tmp/"MERIT"
        for rel, source in files.items():
            if (work/rel).read_bytes() != source.read_bytes():
                raise ValueError("Extracted file differs from source: " + rel)
        subprocess.run([sys.executable,"-E","-s","-B","-m","unittest","-q"],
                       cwd=work,check=True,timeout=260)
        subprocess.run([sys.executable,"-E","-s","-B","test_integration.py"],
                       cwd=work,check=True,timeout=30)
        if node:=shutil.which("node"):
            subprocess.run([node,"build_health.js","--check"],cwd=work,check=True,timeout=15)
            for test in ("test_picker.js","test_chat.js","test_team.js","test_talk.js","test_live_surface.js","test_screen_view.js","test_browse.js","test_page_action.js","test_artifacts.js","test_responsiveness.js","test_health.js","test_memory.js","test_council.js"):
                subprocess.run([node,test],cwd=work,check=True,timeout=15)
            subprocess.run([node,"test_voice.js"], cwd=work,check=True,timeout=15)
            subprocess.run([node,"test_assignments.js"], cwd=work,check=True,timeout=15)
            subprocess.run([node,"test_discussion.js"], cwd=work,check=True,timeout=15)
            subprocess.run([node,"test_portable.js","--python"],cwd=work,check=True,timeout=35)
            subprocess.run([node,"test_shell.js","MERIT-Travel.html"],cwd=work,check=True,timeout=35)
        else:
            raise RuntimeError("Install Node.js before verifying the interface.")
        dbfile = work/"data"/"MERIT.db"
        workspace_app.setup(dbfile)
        with closing(merit.connect(dbfile,True)) as db:
            for table in ("runs","events","archive_threads","documents","sends","event_scope","model_receipts","workspace","room_chats","room_members","room_teams","room_turns","room_permits","room_parts","native_sessions","call_links","api_budget","api_reservations"):
                assert db.execute("SELECT count(*) FROM "+table).fetchone()[0]==0
            run=workspace_app.sample(db)
            assert db.execute("SELECT count(*) FROM participant_memory").fetchone()[0]==0
            for table in ("councils","council_seals","council_claims","council_reservations","participant_undo",
                          "council_decisions","council_challenges","desktop_dispatch","desktop_stops"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]==0
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            snippet=workspace_app.connector(dbfile,run)
            assert "merit.py" in snippet["json"]
            assert len(merit.query(db,"merit_history",{"run":run,"after":0})["events"])==7
            assert merit.query(db,"merit_resume",{"run":run})["latest_checkpoints"]==[]
        backup=tmp/"restore.db"
        backup.write_bytes(dbfile.read_bytes())
        snapshot.export(backup,run,tmp/"review.html")
        page=(tmp/"review.html").read_text(encoding="utf-8")
        assert all(text in page for text in ("Reviewer-A","Reviewer-B",workspace_app.PSTACK))
        with target.open("xb") as out:
            out.write(local.read_bytes())
        print("Verified", len(paths)+1, "files, clean extraction, example and restored snapshot.", flush=True)


if __name__=="__main__":
    build(Path(sys.argv[1]))
