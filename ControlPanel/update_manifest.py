# SPDX-License-Identifier: AGPL-3.0-only
"""Shared file contract for a Smoke-test update ZIP and the Control Panel."""
import ast
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from zipfile import ZipFile, ZIP_DEFLATED

MANIFEST = "circe-update.json"
ROOTS = {"bridge": "Python", "foundry": "Foundry/circe-pf2e-gm"}
EXTENSIONS = {
    "bridge": {".py", ".json", ".bat", ".txt", ".csv"},
    "foundry": {".js", ".mjs", ".css", ".hbs", ".html", ".json", ".png", ".webp", ".svg", ".jpg", ".jpeg", ".woff2"},
}
LOCAL_FILES = {"circe-settings.json", "circe-art-settings.json", "circe-paths.json", "circe-models.json",
               "profiles.json", "preferences.json"}
LOCAL_DIRECTORIES = {"backup", "backups", "art", "diagnostics", "vault", "campaign", "pdfs", "semantic-index"}
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")
JS_IMPORT = re.compile(r"""(?:\bfrom\s+|\bimport\s*(?:\(\s*)?)['"](\.{1,2}/[^'"\r\n]+)['"]""")
CSS_URL = re.compile(r"""url\(\s*['"]?([^'")\s]+)""", re.I)


@dataclass(frozen=True)
class RuntimeFile:
    role: str
    name: str
    content: bytes

    @property
    def path(self):
        return f"{ROOTS[self.role]}/{self.name}"


def code_filename(role, name):
    if role not in EXTENSIONS or not isinstance(name, str):
        return False
    parts = name.split("/")
    return (all(PART.fullmatch(part) and not part.endswith(".") for part in parts)
            and not any(part.casefold() in LOCAL_DIRECTORIES - ({"art"} if role == "foundry" else set())
                        for part in parts[:-1])
            and parts[-1].casefold() not in LOCAL_FILES
            and PurePosixPath(name).suffix.casefold() in EXTENSIONS[role])


def runtime_path(root, name):
    """Reject symlinks, junctions and paths escaping an update or a backup."""
    path = root / name
    if root != root.resolve() or path != path.resolve():
        raise ValueError(f"Runtime path uses a redirected location: {name}")
    return path


def declared_files(source):
    source = source.resolve()
    manifest = source / MANIFEST
    if not manifest.is_file():
        raise ValueError(f"Update source is missing {MANIFEST}. Extract the complete update or select a current checkout.")
    try:
        data = json.loads(runtime_path(source, MANIFEST).read_text(encoding="utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid {MANIFEST}: {error}") from error
    if not isinstance(data, dict) or type(data.get("format")) is not int or data["format"] != 1:
        raise ValueError("Unsupported Circe update manifest format.")
    groups = data.get("files")
    if not isinstance(groups, dict) or set(groups) != set(ROOTS):
        raise ValueError("The update manifest must list both bridge and Foundry runtime files.")
    files = []
    for role, names in groups.items():
        if not isinstance(names, list) or not names or not all(code_filename(role, name) for name in names):
            raise ValueError(f"Invalid {role} runtime files in the update manifest.")
        if len(set(name.casefold() for name in names)) != len(names):
            raise ValueError(f"Duplicate {role} runtime file in the update manifest.")
        for name in names:
            relative = f"{ROOTS[role]}/{name}"
            path = runtime_path(source, relative)
            if not path.is_file():
                raise ValueError(f"Update is incomplete. Missing {relative}.")
            files.append(RuntimeFile(role, name, path.read_bytes()))
    checksums = data.get("sha256")
    if checksums is not None and checksums != {file.path: sha256(file.content).hexdigest() for file in files}:
        raise ValueError("Update file checksums do not match the archive manifest.")
    return files


def module_files(files):
    try:
        module = json.loads(files["module.json"].decode("utf-8-sig"))
        if module.get("id") != "circe-pf2e-gm":
            raise ValueError("Unexpected Foundry module id.")
        for field in ("esmodules", "scripts", "styles", "packs"):
            for name in module.get(field, ()):
                yield name.get("path") if field == "packs" else name
        for language in module.get("languages", ()):
            yield language.get("path")
    except (AttributeError, KeyError, TypeError, UnicodeError, ValueError) as error:
        raise ValueError(f"Invalid Foundry module manifest. {error}") from error


def validate_runtime(files):
    bridge = {file.name: file.content for file in files if file.role == "bridge"}
    foundry = {file.name: file.content for file in files if file.role == "foundry"}
    if "circe_bridge.py" not in bridge or "module.json" not in foundry:
        raise ValueError("The update must include the bridge entry point and Foundry manifest.")
    for file in files:
        if file.name.endswith(".py"):
            compile(file.content, file.path, "exec")
        elif file.name.endswith(".json"):
            try:
                json.loads(file.content.decode("utf-8-sig"))
            except (UnicodeError,json.JSONDecodeError) as error:
                raise ValueError(f"Invalid update file {file.path}: {error}") from error

    actual = set(foundry)
    for name in module_files(foundry):
        if not isinstance(name, str) or name not in actual:
            raise ValueError(f"Foundry requires {name!r}, but the update does not include it.")
    for name, content in foundry.items():
        text = content.decode("utf-8-sig") if name.endswith((".js", ".mjs", ".css")) else ""
        if name.endswith(".css"):
            refs = [ref for ref in CSS_URL.findall(text) if not ref.startswith(("#", "/", "data:", "https:", "http:"))]
        else:
            refs = JS_IMPORT.findall(text)
        for ref in refs:
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), ref.split("?", 1)[0].split("#", 1)[0]))
            if resolved not in actual:
                raise ValueError(f"Foundry {name} requires {resolved!r}, but the update does not include it.")

    syntax = ast.parse(bridge["circe_bridge.py"], filename="Python/circe_bridge.py")
    for node in syntax.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "BRIDGE_VERSION"
                                               for target in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and node.value.value:
                return node.value.value
    raise ValueError("The update bridge does not declare a version.")


def create_archive(source, destination):
    files = declared_files(source)
    validate_runtime(files)
    manifest = {"format": 1, "files": {role: [file.name for file in files if file.role == role] for role in ROOTS},
                "sha256": {file.path: sha256(file.content).hexdigest() for file in files}}
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, indent=2) + "\n")
        for file in files:
            archive.writestr(file.path, file.content)
        for name in ("docs/COMBAT-SMOKE-TEST.md", "CHANGELOG.md", "LICENSE"):
            path = source / name
            if path.is_file():
                archive.write(runtime_path(source.resolve(), name), name)
