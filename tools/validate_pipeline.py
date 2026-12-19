#!/usr/bin/env python3
"""Validate MaaFramework resource bundle, pipelines, templates, PI V2 interface, and agent registry."""

from __future__ import annotations

import json
import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAA_ROOT = ROOT / "closers-maa"
ASSETS_DIR = MAA_ROOT / "assets"
RES_DIR = ASSETS_DIR / "resource"
IMG_DIR = RES_DIR / "image"
PIPE_DIR = RES_DIR / "pipeline"
IFACE_PATH = ASSETS_DIR / "interface.json"
AGENT_DIR = MAA_ROOT / "agent"
AGENT_MAIN = AGENT_DIR / "main.py"


def strip_prefix(ref: str) -> str:
    return re.sub(r"^(\[JumpBack\]|\[Anchor\])+", "", ref)


def check_rect(rect, ctx: str, warnings: list[str]) -> None:
    if isinstance(rect, list) and len(rect) == 4:
        x, y, w, h = rect
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1920 or y + h > 1080:
            warnings.append(f"rect out of 1920x1080 bounds {rect} in {ctx}")


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []

    # 1. JSON syntax
    json.loads((RES_DIR / "default_pipeline.json").read_text(encoding="utf-8"))
    iface = json.loads(IFACE_PATH.read_text(encoding="utf-8"))

    nodes: dict[str, tuple[dict, str]] = {}
    for p in sorted(PIPE_DIR.rglob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        for k, v in data.items():
            if k in nodes:
                errors.append(f"duplicate node '{k}' in {p}")
            nodes[k] = (v, str(p))

    anchors: set[str] = set()
    custom_actions: set[str] = set()
    custom_recos: set[str] = set()

    def walk_reco(obj, ctx: str) -> None:
        if isinstance(obj, str):
            if obj not in nodes:
                errors.append(f"unknown recognition ref '{obj}' in {ctx}")
            return
        if not isinstance(obj, dict):
            return
        rtype = obj.get("type") if isinstance(obj.get("type"), str) else obj.get("recognition")
        param = obj.get("param", obj) if isinstance(obj.get("param"), dict) else obj
        if "roi" in param:
            check_rect(param["roi"], ctx, warnings)
        if rtype == "TemplateMatch":
            tpls = param.get("template", [])
            if isinstance(tpls, str):
                tpls = [tpls]
            for t in tpls:
                if not (IMG_DIR / t).is_file():
                    errors.append(f"missing template '{t}' in {ctx}")
        elif rtype == "Custom":
            name = param.get("custom_recognition")
            if name:
                custom_recos.add(name)
        elif rtype == "And":
            for sub in param.get("all_of", []):
                walk_reco(sub, ctx)
        elif rtype == "Or":
            for sub in param.get("any_of", []):
                walk_reco(sub, ctx)

    for name, (node, src) in nodes.items():
        for dep in ("is_sub", "interrupt"):
            if dep in node:
                errors.append(f"deprecated field '{dep}' in {name} ({src})")
        if "anchor" in node:
            a = node["anchor"]
            if isinstance(a, str):
                anchors.add(a)
            elif isinstance(a, list):
                anchors.update(a)
            elif isinstance(a, dict):
                anchors.update(a.keys())
        reco = node.get("recognition")
        if isinstance(reco, dict):
            walk_reco(reco, name)
        elif reco is not None:
            walk_reco(node, name)
        act = node.get("action")
        if isinstance(act, dict):
            aparam = act.get("param", {})
            if "target" in aparam:
                check_rect(aparam["target"], f"{name}.action.target", warnings)
            if act.get("type") == "Custom" and aparam.get("custom_action"):
                custom_actions.add(aparam["custom_action"])

    for name, (node, _src) in nodes.items():
        for field in ("next", "on_error"):
            for item in node.get(field, []) or []:
                if isinstance(item, dict):
                    target = item.get("name", "")
                    is_anchor = bool(item.get("anchor"))
                    is_jb = bool(item.get("jump_back"))
                else:
                    target = strip_prefix(item)
                    is_anchor = "[Anchor]" in item
                    is_jb = "[JumpBack]" in item
                if field == "on_error" and is_jb:
                    errors.append(f"[JumpBack] used inside on_error in {name} -> {item}")
                if is_anchor:
                    if target not in anchors:
                        errors.append(f"unknown anchor '{target}' in {name}.{field}")
                elif target not in nodes:
                    errors.append(f"unknown node ref '{target}' in {name}.{field}")

    # 2. interface.json checks
    task_names = {t["name"] for t in iface.get("task", [])}
    ctrl_names = {c["name"] for c in iface.get("controller", [])}
    options = iface.get("option", {})
    for t in iface.get("task", []):
        if t["entry"] not in nodes:
            errors.append(f"interface.json task entry '{t['entry']}' missing")
        for cn in t.get("controller", []):
            if cn not in ctrl_names:
                errors.append(f"interface.json task '{t['name']}' references unknown controller '{cn}'")
        for oname in t.get("option", []):
            if oname not in options:
                errors.append(f"interface.json task '{t['name']}' references unknown option '{oname}'")
    for oname, opt in options.items():
        if opt.get("type") in ("select", "checkbox", "switch"):
            case_names = {c["name"] for c in opt.get("cases", [])}
            default_case = opt.get("default_case")
            if opt.get("type") == "checkbox" and isinstance(default_case, list):
                for dc in default_case:
                    if dc not in case_names:
                        errors.append(f"option '{oname}' default_case '{dc}' not in cases")
            for case in opt.get("cases", []):
                for target_node in (case.get("pipeline_override") or {}).keys():
                    if target_node not in nodes:
                        errors.append(f"option '{oname}' case '{case['name']}' overrides unknown node '{target_node}'")
    for pr in iface.get("preset", []):
        if pr.get("controller") and pr["controller"] not in ctrl_names:
            errors.append(f"interface.json preset '{pr['name']}' references unknown controller '{pr['controller']}'")
        for tn in pr.get("task", []):
            if tn not in task_names:
                errors.append(f"interface.json preset '{pr['name']}' references unknown task '{tn}'")

    # 3. agent syntax & registrations
    main_src = AGENT_MAIN.read_text(encoding="utf-8")
    for ca in sorted(custom_actions):
        if f'"{ca}"' not in main_src:
            errors.append(f"custom action '{ca}' not registered in {AGENT_MAIN}")
    for cr in sorted(custom_recos):
        if f'"{cr}"' not in main_src:
            errors.append(f"custom recognition '{cr}' not registered in {AGENT_MAIN}")
    for py in sorted(AGENT_DIR.rglob("*.py")):
        py_compile.compile(str(py), doraise=True)

    # 4. real MaaFramework Resource load & enum checks
    try:
        from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum
        from maa.resource import Resource

        res = Resource()
        if not res.post_bundle(str(RES_DIR)).wait().succeeded:
            errors.append(f"Resource.post_bundle failed for {RES_DIR}")
        else:
            print(f"[ok] Resource.post_bundle loaded {len(res.node_list)} nodes")

        for c in iface.get("controller", []):
            if c.get("type") == "Win32":
                w = c.get("win32", {})
                if w.get("screencap") and not hasattr(MaaWin32ScreencapMethodEnum, w["screencap"]):
                    errors.append(f"invalid Win32 screencap '{w['screencap']}' in {c['name']}")
                if w.get("mouse") and not hasattr(MaaWin32InputMethodEnum, w["mouse"]):
                    errors.append(f"invalid Win32 mouse '{w['mouse']}' in {c['name']}")
                if w.get("keyboard") and not hasattr(MaaWin32InputMethodEnum, w["keyboard"]):
                    errors.append(f"invalid Win32 keyboard '{w['keyboard']}' in {c['name']}")
    except ModuleNotFoundError:
        warnings.append("maafw is not installed; skipped Resource.post_bundle and enum checks")

    for w in warnings:
        print(f"[warn] {w}")
    if errors:
        for e in errors:
            print(f"[fail] {e}", file=sys.stderr)
        return 1
    print(f"[ok] validated {len(nodes)} nodes, {len(anchors)} anchors, {len(custom_actions)} custom actions, {len(custom_recos)} custom recognitions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
