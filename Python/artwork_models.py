# SPDX-License-Identifier: AGPL-3.0-only
"""ComfyUI inventory, validated workflow choices, and cooperative GPU scheduling."""
import json
import math
import re
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlencode


KINDS = {"npc", "creature", "environment"}
PRIORITIES = {"gameplay": 3.0, "balanced": 1.0, "artwork": 0.0}


class ComfyHTTPError(ValueError):
    def __init__(self, path, status, detail):
        self.status = status
        super().__init__(f"ComfyUI {path.split('?', 1)[0]} returned HTTP {status}: {detail}")


def model_metadata(api, kind, name):
    try:
        return api("/view_metadata/" + kind + "?" + urlencode({"filename": name}))
    except ComfyHTTPError as error:
        if error.status != 404:
            raise
        # ComfyUI returns 404 for installed safetensors without metadata.
        return {}


def match_model(query, available):
    key = query.strip().casefold()
    if not key:
        raise ValueError("Supply a model name.")
    exact = [name for name in available if name.casefold() == key]
    matches = exact or [name for name in available if key in name.casefold()]
    if len(matches) != 1:
        if matches:
            raise ValueError("Which model did you mean? " + ", ".join(sorted(matches)[:12]))
        raise ValueError("No matching installed model.")
    return matches[0]


def strength(text):
    value = float(text)
    if not math.isfinite(value) or not -2 <= value <= 2:
        raise ValueError("Strength must be between -2 and 2.")
    return value


def family(metadata):
    for key in ("modelspec.architecture", "ss_base_model_version", "ss_sd_model_name"):
        label = str(metadata.get(key, "")).lower()
        if any(token in label for token in ("stable-diffusion-xl", "sdxl", "pony", "illustrious")):
            return "sdxl"
        if any(token in label for token in ("stable-diffusion-v1", "sd1", "sd_v1", "v1-5")):
            return "sd1"
        if any(token in label for token in ("stable-diffusion-v2", "sd_v2", "sd2")):
            return "sd2"
    return ""


def validate(api, config, checkpoints, loras, legacy):
    checkpoint = config["checkpoint"]
    if checkpoint not in checkpoints:
        raise ValueError("Selected checkpoint is no longer installed.")
    if any(item["name"] not in loras for item in config["loras"]):
        raise ValueError("A selected LoRA is no longer installed.")
    native = checkpoint == legacy["checkpoint"]
    names = [item["name"] for item in config["loras"]]
    if native and (not names or names == [item["name"] for item in legacy["loras"]]) and not config.get("reference"):
        return False
    expected = family(model_metadata(api, "checkpoints", checkpoint))
    needs_probe = not expected
    for name in names:
        incoming = family(model_metadata(api, "loras", name))
        if incoming and expected and incoming != expected:
            raise ValueError(f"Cannot verify {name} is compatible with {checkpoint}.")
        needs_probe |= not incoming
    if config.get("reference"):
        for node in ("LoadImage", "ImageScale", "VAEEncode"):
            if node not in api("/object_info/" + node):
                raise ValueError(f"Reference guidance requires the ComfyUI {node} node.")
        files = api("/object_info/LoadImage")["LoadImage"]["input"]["required"]["image"][0]
        if config["reference"]["image"] not in files:
            raise ValueError("Reference image is not in the ComfyUI input inventory.")
    return needs_probe


def load(db, scope):
    row = db.execute("SELECT settings FROM artwork_models WHERE campaign=? AND subject=?", scope).fetchone()
    return json.loads(row["settings"]) if row else {}


def save(db, scope, config):
    db.execute("""
        INSERT INTO artwork_models(campaign,subject,settings) VALUES(?,?,?)
        ON CONFLICT(campaign,subject) DO UPDATE SET settings=excluded.settings
    """, (*scope, json.dumps(config)))


class GPUCoordinator:
    """Wait for gameplay to go quiet before a new artwork submission."""

    def __init__(self):
        self.condition = threading.Condition()
        self.ollama = 0
        self.last_gameplay = 0

    @contextmanager
    def gameplay(self):
        with self.condition:
            self.ollama += 1
        try:
            yield
        finally:
            with self.condition:
                self.ollama -= 1
                self.last_gameplay = time.monotonic()
                self.condition.notify_all()

    def wait(self, priority, timeout=60):
        deadline = time.monotonic() + timeout
        with self.condition:
            while True:
                quiet = PRIORITIES[priority] - (time.monotonic() - self.last_gameplay)
                if not self.ollama and quiet <= 0:
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Artwork waited for gameplay GPU activity to finish. Retry the render.")
                self.condition.wait(remaining if self.ollama else min(quiet, remaining))

    @contextmanager
    def submission(self, priority, timeout):
        with self.condition:
            self.wait(priority, timeout)
            yield


class RenderSlot:
    """Serialize bridge jobs and let queued manual work go first."""

    def __init__(self):
        self.condition = threading.Condition()
        self.busy = False
        self.manual_waiters = 0

    def acquire(self, timeout, *, preferred=False):
        with self.condition:
            self.manual_waiters += int(preferred)
            try:
                available = self.condition.wait_for(
                    lambda: not self.busy and (preferred or not self.manual_waiters), timeout
                )
                if available:
                    self.busy = True
                return available
            finally:
                self.manual_waiters -= int(preferred)
                self.condition.notify_all()

    def release(self):
        with self.condition:
            self.busy = False
            self.condition.notify_all()


GPU = GPUCoordinator()
