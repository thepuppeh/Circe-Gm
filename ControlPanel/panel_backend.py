# SPDX-License-Identifier: AGPL-3.0-only
"""Local configuration, process control and verified backups for the desktop panel."""
from contextlib import closing, contextmanager
from datetime import datetime
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from queue import Empty, Queue
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
from time import monotonic
from urllib.request import ProxyHandler, build_opener

RESOURCES = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)
ROOT = RESOURCES.parent if not FROZEN else None
BRIDGE_ADDRESS = ("127.0.0.1",int(os.environ.get("CIRCE_BRIDGE_PORT", "38765")))
BRIDGE = f"http://{BRIDGE_ADDRESS[0]}:{BRIDGE_ADDRESS[1]}/health"
LOCAL_HTTP = build_opener(ProxyHandler({}))
HEALTH_ACCESS_LOG = re.compile(r'^\S+ - - \[[^\]]+\] "GET /(?:health|tester) HTTP/\d+(?:\.\d+)?" 2\d\d (?:-|\d+)$')
PROFILES = ("Smoke-test", "Live")
PATH_KEYS = ("interpreter","bridge","foundry","pdf","vault","campaign","isolated")
EMBEDDING_INHERIT = "Use environment"
EMBEDDING_DISABLED = "Disabled"
if ROOT is not None:
    sys.path.insert(0,str(ROOT / "Python"))
from memory_backup import copy_database
from ai_models import OllamaModels
from update_manifest import code_filename, declared_files, runtime_path, validate_runtime

EMBEDDING_MODELS = OllamaModels(open_url=LOCAL_HTTP.open)

_dll_lock = threading.Lock()


def default_python():
    if FROZEN:
        return shutil.which("python.exe") or ""
    python = Path(sys.executable)
    return str(python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python)


def is_checkout(path):
    return ((path / "Python" / "circe_bridge.py").is_file()
            and (path / "Foundry" / "circe-pf2e-gm" / "module.json").is_file())


def find_checkout():
    install = Path(sys.executable).resolve().parent
    candidates = (ROOT,) if ROOT is not None else (install, install.parent)
    return next((path for path in candidates if is_checkout(path)), None)


@contextmanager
def external_process():
    """Give external Windows programs their normal DLL search path."""
    if not FROZEN or os.name != "nt":
        yield
        return
    import ctypes
    set_directory = ctypes.windll.kernel32.SetDllDirectoryW
    with _dll_lock:
        if not set_directory(None):
            raise OSError("Could not prepare Windows to launch the external program.")
        try:
            yield
        finally:
            set_directory(str(RESOURCES))


def create_shortcut(executable):
    script = """
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
if (-not $desktop) { throw 'Windows did not report a desktop folder.' }
$path = Join-Path $desktop 'Circe Control Panel.lnk'
if (Test-Path -LiteralPath $path) { throw 'A Circe Control Panel shortcut already exists on the desktop.' }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$shortcut.TargetPath = $env:CIRCE_SHORTCUT_TARGET
$shortcut.WorkingDirectory = [IO.Path]::GetDirectoryName($shortcut.TargetPath)
$shortcut.IconLocation = $shortcut.TargetPath + ',0'
$shortcut.Save()
"""
    with external_process():
        result = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
            env={**os.environ,"CIRCE_SHORTCUT_TARGET":str(executable)}, capture_output=True, text=True,
            errors="replace", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError(result.stderr.strip() or "Windows could not create the desktop shortcut.")


def settings_root():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "CirceControlPanel"


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(data)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_profiles(path):
    raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(raw, dict):
        raise ValueError("The profile file must contain two named profiles.")
    profiles = {}
    for name in PROFILES:
        stored = raw.get(name,{})
        profiles[name] = {key:str(stored.get(key,"") or "") for key in PATH_KEYS}
        if model := stored.get("embedding_model"):
            if not isinstance(model,str):
                raise ValueError(f"{name} embedding model must be a model name.")
            profiles[name]["embedding_model"] = model
    return profiles


def save_profiles(path, profiles):
    path.parent.mkdir(parents=True,exist_ok=True)
    atomic_write(path,json.dumps(profiles,indent=2).encode("utf-8"))


