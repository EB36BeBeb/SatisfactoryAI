"""Cross-PC Satisfactory installation detection, environment doctor, and turnkey mod provisioning."""

from __future__ import annotations

import json
import os
import re
import shutil
import string
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from satisfactory_ai.bridge.save_guard import SaveFileGuard

FICSIT_CLI_LATEST_API = (
    "https://api.github.com/repos/satisfactorymodding/ficsit-cli/releases/latest"
)
SATISFACTORY_MCP_V12_ZIP_URL = "https://github.com/ksooad/satisfactory-mcp/releases/download/v1.2.0/SatisfactoryMCP-Windows.zip"

SHIPPING_CANDIDATES: list[tuple[Literal["steam", "egs", "unknown"], Path]] = [
    ("steam", Path(r"Engine\Binaries\Win64\FactoryGameSteam-Win64-Shipping.exe")),
    ("egs", Path(r"Engine\Binaries\Win64\FactoryGameEGS-Win64-Shipping.exe")),
    ("unknown", Path(r"Engine\Binaries\Win64\FactoryGame-Win64-Shipping.exe")),
]


class GameInstallInfo(BaseModel):
    """Resolved Satisfactory installation paths on the local PC."""

    game_dir: Path
    platform: Literal["steam", "egs", "unknown"]
    shipping_exe: Path
    mods_dir: Path
    docs_dir: Path


def _inspect_candidate_dir(candidate: Path) -> GameInstallInfo | None:
    if not candidate.is_dir():
        return None
    for platform, rel_exe in SHIPPING_CANDIDATES:
        exe = candidate / rel_exe
        if exe.is_file():
            return GameInstallInfo(
                game_dir=candidate,
                platform=platform,
                shipping_exe=exe,
                mods_dir=candidate / "FactoryGame" / "Mods",
                docs_dir=candidate / "CommunityResources" / "Docs",
            )
    return None


def _steam_library_roots() -> list[Path]:
    """Parse Steam libraryfolders.vdf to discover custom Steam library drives."""
    roots: list[Path] = []
    vdf_candidates = [
        Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
        Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
    ]
    for vdf in vdf_candidates:
        if not vdf.is_file():
            continue
        try:
            text = vdf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            raw = match.group(1).replace("\\\\", "\\")
            lib_root = Path(raw)
            if lib_root not in roots:
                roots.append(lib_root)
    return roots


