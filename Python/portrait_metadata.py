# SPDX-License-Identifier: AGPL-3.0-only
"""Metadata recorded at render time and conservative recovery from old notes."""
import json
import re
import struct


def snapshot(graph, created):
    sampler = graph["5"]["inputs"]
    reference = graph.get("20", {}).get("inputs", {}).get("image")
    dimensions = graph["21" if reference else "4"]["inputs"]
    return {
        "checkpoint": graph["1"]["inputs"]["ckpt_name"],
        "loras": [{"name": node["inputs"]["lora_name"], "model": node["inputs"]["strength_model"],
                   "clip": node["inputs"]["strength_clip"]}
                  for node in graph.values() if node["class_type"] == "LoraLoader"],
        "seed": sampler["seed"], "positive": str(graph["2"]["inputs"]["text"]),
        "negative": graph["3"]["inputs"]["text"], "sampler": sampler["sampler_name"],
        "scheduler": sampler["scheduler"], "steps": sampler["steps"], "cfg": sampler["cfg"],
        "resolution": f"{dimensions['width']} × {dimensions['height']}",
        "reference": reference, "denoise": sampler["denoise"], "generated_at": created,
    }


def legacy_note(body):
    header, separator, prompt = body.partition("**Prompt:** ")
    names = {
        "Checkpoint": "checkpoint", "Seed": "seed", "Sampler": "sampler", "Scheduler": "scheduler",
        "Steps": "steps", "CFG": "cfg", "Resolution": "resolution", "Reference image": "reference",
        "Denoise": "denoise", "Generated": "generated_at", "Negative prompt": "negative",
    }
    found = {}
    loras = []
    for line in header.splitlines():
        name, divider, value = line.partition(": ")
        if not divider or not value.strip():
            continue
        if name == "LoRA" and value.casefold() not in {"none", "disabled"}:
            strengths = re.fullmatch(r"(.+?) \(([+-]?\d+(?:\.\d+)?)\s*/\s*([+-]?\d+(?:\.\d+)?)\)", value)
            loras.append({"name": strengths[1] if strengths else value,
                          "model": strengths[2] if strengths else None, "clip": strengths[3] if strengths else None})
        elif name in names:
            found[names[name]] = value.strip()
    if loras:
        found["loras"] = loras
    elif re.search(r"^LoRAs?: (?:none|disabled)\s*$", header, re.I | re.M):
        found["loras"] = []
    if separator and prompt.strip():
        found["positive"] = prompt.strip()
    return found


def legacy_png(image):
    """Read ComfyUI's uncompressed prompt metadata and the PNG dimensions."""
    data = {}
    with image.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            return data
        for _ in range(2048):
            header = stream.read(8)
            if len(header) != 8:
                break
            size, kind = struct.unpack(">I4s", header)
            if kind == b"IEND":
                break
            if kind == b"IHDR" and size == 13:
                dimensions = stream.read(8)
                if len(dimensions) != 8:
                    break
                width, height = struct.unpack(">II", dimensions)
                if width and height:
                    data["resolution"] = f"{width} × {height}"
                stream.seek(9, 1)
            elif kind == b"tEXt" and size <= 1024 * 1024:
                field, _, value = stream.read(size).partition(b"\x00")
                stream.seek(4, 1)
                if field == b"prompt":
                    try:
                        data.update(snapshot(json.loads(value), None))
                    except (ValueError, KeyError, TypeError, AttributeError):
                        pass
            else:
                stream.seek(size + 4, 1)
    if data.get("generated_at") is None:
        data.pop("generated_at", None)
    return data


def display_loras(loras):
    if loras is None:
        return "unknown"
    return ", ".join(f"{entry['name']} (model {display(entry.get('model'))}, CLIP {display(entry.get('clip'))})"
                     for entry in loras) or "none"


def display(value):
    return str(value) if value is not None and value != "" else "unknown"