def paths_for(profiles, name):
    selected = {key:Path(value).expanduser().resolve() for key,value in profiles[name].items()
                if key in PATH_KEYS and value.strip()}
    other = profiles["Live" if name == "Smoke-test" else "Smoke-test"]
    def clashes(left,right):
        return left == right or left in right.parents or right in left.parents
    for key in ("bridge","foundry","vault","campaign","isolated"):
        if key in selected and any(clashes(selected[key],Path(value).expanduser().resolve())
                for other_key,value in other.items() if value.strip() and
                other_key in {"bridge","foundry","vault","campaign","isolated"}):
            raise ValueError(f"{name} and the other profile overlap at {key}. Select separate installations and data.")
    return selected


def ensure_idle():
    try:
        # Test whether the bridge can bind. Offline loopback connects can time out
        # on Windows, which says nothing about whether a listener owns the port.
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
            if os.name != "nt":
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(BRIDGE_ADDRESS)
    except OSError as error:
        address = f"{BRIDGE_ADDRESS[0]}:{BRIDGE_ADDRESS[1]}"
        _, answer = bridge_status()
        if isinstance(answer,dict):
            raise ValueError(f"An existing Circe bridge (PID {answer['pid']}) owns {address}. "
                             "Stop it using its own launcher before continuing.") from error
        if error.errno in {errno.EADDRINUSE,10048} or getattr(error,"winerror",None) == 10048:
            raise ValueError(f"The Circe port {address} is already in use. Identify its owner before restarting.") from error
        raise OSError(f"Windows or the operating system refused to reserve {address}. "
                      f"Check local permissions or port reservations. {error}") from error


def json_service(url):
    with LOCAL_HTTP.open(url,timeout=2) as response:
        return json.load(response)


def bridge_status():
    try:
        answer = json_service(BRIDGE)
        if (not isinstance(answer,dict) or answer.get("status") != "online"
                or type(answer.get("pid")) is not int or answer["pid"] < 1
                or not isinstance(answer.get("version"),str) or not answer["version"]):
            return "Unrecognized bridge response",None
        return answer["version"],answer
    except (OSError,ValueError) as error:
        return "Unavailable",str(error)


def retrieval_health(answer):
    if not isinstance(answer,dict):
        return "Bridge unavailable",None
    status = answer.get("retrieval")
    if not isinstance(status,dict):
        return "Bridge does not report retrieval status",None
    backend = {"sqlite":"SQLite","lancedb":"LanceDB"}.get(status.get("backend"),"No retrieval yet")
    model = status.get("embedding_model")
    detail = f"Embedding model: {model}" if model else "Embeddings not configured"
    if state := status.get("embedding_status"):
        detail += f" ({state})"
    return backend,detail


