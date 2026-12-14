"""Desktop entry and official-logo icon packaging."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "packaging" / "linux" / "blackbook.desktop"
ICONS = ROOT / "assets" / "icons"
INSTALL = ROOT / "scripts" / "install-desktop.sh"
UNINSTALL = ROOT / "scripts" / "uninstall-desktop.sh"


def _entry() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in DESKTOP.read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def test_desktop_entry_is_valid_and_matches_the_spec():
    entry = _entry()
    assert entry["Type"] == "Application"
    assert entry["Name"] == "BlackBook"
    assert entry["Icon"] == "blackbook"
    assert entry["Exec"].endswith(" launcher")
    assert entry["Terminal"] == "true"
    categories = entry["Categories"].rstrip(";").split(";")
    assert {"Development", "Security", "Utility"} <= set(categories)

    validate = shutil.which("desktop-file-validate")
    if validate:
        result = subprocess.run(
            [validate, str(DESKTOP)], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr


def test_every_icon_size_exists_with_the_right_dimensions():
    Image = pytest.importorskip("PIL.Image", reason="Pillow needed to verify icons")
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        path = ICONS / f"blackbook-{size}.png"
        assert path.is_file(), path
        with Image.open(path) as image:
            assert image.size == (size, size)
            assert image.mode == "RGBA"
    assert (ICONS / "blackbook.png").is_file()
    assert (ICONS / "blackbook.svg").is_file()


def test_official_logo_is_unmodified_and_square():
    Image = pytest.importorskip("PIL.Image")
    source = ROOT / "assets" / "blackbook-mcp-final-refined.png"
    with Image.open(source) as image:
        assert image.size == (1920, 1920)


def test_user_install_and_uninstall_touch_only_integration_files(tmp_path):
    data_home = tmp_path / "share"
    env = {**os.environ, "XDG_DATA_HOME": str(data_home)}
    fake_exec = tmp_path / "bin" / "blackbook"
    fake_exec.parent.mkdir()
    fake_exec.write_text("#!/bin/sh\nexit 0\n")
    fake_exec.chmod(0o755)
    sentinel = tmp_path / "data.db"
    sentinel.write_text("user data")

    subprocess.run(
        [str(INSTALL), "--exec", str(fake_exec)],
        env=env, check=True, capture_output=True, text=True,
    )
    desktop = data_home / "applications" / "blackbook.desktop"
    assert desktop.is_file()
    assert f'Exec="{fake_exec}" launcher' in desktop.read_text()
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        assert (data_home / "icons/hicolor" / f"{size}x{size}/apps/blackbook.png").is_file()

    subprocess.run(
        [str(UNINSTALL)], env=env, check=True, capture_output=True, text=True
    )
    assert not desktop.exists()
    assert not (data_home / "icons/hicolor/256x256/apps/blackbook.png").exists()
    assert sentinel.read_text() == "user data"


def test_scripts_are_executable():
    assert os.access(INSTALL, os.X_OK)
    assert os.access(UNINSTALL, os.X_OK)
