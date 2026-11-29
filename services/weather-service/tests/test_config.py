"""config.py: a missing or invalid setting stops the service at startup with a clear message."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from helpers import TEST_SETTINGS

SERVICE_DIR = Path(__file__).parent.parent


def import_config_in(folder: Path, settings: dict) -> subprocess.CompletedProcess:
    """Copy config.py into `folder` (so no real .env is next to it) and import it there
    with exactly these settings in the environment."""
    shutil.copy(SERVICE_DIR / "config.py", folder / "config.py")
    env = {k: v for k, v in os.environ.items() if k not in TEST_SETTINGS} | settings
    return subprocess.run(
        [sys.executable, "-c", "import config"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
    )


def test_all_settings_present_starts(tmp_path):
    result = import_config_in(tmp_path, TEST_SETTINGS)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""  # started quietly, no warning or message


def test_missing_setting_stops_with_clear_message(tmp_path):
    """One setting missing: exit code 1, its name in one readable line, no traceback."""
    settings = {k: v for k, v in TEST_SETTINGS.items() if k != "FRESH_HOURS"}
    result = import_config_in(tmp_path, settings)
    assert result.returncode == 1
    assert "FRESH_HOURS" in result.stderr
    assert ".env.example" in result.stderr
    assert "Traceback" not in result.stderr


def test_invalid_setting_stops_with_clear_message(tmp_path):
    """A setting out of range (a zero timeout) is caught at startup, not on the first request."""
    result = import_config_in(tmp_path, TEST_SETTINGS | {"PROVIDER_TIMEOUT_SECONDS": "0"})
    assert result.returncode == 1
    assert "PROVIDER_TIMEOUT_SECONDS" in result.stderr
    assert "Traceback" not in result.stderr


def test_empty_api_key_is_allowed(tmp_path):
    """Open-Meteo's free tier needs no key, so the variable may be empty."""
    result = import_config_in(tmp_path, TEST_SETTINGS | {"PROVIDER_API_KEY": ""})
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""  # started quietly, no warning or message


def test_settings_from_env_file(tmp_path):
    """A .env next to config.py is enough to start."""
    (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in TEST_SETTINGS.items()))
    result = import_config_in(tmp_path, {})
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""  # started quietly, no warning or message


def test_load_settings_exits_in_process_when_a_setting_is_missing(tmp_path, monkeypatch, capsys):
    """Same as above, but in this process so coverage sees it: exit code 1 and the setting's name.

    config.py reads .env from its own folder, so chdir would not hide it; point the
    settings at an .env that does not exist instead. Nothing is reloaded, so nothing needs restoring.
    """
    import pytest

    import config

    monkeypatch.delenv("FRESH_HOURS")
    monkeypatch.setitem(config.Settings.model_config, "env_file", tmp_path / ".env")
    with pytest.raises(SystemExit) as stop:
        config.load_settings()
    assert stop.value.code == 1
    assert "Missing or invalid setting: FRESH_HOURS." in capsys.readouterr().err
