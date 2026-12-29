"""Unit tests for SaveFileGuard cryptographic integrity and sandbox cleanup."""

from __future__ import annotations

from pathlib import Path

import pytest

from satisfactory_ai.bridge.save_guard import SaveFileGuard


def test_save_guard_manifest_verify_and_sandbox_cleanup(tmp_path: Path) -> None:
    save_root = tmp_path / "SaveGames"
    user_dir = save_root / "76561198000000000"
    bp_dir = save_root / "blueprints" / "MyMainFactory"
    user_dir.mkdir(parents=True)
    bp_dir.mkdir(parents=True)

    user_save = user_dir / "MyMainFactory_autosave_0.sav"
    user_save.write_bytes(b"precious-user-save-data")
    user_bp = bp_dir / "SmelterArray4x.sbp"
    user_bp.write_bytes(b"blueprint-binary")
    user_bpcfg = bp_dir / "SmelterArray4x.sbpcfg"
    user_bpcfg.write_bytes(b"blueprint-cfg")

    manifest_path = tmp_path / "runs" / "save_guard_manifest.json"
    guard = SaveFileGuard(save_root=save_root)
    manifest = guard.create_manifest(manifest_path)

    assert len(manifest.files) == 3

    # Session name safety guards
    guard.assert_safe_session_name("SatisfactoryAI_Sandbox", manifest)
    with pytest.raises(ValueError):
        guard.assert_safe_session_name("MyMainFactory", manifest)
    with pytest.raises(ValueError):
        guard.assert_safe_session_name("SatisfactoryAI_MyMainFactory", manifest)
    with pytest.raises(ValueError):
        guard.assert_safe_session_name("RandomSession", manifest)

    # Simulate temporary sandbox autosave in common/
    common_dir = save_root / "common"
    common_dir.mkdir()
    sandbox_sav = common_dir / "SatisfactoryAI_Sandbox_autosave_0.sav"
    sandbox_sav.write_bytes(b"temp-sandbox-save")

    deleted = guard.cleanup_sandbox_saves(manifest, "SatisfactoryAI_Sandbox")
    assert deleted == ["common/SatisfactoryAI_Sandbox_autosave_0.sav"]
    assert not sandbox_sav.exists()
    assert not common_dir.exists()
    assert user_save.exists()

    # Verify zero-touch integrity passes
    result = guard.verify_manifest(manifest_path)
    assert result["all_untouched"] is True
    assert result["verified_file_count"] == 3


def test_save_guard_detects_single_byte_tampering(tmp_path: Path) -> None:
    save_root = tmp_path / "SaveGames"
    save_root.mkdir()
    target = save_root / "MyMainFactory_01.sav"
    target.write_bytes(b"original-bytes")

    manifest_path = tmp_path / "manifest.json"
    guard = SaveFileGuard(save_root=save_root)
    guard.create_manifest(manifest_path)

    # Mutate 1 byte
    target.write_bytes(b"original-byteX")
    with pytest.raises(RuntimeError, match="SaveFileGuard violation"):
        guard.verify_manifest(manifest_path)
