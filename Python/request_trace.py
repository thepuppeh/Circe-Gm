# SPDX-License-Identifier: AGPL-3.0-only
"""Local, bounded diagnostics for bridge requests. Never surfaced as chat text."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from uuid import uuid4

CURRENT = ContextVar("circe_request", default=None)
LOCK = Lock()
MAX_BYTES = 8 * 1024 * 1024
REQUEST_ID = re.compile(r"[a-f0-9]{32}")


def request_id():
    current = CURRENT.get()
    return current[0] if current else None


def log(event, **details):
    current = CURRENT.get()
    if not current or current[1] is None:
        return
    ident, path, start = current
    record = {"request": ident, "time": datetime.now(timezone.utc).isoformat(),
              "ms": round((monotonic() - start) * 1000, 1), "event": event, **details}
    try:
        line = json.dumps(record, ensure_ascii=False, default=str)
        with LOCK:
            if path.exists() and path.stat().st_size >= MAX_BYTES:
                path.replace(path.with_suffix(".jsonl.1"))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
    except OSError as error:
        print(f"Circe request trace {ident}: {error}", flush=True)


@contextmanager
def capture(base, data):
    ident = uuid4().hex
    setting = os.environ.get("CIRCE_REQUEST_TRACE_FILE")
    path = Path(setting) if setting else Path(base) / "diagnostics" / "requests.jsonl"
    if setting == "off":
        path = None
    token = CURRENT.set((ident, path, monotonic()))
    supplied = data.get("trace_parent")
    parent = supplied if isinstance(supplied, str) and REQUEST_ID.fullmatch(supplied) else None
    try:
        log("received", action=data.get("action"), campaign=data.get("campaign"), actor=data.get("actor_uuid"),
            parent=parent, player=data.get("text"), continuation=data.get("plan_id"))
        yield ident
    except Exception as error:
        log("exception", reason=str(error))
        raise
    finally:
        log("finished")
        CURRENT.reset(token)
