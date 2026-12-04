# SPDX-License-Identifier: AGPL-3.0-only
"""Discover local Ollama models and select the model for each Circe role."""
import json
import threading
import time
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import Request, urlopen


DEFAULT_MODELS = {"narration": "circe-rp", "planner": "qwen3:8b", "memory": "qwen3:8b"}
BASE_URL = "http://127.0.0.1:11434"
CHATML_START, CHATML_END = "<|im_start|>", "<|im_end|>"


class OllamaModelUnavailable(ValueError):
    pass


def canonical(name):
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def model_request(model, messages, options):
    """Use installed templates, with profiles for the two benchmark imports."""
    identifier = model.casefold()
    rocinante = identifier.startswith("hf.co/thedrummer/rocinante-12b-v1.1-gguf:")
    qwen_dnd = identifier.startswith("hf.co/formatc/qwen3-4b-dnd:")
    if not (rocinante or qwen_dnd):
        return "/api/chat", dict(model=model, stream=False, messages=messages, **options)
    prompt = ""
    for msg in messages:
        content = msg["content"].replace(CHATML_START, "").replace(CHATML_END, "")
        prompt += f"{CHATML_START}{msg['role']}\n{content}{CHATML_END}\n"
    prompt += CHATML_START + "assistant\n"
    if qwen_dnd:
        prompt += "<think>\n\n</think>\n\n"
    payload = dict(model=model, stream=False, raw=True, prompt=prompt, **options)
    payload.pop("think", None)
    params = payload.get("options", {})
    payload["options"] = {**params, "stop": list(dict.fromkeys([*params.get("stop", []), CHATML_END, CHATML_START]))}
    return "/api/generate", payload


class OllamaModels:
    def __init__(self, open_url=None):
        self.open_url = open_url or urlopen
        self.names = ()
        self.remote = set()
        self.expires = 0
        self.active = {}
        self.capabilities = {}
        self.lock = threading.Lock()

    def read(self, path):
        with self.open_url(BASE_URL + path, timeout=4) as response:
            return json.load(response)["models"]

    def installed(self, *, refresh=False):
        with self.lock:
            if refresh or time.monotonic() >= self.expires:
                models = self.read("/api/tags")
                self.names = tuple(sorted(item["name"] for item in models))
                self.remote = {item["name"] for item in models if item.get("remote_host") or item.get("remote_model")}
                self.expires = time.monotonic() + 30
                if refresh:
                    self.capabilities.clear()
            return self.names

    def select(self, requested, *, fallback=False):
        selected = dict(DEFAULT_MODELS)
        if not isinstance(requested, dict):
            return selected
        for role, default in DEFAULT_MODELS.items():
            name = requested.get(role)
            if not isinstance(name, str) or not name.strip() or canonical(name.strip()) == canonical(default):
                continue
            try:
                installed = next((item for item in self.installed()
                                  if item.casefold() == canonical(name.strip()).casefold()), None)
                if installed is None:
                    raise ValueError(f"Ollama model '{name.strip()}' for {role} is not installed.")
                if "completion" not in self.model_capabilities(installed):
                    raise ValueError(f"Ollama model '{installed}' does not generate text. Choose a completion model for {role}.")
                selected[role] = installed
            except (OSError, ValueError) as error:
                if not fallback:
                    raise
                print(f"{error} Using {default} for {role}.", flush=True)
        return selected

    def catalog(self, *, refresh=False):
        names = self.installed(refresh=refresh)
        return {"installed": list(names), "compatible": self.compatible_models(names, "completion"),
                "defaults": DEFAULT_MODELS}

    def embedding_catalog(self):
        names = self.installed(refresh=True)
        local = [name for name in names if name not in self.remote
                 and not name.casefold().endswith((":cloud", "-cloud"))]
        return self.compatible_models(local, "embedding")

    def compatible_models(self, names, capability):
        compatible = []
        for name in names:
            try:
                if capability in self.model_capabilities(name):
                    compatible.append(name)
            except HTTPError as error:
                if error.code != 404:
                    raise
        return compatible

    def validate_settings(self, choices):
        if (not isinstance(choices, dict) or set(choices) != set(DEFAULT_MODELS) or
                any(not isinstance(value, str) for value in choices.values())):
            raise ValueError("Choose a model or the default for every role.")
        available = self.catalog(refresh=True)["compatible"]
        allowed = {name.casefold(): name for name in available}
        result = {}
        for role, value in choices.items():
            if value and canonical(value).casefold() not in allowed:
                raise ValueError(f"The {role} model is no longer available. Refresh and choose again.")
            result[role] = allowed[canonical(value).casefold()] if value else ""
        return result

    def model_capabilities(self, model):
        with self.lock:
            if model not in self.capabilities:
                request = Request(BASE_URL + "/api/show", json.dumps({"model":model}).encode(),
                                  {"Content-Type":"application/json"})
                with self.open_url(request, timeout=4) as response:
                    self.capabilities[model] = json.load(response).get("capabilities", [])
            return self.capabilities[model]

    @contextmanager
    def using(self, name):
        key = canonical(name)
        with self.lock:
            self.active[key] = self.active.get(key, 0) + 1
        try:
            yield
        finally:
            with self.lock:
                self.active[key] -= 1
                if not self.active[key]:
                    del self.active[key]

    def status(self, requested):
        names = self.installed(refresh=True)
        resident = {canonical(item["name"]) for item in self.read("/api/ps")}
        with self.lock:
            active = set(self.active)
        lines = []
        for role, default in DEFAULT_MODELS.items():
            name = requested.get(role, default) if isinstance(requested, dict) else default
            name = name.strip() if isinstance(name, str) and name.strip() else default
            key = canonical(name)
            state = ("running" if key in active and key in resident else
                     "loading or queued" if key in active else "loaded" if key in resident else
                     "idle" if key in names else f"missing; fallback {default}" if key != canonical(default) else "missing")
            lines.append(f"{role.title()}: {name} ({state})")
        return "\n".join([*lines, "", "Installed Ollama models", *("- " + name for name in names)])


MODELS = OllamaModels()
