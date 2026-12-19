"""Package MaaFramework runtime, MXU UI assets, resource bundle, interface.json, and agent.

Adapted from MaaXYZ/MaaPracticeBoilerplate/tools/install.py for the closers-maa/ layout.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

try:
    import jsonc
except ModuleNotFoundError as exc:
    raise ImportError(
        "Missing dependency 'json-with-comments' (imported as 'jsonc').\n"
        f"Install it with:\n  {sys.executable} -m pip install -r tools/requirements.txt"
    ) from exc

ROOT = Path(__file__).resolve().parent.parent
MAA_ROOT = ROOT / "closers-maa"
INSTALL_PATH = ROOT / "install"


def install_deps() -> None:
    bin_dir = ROOT / "deps" / "bin"
    if not bin_dir.exists():
        print('Please download MaaFramework to "deps" first.')
        sys.exit(1)

    shutil.copytree(
        bin_dir,
        INSTALL_PATH / "maafw",
        ignore=shutil.ignore_patterns("*.node", "*MaaPiCli*"),
        dirs_exist_ok=True,
    )
    agent_bin = ROOT / "deps" / "share" / "MaaAgentBinary"
    if agent_bin.exists():
        shutil.copytree(
            agent_bin,
            INSTALL_PATH / "maafw" / "MaaAgentBinary",
            dirs_exist_ok=True,
        )


def install_resource(version: str) -> None:
    shutil.copytree(
        MAA_ROOT / "assets" / "resource",
        INSTALL_PATH / "resource",
        dirs_exist_ok=True,
    )
    iface_dst = INSTALL_PATH / "interface.json"
    shutil.copy2(MAA_ROOT / "assets" / "interface.json", iface_dst)

    with open(iface_dst, "r", encoding="utf-8") as f:
        interface = jsonc.load(f)

    interface["version"] = version
    # In packaged layout, interface.json sits right next to agent/
    if "agent" in interface:
        interface["agent"]["child_args"] = ["./agent/main.py"]

    with open(iface_dst, "w", encoding="utf-8") as f:
        jsonc.dump(interface, f, ensure_ascii=False, indent=4)


def install_agent() -> None:
    shutil.copytree(
        MAA_ROOT / "agent",
        INSTALL_PATH / "agent",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        dirs_exist_ok=True,
    )


def install_chores() -> None:
    for name in ("README.md", "LICENSE"):
        src = ROOT / name
        if src.is_file():
            shutil.copy2(src, INSTALL_PATH / name)
    req = MAA_ROOT / "requirements.txt"
    if req.is_file():
        shutil.copy2(req, INSTALL_PATH / "requirements.txt")


def main() -> int:
    if len(sys.argv) < 4:
        print("Usage: python tools/install.py <version> <os> <arch>")
        print("Example: python tools/install.py v0.3.1 win x86_64")
        return 1

    version = sys.argv[1] or "v0.0.1"
    INSTALL_PATH.mkdir(parents=True, exist_ok=True)
    install_deps()
    install_resource(version)
    install_agent()
    install_chores()
    print(f"Install to {INSTALL_PATH} successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
