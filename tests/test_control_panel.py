# SPDX-License-Identifier: AGPL-3.0-only
import json
from contextlib import closing
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from io import StringIO
from queue import Queue
import sqlite3
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ControlPanel"))
import panel_backend as panel
from update_manifest import create_archive, declared_files, validate_runtime


loader = SourceFileLoader("panel_ui",str(panel.RESOURCES/"circe_panel.pyw"))
ui = module_from_spec(spec_from_loader(loader.name,loader))
loader.exec_module(ui)


class ControlPanelTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory()) if hasattr(self,"enterContext") else None
        if home is None:
            temporary = tempfile.TemporaryDirectory()
            self.addCleanup(temporary.cleanup)
            home = temporary.name
        self.root = Path(home)
        self.profiles = {name:dict.fromkeys(panel.PATH_KEYS,"") for name in panel.PROFILES}
        for name in panel.PROFILES:
            base = self.root/name
            paths = {key:base/folder for key,folder in (("bridge","bridge"),("foundry","circe-pf2e-gm"),
                     ("vault","vault"),("pdf","pdf"),("campaign","campaign"))}
            for path in [*paths.values(),paths["vault"]/"Player",paths["vault"]/"GM"]:
                path.mkdir(parents=True,exist_ok=True)
            self.profiles[name].update({key:str(path) for key,path in paths.items()},
                                       interpreter=sys.executable,isolated=str(base))
            (paths["bridge"]/"circe_bridge.py").write_text("print('old')\n",encoding="utf-8")
        self.source = self.root/"source"
        (self.source/"Python").mkdir(parents=True)
        (self.source/"Foundry"/"circe-pf2e-gm").mkdir(parents=True)
        (self.source/"Python"/"circe_bridge.py").write_text("BRIDGE_VERSION = 'new'\nprint('new')\n",encoding="utf-8")
        (self.source/"Foundry"/"circe-pf2e-gm"/"module.json").write_text('{"id":"circe-pf2e-gm"}',encoding="utf-8")
        self.runtime_files = {"bridge":["circe_bridge.py"],"foundry":["module.json"]}
        self.write_manifest()

    def write_manifest(self):
        (self.source/"circe-update.json").write_text(
            json.dumps({"format":1,"files":self.runtime_files}),encoding="utf-8")

    def test_profile_roundtrip_rejects_shared_or_nested_data(self):
        file = self.root/"settings"/"profiles.json"
        panel.save_profiles(file,self.profiles)
        self.assertEqual(panel.read_profiles(file),self.profiles)
        self.profiles["Live"]["campaign"] = str(Path(self.profiles["Smoke-test"]["vault"])/"copy")
        with self.assertRaisesRegex(ValueError,"overlap"):
            panel.paths_for(self.profiles,"Live")

    def test_embedding_selection_is_persisted_and_only_overrides_selected_profile(self):
        config = self.root/"profiles.json"
        self.profiles["Smoke-test"]["embedding_model"] = "embeddinggemma:latest"
        panel.save_profiles(config,self.profiles)
        loaded = panel.read_profiles(config)
        self.assertEqual(loaded,self.profiles)
        self.assertNotIn("embedding_model",panel.paths_for(loaded,"Smoke-test"))
        inherited = {"CIRCE_EMBED_MODEL":"manual-model"}
        for profile in panel.PROFILES:
            path = Path(loaded[profile]["bridge"])/"circe_bridge.py"
            path.write_text("# CIRCE_PANEL_CONTROL\n",encoding="utf-8")
        for profile,selection,expected in (
                ("Smoke-test","embeddinggemma:latest","embeddinggemma:latest"),
                ("Live",None,"manual-model"),("Smoke-test",panel.EMBEDDING_DISABLED,"")):
            if selection is not None:
                loaded[profile]["embedding_model"] = selection
            with patch.dict(panel.os.environ,inherited), patch.object(panel,"ensure_idle"), \
                    patch.object(panel.subprocess,"Popen",return_value=Mock(pid=12)) as launch, \
                    patch.object(panel.threading,"Thread"):
                panel.BridgeProcess(Mock()).start(loaded,profile)
                self.assertEqual(launch.call_args.kwargs["env"]["CIRCE_EMBED_MODEL"],expected)

    def test_catalog_lists_only_local_installed_embedding_models(self):
        catalog = panel.OllamaModels()
        names = [{"name":"local:latest"},{"name":"completion:latest"},{"name":"remote:cloud"},
                 {"name":"remote:custom","remote_host":"https://example.test"},{"name":"unknown:latest"}]
        with patch.object(catalog,"read",return_value=names), patch.object(
                catalog,"model_capabilities",side_effect=lambda name:
                {"local:latest":["embedding"],"completion:latest":["completion"]}.get(name,[])) as capabilities:
            self.assertEqual(catalog.embedding_catalog(),["local:latest"])
            self.assertEqual({call.args[0] for call in capabilities.call_args_list},
                             {"local:latest","completion:latest","unknown:latest"})

    def test_health_reports_bridge_backend_and_model_independently(self):
        status = {"backend":"sqlite","embedding_model":"embeddinggemma:latest","embedding_status":"idle"}
        self.assertEqual(panel.retrieval_health({"retrieval":status}),
                         ("SQLite","Embedding model: embeddinggemma:latest (idle)"))
        status["backend"] = "lancedb"
        self.assertEqual(panel.retrieval_health({"retrieval":status})[0],"LanceDB")
        self.assertEqual(panel.retrieval_health({"retrieval":{}})[0],"No retrieval yet")
        self.assertEqual(panel.retrieval_health({})[0],"Bridge does not report retrieval status")

    def test_packaged_checkout_search_uses_executable_location(self):
        executable = self.source/"dist"/"Circe Control Panel.exe"
        with patch.object(panel,"ROOT",None), patch.object(panel.sys,"executable",str(executable)):
            self.assertEqual(panel.find_checkout(),self.source)
            executable = self.root/"portable"/executable.name
            with patch.object(panel.sys,"executable",str(executable)):
                self.assertIsNone(panel.find_checkout())

    def test_packaged_bridge_uses_external_python(self):
        with patch.object(panel,"FROZEN",True), patch.object(panel.shutil,"which",return_value=None):
            self.assertEqual(panel.default_python(),"")
            panel.shutil.which.return_value = r"C:\Python\python.exe"
            self.assertEqual(panel.default_python(),r"C:\Python\python.exe")
            with self.assertRaisesRegex(ValueError,"Python executable"):
                panel.BridgeProcess(Mock()).start(self.profiles,"Smoke-test")

    def test_verified_update_and_restore_preserve_runtime_files_and_live(self):
        test = Path(self.profiles["Smoke-test"]["bridge"])
        live = Path(self.profiles["Live"]["bridge"])
        (test/"circe-settings.json").write_text('{"private":"setting"}',encoding="utf-8")
        with patch.object(panel,"ensure_idle"), patch.object(panel,"verify_update_startup") as verify:
            backup = panel.update_installation(self.profiles,self.root,source=self.source)
            verify.assert_called_once()
            self.assertIn("new",(test/"circe_bridge.py").read_text())
            self.assertIn("old",(live/"circe_bridge.py").read_text())
            self.assertEqual(json.loads((test/"circe-settings.json").read_text()),{"private":"setting"})
            panel.restore_installation(self.profiles,backup,source=None)
        self.assertIn("old",(test/"circe_bridge.py").read_text())
        self.assertFalse((Path(self.profiles["Smoke-test"]["foundry"])/"module.json").exists())

    def test_failed_install_keeps_prior_code(self):
        path = self.source/"Foundry"/"circe-pf2e-gm"/"module.json"
        path.write_text("invalid json",encoding="utf-8")
        with patch.object(panel,"ensure_idle"), self.assertRaisesRegex(ValueError,"Invalid update file"):
            panel.update_installation(self.profiles,self.root,source=self.source)
        self.assertIn("old",(Path(self.profiles["Smoke-test"]["bridge"])/"circe_bridge.py").read_text())
        path.write_text('{"id":"circe-pf2e-gm"}',encoding="utf-8")
        original_write = panel.atomic_write
        def fail_second_copy(target, data):
            if target.name == "module.json":
                raise OSError("simulated write failure after copying Python")
            return original_write(target,data)
        with patch.object(panel,"ensure_idle"), patch.object(panel,"atomic_write",side_effect=fail_second_copy):
            with self.assertRaisesRegex(OSError,"rolled back"):
                panel.update_installation(self.profiles,self.root,source=self.source)
        self.assertIn("old",(Path(self.profiles["Smoke-test"]["bridge"])/"circe_bridge.py").read_text())

    def test_connection_failure_and_sqlite_backup(self):
        data = Path(self.profiles["Smoke-test"]["campaign"])
        database = data/"circe-campaign.sqlite3"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE turns(id,campaign,player,gm)")
            db.execute("INSERT INTO turns VALUES(1,'test','P','GM')")
        with patch.object(panel,"json_service",side_effect=ConnectionRefusedError("offline")):
            status = panel.service_status(data)
        for name in ("Bridge","Ollama","ComfyUI"):
            self.assertEqual(status[name],("Unavailable","offline"))
        self.assertEqual(status["LanceDB"][0],"Bridge unavailable")
        self.assertEqual(status["SQLite"][0],"Integrity check passed")
        backup = self.root/"backup.sqlite3"
        self.assertEqual(panel.copy_database(database,backup),1)
        self.assertEqual(panel.copy_database(backup,self.root/"recovered.sqlite3",standalone=True),1)
        with self.assertRaises(FileExistsError):
            panel.copy_database(backup,database,standalone=True)

    def test_offline_timeout_does_not_prevent_reserving_a_free_port(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1",0))
            address = reservation.getsockname()
        with patch.object(panel,"BRIDGE_ADDRESS",address), patch.object(
            panel.socket,"create_connection",side_effect=TimeoutError("timed out")
        ) as connect, patch.object(panel,"json_service",side_effect=TimeoutError("timed out")):
            self.assertEqual(panel.bridge_status()[0],"Unavailable")
            panel.ensure_idle()
            connect.assert_not_called()

    def test_occupied_port_reports_external_owner_or_unknown_service(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            with patch.object(panel,"BRIDGE_ADDRESS",listener.getsockname()), patch.object(panel,"bridge_status") as status:
                status.return_value = ("dev",{"pid":83})
                with self.assertRaisesRegex(ValueError,"PID 83"):
                    panel.ensure_idle()
                status.return_value = ("Unavailable","timed out")
                with self.assertRaisesRegex((OSError,ValueError),"port|reserve"):
                    panel.ensure_idle()

    def test_readiness_requires_managed_pid_and_recovers_after_deadline(self):
        emit = Mock()
        clock = Mock(return_value=20)
        process = panel.BridgeProcess(emit,clock=clock,startup_timeout=10)
        process.process = Mock(pid=50)
        process.process.poll.return_value = None
        process.deadline = 30
        process.observe({"pid":51,"version":"external"})
        self.assertFalse(process.ready)
        clock.return_value = 31
        process.observe(None)
        process.observe(None)
        emit.assert_called_once()
        self.assertIn("still starting",emit.call_args.args[1])
        process.observe({"pid":50,"version":"dev"})
        self.assertTrue(process.ready)
        self.assertEqual(emit.call_args.args[0],"success")

    def test_idle_without_opt_in_and_disabling_cancels_periodic_checks(self):
        app = ui.Panel.__new__(ui.Panel)
        app.root = Mock()
        app.periodic_health = Mock()
        app.periodic_health.get.return_value = False
        app.health_timer = None
        app.closing = app.launching = False
        app.bridge = panel.BridgeProcess(Mock())
        app.check_health = Mock()
        app.save_preferences = Mock()
        app.schedule_health()
        app.root.after.assert_not_called()
        app.check_health.assert_not_called()
        app.periodic_health.get.return_value = True
        app.toggle_periodic_health()
        app.root.after.assert_called_once_with(30000,app.periodic_check)
        app.periodic_check()
        app.check_health.assert_called_once()
        timer = app.health_timer
        app.periodic_health.get.return_value = False
        app.toggle_periodic_health()
        app.root.after_cancel.assert_called_once_with(timer)

    def test_startup_stops_probing_after_verified_pid_and_ignores_stale_processes(self):
        app = ui.Panel.__new__(ui.Panel)
        app.root = Mock()
        app.events = Queue()
        app.emit = lambda event,value:app.events.put((event,value))
        app.pool = Mock()
        app.pool.submit.side_effect = lambda run:run()
        app.bridge = panel.BridgeProcess(Mock())
        process = Mock(pid=13)
        process.poll.return_value = None
        app.bridge.process = process
        app.current = "Live"
        app.closing = app.working = app.launching = app.checking = False
        app.bridge_generation = 0
        app.overview = app.start_button = app.stop_button = app.restart_button = Mock()
        app.update_button = app.health_button = Mock()
        app.health = {"Live":{}}
        app.services = {"Bridge":Mock()}
        with patch.object(ui,"bridge_status",side_effect=[
                ("Unavailable","connection refused"),("dev",{"pid":13,"version":"dev"})]) as probe:
            app.check_startup(Mock(pid=12))
            probe.assert_not_called()
            app.check_startup(process)
            app.pump()
            self.assertEqual(app.health["Live"]["Bridge"][2],"connection refused")
            delay,retry = app.root.after.call_args_list[0].args
            self.assertEqual(delay,750)
            retry()
            app.pump()
            self.assertTrue(app.bridge.ready)
            self.assertEqual(app.health["Live"]["Bridge"][1],"dev")
            self.assertTrue(app.health["Live"]["Bridge"][0])
            self.assertEqual([call.args[0] for call in app.root.after.call_args_list],[750,120,120])
            app.check_startup(process)
            self.assertEqual(probe.call_count,2)

    def test_bridge_output_hides_only_successful_health_requests(self):
        success = '127.0.0.1 - - [04/Dec/2026 10:11:12] "GET /health HTTP/1.1" 200 -'
        other_health = success.replace("/health","/tester").replace("200","204")
        failure = success.replace("200","503")
        gameplay = success.replace("GET /health","POST /tester")
        art = success.replace("/health","/art/example.png")
        stdout = "\n".join((success,failure,other_health,gameplay,art,"Unexpected exit"))
        emit = Mock()
        panel.BridgeProcess(emit)._read(Mock(stdout=StringIO(stdout)))
        self.assertEqual([call.args[1] for call in emit.call_args_list],[failure,gameplay,art,"Unexpected exit"])

    def test_process_creation_failure_reports_executable_and_working_directory(self):
        path = Path(self.profiles["Smoke-test"]["bridge"])/"circe_bridge.py"
        path.write_text("# CIRCE_PANEL_CONTROL\n",encoding="utf-8")
        controller = panel.BridgeProcess(Mock())
        with patch.object(panel,"ensure_idle"), patch.object(
            panel.subprocess,"Popen",side_effect=OSError("access denied")
        ), self.assertRaisesRegex(OSError,"Could not launch.*access denied") as context:
            controller.start(self.profiles,"Smoke-test")
        self.assertIn(str(path.parent),str(context.exception))
        self.assertFalse(controller.running())

    def test_legacy_bridge_starts_and_stops_without_updating_installed_file(self):
        path = Path(self.profiles["Smoke-test"]["bridge"])/"circe_bridge.py"
        content = """from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Lock
MEMORY = None
class BridgeServer(HTTPServer):
    command_lock = Lock()
def main():
    with BridgeServer(("127.0.0.1",0),BaseHTTPRequestHandler) as server:
        print('legacy running',flush=True)
        server.serve_forever()
"""
        path.write_text(content,encoding="utf-8")
        self.profiles["Smoke-test"]["campaign"] = str(path.parent)
        events = []
        process = panel.BridgeProcess(lambda *event:events.append(event))
        self.addCleanup(process.stop)
        with patch.object(panel,"ensure_idle"):
            process.start(self.profiles,"Smoke-test")
        process.stop()
        self.assertEqual(process.process.wait(timeout=10),0)
        self.assertEqual(path.read_text(encoding="utf-8"),content)

    def test_child_start_log_stop_and_restart(self):
        path = Path(self.profiles["Smoke-test"]["bridge"])/"circe_bridge.py"
        path.write_text("import os,sys\nassert os.environ['CIRCE_PANEL_CONTROL']=='1'\n"
                        "print(os.environ['CIRCE_CAMPAIGN_DIR'],flush=True)\n"
                        "if sys.stdin.readline().strip()=='shutdown': print('saved safely',flush=True)\n",encoding="utf-8")
        events = []
        process = panel.BridgeProcess(lambda event,text:events.append((event,text)))
        self.addCleanup(process.stop)
        with patch.object(panel,"ensure_idle"):
            for attempt in range(1,3):
                process.start(self.profiles,"Smoke-test")
                with self.assertRaisesRegex(ValueError,"already running"):
                    process.start(self.profiles,"Smoke-test")
                process.stop()
                deadline = time.monotonic() + 10
                def exits():
                    return sum(event == "exit" and value[1] == 0 for event,value in events)
                while exits() < attempt and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(exits(),attempt)
        self.assertEqual(events.count(("log","saved safely")),2)
        self.assertIn(("log",self.profiles["Smoke-test"]["campaign"]),events)

    def test_source_package_and_installed_files_share_non_python_contract(self):
        bridge=self.source/"Python"
        foundry=self.source/"Foundry/circe-pf2e-gm"
        (bridge/"reference-data").mkdir()
        (bridge/"reference-data/locale.json").write_text('{"region":"Example"}',encoding="utf-8")
        (foundry/"ui").mkdir()
        (foundry/"art").mkdir()
        (foundry/"module.json").write_text(json.dumps({"id":"circe-pf2e-gm","esmodules":["ui/main.mjs"],
            "styles":["ui/main.css"]}),encoding="utf-8")
        (foundry/"ui/main.mjs").write_text('import "./dependency.mjs";',encoding="utf-8")
        (foundry/"ui/dependency.mjs").write_text("export const ready = true;",encoding="utf-8")
        (foundry/"ui/main.css").write_text(".pane {background: url('../art/logo.svg');}",encoding="utf-8")
        (foundry/"art/logo.svg").write_bytes(b"<svg/>")
        self.runtime_files["bridge"].append("reference-data/locale.json")
        self.runtime_files["foundry"].extend(["ui/main.mjs","ui/main.css","ui/dependency.mjs","art/logo.svg"])
        self.write_manifest()
        package=self.root/"update.zip"
        create_archive(self.source,package)
        extracted=self.root/"verified-source"
        with ZipFile(package) as archive:
            archive.extractall(extracted)
        files=declared_files(extracted)
        self.assertEqual(validate_runtime(files),"new")
        with patch.object(panel,"ensure_idle"), patch.object(panel,"verify_update_startup"):
            backup=panel.update_installation(self.profiles,self.root,source=extracted)
            self.assertEqual((Path(self.profiles["Smoke-test"]["bridge"])/"reference-data/locale.json").read_bytes(),
                             (bridge/"reference-data/locale.json").read_bytes())
            self.assertEqual((Path(self.profiles["Smoke-test"]["foundry"])/"art/logo.svg").read_bytes(),b"<svg/>")
            panel.restore_installation(self.profiles,backup)
        self.assertFalse((Path(self.profiles["Smoke-test"]["foundry"])/"art/logo.svg").exists())
        (extracted/"Python/reference-data/locale.json").write_text("{}",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"checksums"):
            declared_files(extracted)

    def test_missing_dependency_rejected_before_backup_or_copy(self):
        self.runtime_files["bridge"].append("tables.json")
        self.write_manifest()
        with patch.object(panel,"ensure_idle"), patch.object(panel,"install_backup") as backup:
            with self.assertRaisesRegex(ValueError,"Missing Python/tables.json"):
                panel.update_installation(self.profiles,self.root,source=self.source)
            backup.assert_not_called()
        self.runtime_files["bridge"].pop()
        self.runtime_files["foundry"].append("main.mjs")
        self.write_manifest()
        (self.source/"Foundry/circe-pf2e-gm/main.mjs").write_text('import("./view.mjs");',encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"view.mjs"):
            validate_runtime(declared_files(self.source))

    def test_real_startup_failure_rolls_back_a_complete_but_unbootable_payload(self):
        target=Path(self.profiles["Smoke-test"]["bridge"])
        db_path=Path(self.profiles["Smoke-test"]["campaign"])/"circe-campaign.sqlite3"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("CREATE TABLE turns(id,campaign,player,gm)")
            db.execute("INSERT INTO turns VALUES(1,'sample','Question','Answer')")
        original=db_path.read_bytes()
        (target/"circe-paths.json").write_text('{"local":"configuration"}',encoding="utf-8")
        (self.source/"Python"/"circe_bridge.py").write_text(
            "BRIDGE_VERSION = 'new'\n# CIRCE_PANEL_CONTROL\nraise RuntimeError('deliberately failed boot')\n",encoding="utf-8")
        self.runtime_files["bridge"].append("new-table.json")
        (self.source/"Python/new-table.json").write_text("{}",encoding="utf-8")
        self.write_manifest()
        with patch.object(panel,"ensure_idle"):
            with self.assertRaisesRegex(OSError,"(?s)rolled back.*deliberately failed boot"):
                panel.update_installation(self.profiles,self.root,source=self.source)
        self.assertIn("old",(target/"circe_bridge.py").read_text())
        self.assertFalse((target/"new-table.json").exists())
        self.assertEqual((target/"circe-paths.json").read_text(),'{"local":"configuration"}')
        self.assertEqual(db_path.read_bytes(),original)

    def test_update_manifest_cannot_replace_user_configuration(self):
        self.runtime_files["bridge"].append("Circe-settings.json")
        self.write_manifest()
        with self.assertRaisesRegex(ValueError,"Invalid bridge runtime files"):
            declared_files(self.source)