def service_status(campaign=None):
    status = {"Bridge":bridge_status()}
    for name,url,key in (("Ollama","http://127.0.0.1:11434/api/version","version"),
                         ("ComfyUI","http://127.0.0.1:8188/system_stats","system")):
        try:
            answer = json_service(url)
            if (not isinstance(answer,dict) or not answer.get(key)
                    or (name == "ComfyUI" and not isinstance(answer["system"],dict))):
                raise ValueError("Unrecognized health response")
            status[name] = (answer.get("version") or answer["system"].get("comfyui_version") or "Available",answer)
        except (OSError,ValueError) as error:
            status[name] = ("Unavailable",str(error))
    data = status["Bridge"][1]
    status["Memory retrieval"] = retrieval_health(data)
    index = data.get("lancedb") if isinstance(data,dict) else None
    lance = (index.get("status","Bridge does not report index status") if isinstance(index,dict)
             else "Bridge does not report index status" if isinstance(data,dict) else "Bridge unavailable")
    status["LanceDB"] = (lance,index.get("error") if isinstance(index,dict) else None)
    database = campaign / "circe-campaign.sqlite3" if campaign else None
    if not database or not database.is_file():
        status["SQLite"] = ("Campaign database not found",None)
    else:
        try:
            with closing(sqlite3.connect(database.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
                checks = db.execute("PRAGMA quick_check(1)").fetchone()
            status["SQLite"] = ("Integrity check passed" if checks == ("ok",) else "Integrity error",checks)
        except sqlite3.Error as error:
            status["SQLite"] = ("Check failed",str(error))
    return status


class BridgeProcess:
    def __init__(self, emit, *, startup_timeout=30, clock=monotonic):
        self.emit = emit
        self.process = None
        self.stopping = False
        self.ready = False
        self.delayed = False
        self.startup_timeout = startup_timeout
        self.clock = clock
        self.deadline = 0
        self._lock = threading.Lock()

    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, profiles, name, *, probe=False):
        with self._lock:
            if self.running():
                raise ValueError("The managed bridge is already running.")
            paths = paths_for(profiles,name)
            required = {"interpreter","bridge","foundry","pdf","vault","campaign"}
            if missing := required - paths.keys():
                raise ValueError("Configure " + ", ".join(sorted(missing)) + " before starting.")
            script = paths["bridge"] / "circe_bridge.py"
            if FROZEN and paths["interpreter"] == Path(sys.executable).resolve():
                raise ValueError("Select the installation's Python executable in Profiles.")
            if not paths["interpreter"].is_file() or not script.is_file():
                raise ValueError("Select Python and a bridge folder containing circe_bridge.py.")
            source = script.read_text(encoding="utf-8-sig")
            compatible = "CIRCE_PANEL_CONTROL" in source
            if not compatible:
                if "class BridgeServer(" not in source or "def main(" not in source:
                    raise ValueError("This bridge has no supported graceful shutdown interface.")
                if paths["campaign"] != paths["bridge"]:
                    raise ValueError("This older bridge saves campaign data in its own folder. "
                                     "Set the campaign folder to the bridge folder or update the isolated installation.")
            if not all(paths[key].is_dir() for key in ("campaign","pdf","foundry")) or not all(
                    (paths["vault"]/section).is_dir() for section in ("Player","GM")):
                raise ValueError("Select existing profile directories and a vault with Player and GM folders.")
            env = {**os.environ,"PYTHONUTF8":"1","PYTHONUNBUFFERED":"1","CIRCE_PANEL_CONTROL":"1",
                   "CIRCE_CAMPAIGN_DIR":str(paths["campaign"]),"CIRCE_PDF_FOLDER":str(paths["pdf"]),
                   "CIRCE_OBSIDIAN_VAULT":str(paths["vault"]),"CIRCE_PLAYER_VAULT":"","CIRCE_GM_VAULT":"",
                   "CIRCE_REQUEST_TRACE_FILE":str(paths["campaign"]/"diagnostics"/"requests.jsonl")}
            if model := profiles[name].get("embedding_model","").strip():
                env["CIRCE_EMBED_MODEL"] = "" if model == EMBEDDING_DISABLED else model
            env.pop("CIRCE_UPDATE_STARTUP",None)
            if probe:
                env["CIRCE_UPDATE_STARTUP"] = "1"
                env.pop("PYTHONPATH",None)
            else:
                ensure_idle()
            entry = [str(script)] if compatible else [str(RESOURCES/"panel_bridge_host.py"),str(script)]
            self.emit("info",f"Starting {name} using {paths['interpreter']} in {paths['bridge']}.")
            if not compatible:
                self.emit("info","Using the panel's graceful shutdown adapter for the installed bridge.")
            try:
                for key in ("TCL_LIBRARY","TK_LIBRARY"):
                    if FROZEN and key in env and Path(env[key]).is_relative_to(RESOURCES):
                        del env[key]
                with external_process():
                    process = subprocess.Popen([str(paths["interpreter"]),"-u",*entry],
                        cwd=paths["bridge"],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                        text=True,encoding="utf-8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            except OSError as error:
                raise OSError(f"Could not launch {paths['interpreter']} in {paths['bridge']}. {error}") from error
            self.process = process
            self.stopping = self.ready = self.delayed = False
            self.deadline = self.clock() + self.startup_timeout
            self.emit("info",f"Bridge process {process.pid} started. Waiting for its health response.")
            threading.Thread(target=self._read,args=(process,),daemon=True).start()
            threading.Thread(target=self._watch_exit,args=(process,),daemon=True).start()

    def _read(self, process):
        with process.stdout:
            for line in process.stdout:
                line = line.rstrip()
                if not HEALTH_ACCESS_LOG.fullmatch(line):
                    self.emit("log",line)

    def _watch_exit(self, process):
        code = process.wait()
        with self._lock:
            process.stdin.close()
        self.emit("exit",(process.pid,code))

    def observe(self, answer):
        """Accept readiness only from the managed process, never a different listener."""
        with self._lock:
            if not self.running() or self.stopping:
                return
            if isinstance(answer,dict) and answer.get("pid") == self.process.pid:
                if not self.ready:
                    self.emit("success",f"Bridge {answer['version']} is ready (PID {self.process.pid}).")
                self.ready = True
            elif not self.ready and not self.delayed and self.clock() >= self.deadline:
                self.delayed = True
                reason = answer if isinstance(answer,str) else "The bridge did not report the expected PID."
                self.emit("warning",f"Bridge PID {self.process.pid} is still starting after "
                          f"{self.startup_timeout:g} seconds. Last health check: {reason} "
                          "The panel will keep checking, and Stop remains available.")

    def stop(self):
        with self._lock:
            if self.running() and not self.stopping:
                self.stopping = True
                try:
                    self.process.stdin.write("shutdown\n")
                    self.process.stdin.flush()
                except OSError as error:
                    if self.running():
                        self.stopping = False
                        raise OSError(f"Could not send shutdown to bridge PID {self.process.pid}. {error}") from error
                finally:
                    self.process.stdin.close()
                self.emit("info","Waiting for the bridge to finish its request and save pending memory.")


def update_targets(profiles, source=ROOT):
    paths = paths_for(profiles,"Smoke-test")
    if not all(key in paths for key in ("isolated","bridge","foundry","campaign","vault")):
        raise ValueError("Configure the isolated root and Smoke-test paths before updating.")
    root = paths["isolated"]
    if any(root not in paths[key].parents for key in ("bridge","foundry","campaign","vault")):
        raise ValueError("Smoke-test bridge, module, campaign and exports must be inside the dedicated isolated root.")
    source = source.resolve() if source is not None else None
    if source is not None and (source == root or source in root.parents or root in source.parents):
        raise ValueError("The isolated installation and source checkout must be separate.")
    if os.environ.get("LOCALAPPDATA"):
        live = (Path(os.environ["LOCALAPPDATA"])/"FoundryVTT").resolve()
        if root == live or live in root.parents or root in live.parents:
            raise ValueError("The default Foundry user-data root cannot be updated as a smoke installation.")
    if paths["foundry"].name != "circe-pf2e-gm" or not all(paths[key].is_dir() for key in ("bridge","foundry")):
        raise ValueError("Select the installed Smoke-test bridge and circe-pf2e-gm module folders.")
    return {"bridge":paths["bridge"],"foundry":paths["foundry"]}


def install_backup(targets, campaign, storage, files):
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("smoke-%Y%m%d-%H%M-"),dir=storage)).resolve()
    manifest = {"targets":{key:str(value) for key,value in targets.items()},"files":[]}
    for file in files:
        target = runtime_path(targets[file.role],file.name)
        old = target.read_bytes() if target.exists() else None
        checksum = sha256(old).hexdigest() if old is not None else None
        if old is not None:
            saved = folder / file.role / file.name
            saved.parent.mkdir(parents=True,exist_ok=True)
            saved.write_bytes(old)
            if sha256(saved.read_bytes()).hexdigest() != checksum:
                raise OSError(f"Could not verify backup of {file.name}")
        manifest["files"].append({"role":file.role,"name":file.name,"sha256":checksum})
    (folder/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    database = campaign/"circe-campaign.sqlite3"
    if database.is_file():
        copy_database(database,folder/"campaign.sqlite3")
    return folder


def restore_installation(profiles, folder, *, source=ROOT):
    ensure_idle()
    targets = update_targets(profiles,source)
    folder = folder.resolve()
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    if manifest["targets"] != {key:str(value) for key,value in targets.items()}:
        raise ValueError("This backup belongs to a different Smoke-test installation.")
    previous = []
    for entry in manifest["files"]:
        role,name,expected = entry["role"],entry["name"],entry["sha256"]
        if not code_filename(role,name):
            raise ValueError("The backup contains a path outside the allowed code files.")
        target = runtime_path(targets[role],name)
        saved = runtime_path(folder,f"{role}/{name}")
        content = None if expected is None else saved.read_bytes()
        if content is not None and sha256(content).hexdigest() != expected:
            raise ValueError(f"The backup of {name} failed verification.")
        previous.append((target,content))
    for target,content in previous:
        if content is None:
            target.unlink(missing_ok=True)
        elif not target.exists() or target.read_bytes() != content:
            target.parent.mkdir(parents=True,exist_ok=True)
            atomic_write(target,content)


def verify_update_startup(profile, files, targets, version, *, timeout=35):
    """Boot the verified installed bytes in a clean, disposable profile."""
    with tempfile.TemporaryDirectory(prefix="circe-update-probe-") as directory:
        root = Path(directory).resolve()
        paths = {key: root/folder for key,folder in (("bridge","Python"), ("foundry","circe-pf2e-gm"),
                 ("campaign","Campaign"), ("pdf","PDFs"), ("vault","Vault"))}
        for path in (*paths.values(), paths["vault"]/"Player", paths["vault"]/"GM"):
            path.mkdir(parents=True,exist_ok=True)
        for file in files:
            source = runtime_path(targets[file.role],file.name)
            copied = paths[file.role] / file.name
            copied.parent.mkdir(parents=True,exist_ok=True)
            copied.write_bytes(source.read_bytes())
        profiles = {"Smoke-test": {**profile, **{key:str(value) for key,value in paths.items()}, "isolated":str(root)},
                    "Live": {}}
        events = Queue()
        bridge = BridgeProcess(lambda event, detail: events.put((event, detail)))
        try:
            bridge.start(profiles,"Smoke-test",probe=True)
            port = None
            logs = []
            deadline = monotonic() + timeout
            while monotonic() < deadline:
                try:
                    event, detail = events.get(timeout=min(0.25, max(0,deadline-monotonic())))
                except Empty:
                    if not bridge.running():
                        break
                else:
                    if event == "log":
                        if match := re.fullmatch(r"CIRCE_UPDATE_HEALTH_PORT ([1-9]\d{0,4})",detail):
                            port = int(match[1])
                        logs = [*logs[-12:],detail]
                if port and 0 < port <= 65535 and bridge.running():
                    try:
                        health = json_service(f"http://127.0.0.1:{port}/health")
                    except (OSError,ValueError):
                        continue
                    if not isinstance(health,dict) or health.get("pid") != bridge.process.pid:
                        continue
                    if health.get("status") != "online" or health.get("version") != version:
                        raise OSError(f"Startup probe expected bridge {version}. The process reported {health.get('version')!r}.")
                    return
            reason = "\n".join(logs)
            raise OSError(f"Bridge {version} failed startup verification.\n{reason}".rstrip())
        finally:
            if bridge.running():
                try:
                    bridge.stop()
                    bridge.process.wait(timeout=10)
                except (OSError,subprocess.TimeoutExpired):
                    bridge.process.kill()
                    bridge.process.wait(timeout=5)


def update_installation(profiles, storage, *, source=ROOT):
    ensure_idle()
    targets = update_targets(profiles,source)
    files = declared_files(source)
    version = validate_runtime(files)
    paths = paths_for(profiles,"Smoke-test")
    backup = install_backup(targets,paths["campaign"],storage,files)
    try:
        for file in files:
            target = runtime_path(targets[file.role],file.name)
            if not target.is_file() or target.read_bytes() != file.content:
                target.parent.mkdir(parents=True,exist_ok=True)
                atomic_write(target,file.content)
            if target.read_bytes() != file.content:
                raise OSError(f"Could not verify the installed {file.name}.")
        verify_update_startup(profiles["Smoke-test"],files,targets,version)
    except Exception as error:
        try:
            restore_installation(profiles,backup,source=source)
        except Exception as rollback:
            raise OSError(f"Update stopped. Automatic rollback needs review. Backup: {backup}. {rollback}") from error
        raise OSError(f"Update rolled back. Backup: {backup}. {error}") from error
    return backup
