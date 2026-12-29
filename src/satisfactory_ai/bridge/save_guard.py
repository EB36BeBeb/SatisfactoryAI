"""Cryptographic zero-touch guard protecting existing Satisfactory save and blueprint files."""

from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

PROTECTED_SUFFIXES = {".sav", ".sbp", ".sbpcfg"}
_SAVE_TIMESTAMP_RE = re.compile(
    r"(?:_autosave_\d+|_continue|_\d{6}-\d{6}(?:_continue)?)$", re.IGNORECASE
)


class SaveEntry(BaseModel):
    """Immutable metadata and SHA-256 fingerprint for a protected save/blueprint file."""

    rel_path: str
    size_bytes: int
    sha256: str


class SaveGuardManifest(BaseModel):
    """Pre-launch snapshot of every existing save/blueprint file under SaveGames."""

    save_root: str
    created_at_epoch: float
    common_dir_existed: bool = True
    files: dict[str, SaveEntry] = Field(default_factory=dict)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SaveFileGuard:
    """Verifies bit-for-bit integrity of existing Satisfactory saves around live test runs."""

    def __init__(self, save_root: Path | None = None) -> None:
        if save_root is not None:
            self.save_root = Path(save_root)
        else:
            local_app_data = os.environ.get("LOCALAPPDATA", "")
            self.save_root = Path(local_app_data) / "FactoryGame" / "Saved" / "SaveGames"

    def create_manifest(self, manifest_path: Path) -> SaveGuardManifest:
        """Scan `save_root` read-only and persist SHA-256 fingerprints to `manifest_path`."""
        files: dict[str, SaveEntry] = {}
        if self.save_root.exists():
            for path in sorted(self.save_root.rglob("*")):
                if not path.is_file():
                    continue
                if path.suffix.lower() not in PROTECTED_SUFFIXES:
                    continue
                rel = path.relative_to(self.save_root).as_posix()
                files[rel] = SaveEntry(
                    rel_path=rel,
                    size_bytes=path.stat().st_size,
                    sha256=_sha256_file(path),
                )

        manifest = SaveGuardManifest(
            save_root=str(self.save_root),
            created_at_epoch=time.time(),
            common_dir_existed=(self.save_root / "common").exists(),
            files=files,
        )
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        return manifest

    def discover_protected_sessions(self) -> set[str]:
        """Auto-discover all existing user session names on this PC to prevent accidental overwrites."""
        sessions: set[str] = set()
        env_extra = os.getenv("SATISFACTORY_PROTECTED_SESSIONS", "")
        for part in env_extra.split(","):
            if part.strip():
                sessions.add(part.strip())

        if not self.save_root.is_dir():
            return sessions

        bp_root = self.save_root / "blueprints"
        if bp_root.is_dir():
            for sub in bp_root.iterdir():
                if sub.is_dir() and sub.name and not sub.name.startswith("SatisfactoryAI_"):
                    sessions.add(sub.name)

        for sav in self.save_root.rglob("*.sav"):
            if not sav.is_file():
                continue
            stem = sav.stem
            if stem.startswith("ServerManager_V") or stem.startswith("SatisfactoryAI_"):
                continue
            cleaned = _SAVE_TIMESTAMP_RE.sub("", stem).strip()
            if cleaned:
                sessions.add(cleaned)

        return sessions

    def assert_safe_session_name(self, session_name: str, manifest: SaveGuardManifest) -> None:
        """Refuse any session name that could overlap existing user saves."""
        cleaned = session_name.strip()
        if not cleaned or not cleaned.startswith("SatisfactoryAI_"):
            raise ValueError(
                f"Unsafe test session name {session_name!r}: must start with 'SatisfactoryAI_'"
            )
        for protected in self.discover_protected_sessions():
            if protected and protected.lower() in cleaned.lower():
                raise ValueError(
                    f"Refusing to use session name {session_name!r} matching protected save {protected!r}"
                )

        lower_name = cleaned.lower()
        for rel_path in manifest.files:
            stem = Path(rel_path).stem.lower()
            if stem.startswith(lower_name):
                raise ValueError(
                    f"Session name {session_name!r} collides with existing save {rel_path!r}"
                )

    def cleanup_sandbox_saves(
        self,
        manifest: SaveGuardManifest,
        session_prefix: str = "SatisfactoryAI_Sandbox",
    ) -> list[str]:
        """Remove ONLY newly created temporary sandbox `.sav` files outside the pre-launch manifest."""
        if not session_prefix.startswith("SatisfactoryAI_"):
            raise ValueError(f"Refusing cleanup for non-sandbox prefix {session_prefix!r}")

        deleted: list[str] = []
        if not self.save_root.exists():
            return deleted

        for path in sorted(self.save_root.rglob("*.sav")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.save_root).as_posix()
            if rel in manifest.files:
                continue
            if path.name.startswith(session_prefix):
                path.unlink()
                deleted.append(rel)

        common_dir = self.save_root / "common"
        if (
            not manifest.common_dir_existed
            and common_dir.is_dir()
            and not any(common_dir.iterdir())
        ):
            common_dir.rmdir()

        return deleted

    def verify_manifest(self, manifest_path: Path) -> dict[str, Any]:
        """Verify every pre-existing protected save/blueprint matches its recorded SHA-256 hash."""
        manifest = SaveGuardManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        root = Path(manifest.save_root)
        missing: list[str] = []
        modified: list[str] = []

        for rel, entry in manifest.files.items():
            target = root / rel
            if not target.is_file():
                missing.append(rel)
                continue
            cur_size = target.stat().st_size
            cur_hash = _sha256_file(target)
            if cur_size != entry.size_bytes or cur_hash != entry.sha256:
                modified.append(
                    f"{rel} (expected {entry.size_bytes}B/{entry.sha256[:12]}, "
                    f"got {cur_size}B/{cur_hash[:12]})"
                )

        if missing or modified:
            raise RuntimeError(f"SaveFileGuard violation! missing={missing}, modified={modified}")

        return {
            "save_root": str(root),
            "verified_file_count": len(manifest.files),
            "all_untouched": True,
        }