def detect_satisfactory_install(
    explicit_dir: str | Path | None = None,
    extra_search_dirs: list[Path] | None = None,
) -> GameInstallInfo:
    """Locate Satisfactory across Steam custom drives, Epic Games Store, or `SATISFACTORY_GAME_DIR`."""
    candidates: list[Path] = []

    if explicit_dir:
        candidates.append(Path(explicit_dir))
    env_dir = os.getenv("SATISFACTORY_GAME_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))

    if extra_search_dirs:
        candidates.extend(extra_search_dirs)

    for lib in _steam_library_roots():
        candidates.append(lib / "steamapps" / "common" / "Satisfactory")

    # Standard Steam & Epic Games paths across mounted Windows drives
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            drive = Path(f"{letter}:\\")
            if not drive.exists():
                continue
            candidates.extend(
                [
                    drive
                    / "Program Files (x86)"
                    / "Steam"
                    / "steamapps"
                    / "common"
                    / "Satisfactory",
                    drive / "Program Files" / "Steam" / "steamapps" / "common" / "Satisfactory",
                    drive / "SteamLibrary" / "steamapps" / "common" / "Satisfactory",
                    drive / "Steam" / "steamapps" / "common" / "Satisfactory",
                    drive / "Program Files" / "Epic Games" / "Satisfactory",
                    drive / "Program Files" / "Epic Games" / "SatisfactoryEarlyAccess",
                    drive / "Epic Games" / "Satisfactory",
                ]
            )

    seen: set[str] = set()
    for cand in candidates:
        key = str(cand).lower()
        if key in seen:
            continue
        seen.add(key)
        found = _inspect_candidate_dir(cand)
        if found is not None:
            return found

    raise FileNotFoundError(
        "Could not auto-detect Satisfactory installation. Set SATISFACTORY_GAME_DIR in .env "
        "(e.g. D:\\SteamLibrary\\steamapps\\common\\Satisfactory or "
        "C:\\Program Files\\Epic Games\\Satisfactory) or pass --game-dir."
    )


def _find_mod_dir(mods_dir: Path, mod_name: str) -> Path | None:
    if not mods_dir.is_dir():
        return None
    for sub in (mods_dir / mod_name, mods_dir / "GameFeatures" / mod_name):
        if sub.is_dir():
            return sub
    return None


def run_doctor(game_dir: str | Path | None = None) -> dict[str, Any]:
    """Run a non-destructive cross-PC readiness check for SatisfactoryAI."""
    report: dict[str, Any] = {
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "game_install": {"found": False},
        "mods": {
            "SML": False,
            "FicsitRemoteMonitoring": False,
            "SatisfactoryMCP": False,
            "mcp_token_present": False,
        },
        "save_guard": {},
        "ready_for_live_api": False,
    }

    try:
        install = detect_satisfactory_install(game_dir)
        report["game_install"] = {
            "found": True,
            "game_dir": str(install.game_dir),
            "platform": install.platform,
            "shipping_exe": str(install.shipping_exe),
            "mods_dir": str(install.mods_dir),
            "docs_available": install.docs_dir.is_dir(),
        }
        sml = _find_mod_dir(install.mods_dir, "SML")
        frm = _find_mod_dir(install.mods_dir, "FicsitRemoteMonitoring")
        mcp = _find_mod_dir(install.mods_dir, "SatisfactoryMCP")
        token_found = (
            any(install.mods_dir.rglob("mcp_token.txt")) if install.mods_dir.is_dir() else False
        )
        mcp_version: str | None = None
        if mcp is not None:
            uplugin = mcp / "SatisfactoryMCP.uplugin"
            if uplugin.is_file():
                try:
                    uplugin_data = json.loads(uplugin.read_text(encoding="utf-8", errors="ignore"))
                    mcp_version = (
                        str(
                            uplugin_data.get("SemVersion") or uplugin_data.get("VersionName") or ""
                        ).strip()
                        or None
                    )
                except Exception:
                    mcp_version = None
        report["mods"] = {
            "SML": sml is not None,
            "FicsitRemoteMonitoring": frm is not None,
            "SatisfactoryMCP": mcp is not None,
            "mcp_version": mcp_version,
            "mcp_token_present": token_found,
        }
        report["ready_for_live_api"] = all([sml is not None, frm is not None, mcp is not None])
    except FileNotFoundError as exc:
        report["game_install"] = {"found": False, "error": str(exc)}

    guard = SaveFileGuard()
    protected_sessions = sorted(guard.discover_protected_sessions())
    save_files_count = (
        sum(
            1
            for p in guard.save_root.rglob("*")
            if p.is_file() and p.suffix.lower() in {".sav", ".sbp", ".sbpcfg"}
        )
        if guard.save_root.is_dir()
        else 0
    )
    report["save_guard"] = {
        "save_root": str(guard.save_root),
        "protected_file_count": save_files_count,
        "protected_sessions": protected_sessions,
    }
    return report


def _download_ficsit_cli(dest_exe: Path) -> Path:
    dest_exe.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        FICSIT_CLI_LATEST_API,
        headers={"User-Agent": "SatisfactoryAI-Deploy", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        release = json.loads(resp.read().decode("utf-8"))
    assets = release.get("assets") or []
    asset = next(
        (
            a
            for a in assets
            if a.get("name") == "ficsit_windows_amd64.exe"
            or re.search(r"windows.*amd64.*\.exe$", str(a.get("name", "")))
        ),
        None,
    )
    if asset is None:
        raise RuntimeError("Could not locate ficsit_windows_amd64.exe in latest ficsit-cli release")
    dl_req = urllib.request.Request(
        asset["browser_download_url"],
        headers={"User-Agent": "SatisfactoryAI-Deploy"},
    )
    with urllib.request.urlopen(dl_req, timeout=60.0) as resp:
        dest_exe.write_bytes(resp.read())
    return dest_exe


def upgrade_satisfactory_mcp_v12(
    game_dir: str | Path | None = None,
    tools_dir: Path = Path("tools"),
) -> dict[str, Any]:
    """Overlay SatisfactoryMCP v1.2.0 Windows release binaries while preserving mcp_token.txt/mcp.ini."""
    install = detect_satisfactory_install(game_dir)
    mcp_dir = install.mods_dir / "SatisfactoryMCP"
    mcp_dir.mkdir(parents=True, exist_ok=True)

    zip_path = tools_dir / "SatisfactoryMCP-v1.2.0.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if not zip_path.is_file():
        print(f"[Deploy] Downloading SatisfactoryMCP v1.2.0 -> {zip_path} ...")
        req = urllib.request.Request(
            SATISFACTORY_MCP_V12_ZIP_URL,
            headers={"User-Agent": "SatisfactoryAI-Deploy"},
        )
        with urllib.request.urlopen(req, timeout=60.0) as resp:
            zip_path.write_bytes(resp.read())

    preserved: dict[str, bytes] = {}
    for fname in ("mcp_token.txt", "mcp.ini"):
        fpath = mcp_dir / fname
        if fpath.is_file():
            preserved[fname] = fpath.read_bytes()

    extracted_files: list[str] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        file_members = [m for m in members if not m.is_dir()]
        has_root_prefix = bool(file_members) and all(
            m.filename.replace("\\", "/").startswith("SatisfactoryMCP/") for m in file_members
        )
        for member in file_members:
            rel = member.filename.replace("\\", "/")
            if has_root_prefix:
                rel = rel[len("SatisfactoryMCP/") :]
            if not rel or rel in ("mcp_token.txt", "mcp.ini"):
                continue
            dest = mcp_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted_files.append(rel)

    for fname, raw in preserved.items():
        (mcp_dir / fname).write_bytes(raw)

    uplugin = mcp_dir / "SatisfactoryMCP.uplugin"
    version = None
    if uplugin.is_file():
        try:
            uplugin_data = json.loads(uplugin.read_text(encoding="utf-8", errors="ignore"))
            version = uplugin_data.get("SemVersion") or uplugin_data.get("VersionName")
        except Exception:
            version = None

    return {
        "ok": version == "1.2.0" and len(extracted_files) > 0,
        "mcp_dir": str(mcp_dir),
        "mcp_version": version,
        "extracted_files": extracted_files,
        "preserved_files": sorted(preserved.keys()),
    }


def setup_mods(
    game_dir: str | Path | None = None,
    tools_dir: Path = Path("tools"),
) -> dict[str, Any]:
    """One-command cross-PC provisioning of SML + FicsitRemoteMonitoring + SatisfactoryMCP via ficsit-cli."""
    install = detect_satisfactory_install(game_dir)
    ficsit_exe = tools_dir / "ficsit.exe"
    if not ficsit_exe.is_file():
        print(f"[Deploy] Downloading latest ficsit-cli -> {ficsit_exe} ...")
        _download_ficsit_cli(ficsit_exe)

    state_dir = tools_dir / "ficsit_state"
    cache_dir = tools_dir / "ficsit_cache"
    state_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    profiles_payload = {
        "profiles": {
            "Default": {"mods": None, "name": "Default", "required_targets": None},
            "SatisfactoryAI": {
                "mods": {
                    "FicsitRemoteMonitoring": {"version": ">=1.0.0", "enabled": True},
                    "SatisfactoryMCP": {"version": ">=0.0.1", "enabled": True},
                },
                "name": "SatisfactoryAI",
                "required_targets": None,
            },
        },
        "selected_profile": "SatisfactoryAI",
        "version": 0,
    }
    installations_payload = {
        "selected_installation": "",
        "installations": [
            {
                "path": str(install.game_dir),
                "profile": "SatisfactoryAI",
                "vanilla": False,
            }
        ],
        "version": 0,
    }
    (state_dir / "profiles.json").write_text(
        json.dumps(profiles_payload, indent=2), encoding="utf-8"
    )
    (state_dir / "installations.json").write_text(
        json.dumps(installations_payload, indent=2), encoding="utf-8"
    )

    cmd = [
        str(ficsit_exe),
        "--local-dir",
        str(state_dir),
        "--cache-dir",
        str(cache_dir),
        "apply",
    ]
    print(f"[Deploy] Running ficsit-cli apply for {install.game_dir} ...")
    subprocess.run(cmd, check=True)

    mcp_upgrade: dict[str, Any] = {"ok": False}
    try:
        mcp_upgrade = upgrade_satisfactory_mcp_v12(game_dir=install.game_dir, tools_dir=tools_dir)
    except Exception as exc:
        mcp_upgrade = {"ok": False, "warning": f"v1.2.0 overlay skipped: {exc}"}

    sml = _find_mod_dir(install.mods_dir, "SML")
    frm = _find_mod_dir(install.mods_dir, "FicsitRemoteMonitoring")
    mcp = _find_mod_dir(install.mods_dir, "SatisfactoryMCP")
    return {
        "ok": all([sml is not None, frm is not None, mcp is not None]),
        "game_dir": str(install.game_dir),
        "platform": install.platform,
        "installed": {
            "SML": str(sml) if sml else None,
            "FicsitRemoteMonitoring": str(frm) if frm else None,
            "SatisfactoryMCP": str(mcp) if mcp else None,
        },
        "mcp_v12_upgrade": mcp_upgrade,
    }
