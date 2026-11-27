# tests/test_healthcheck.py
"""
Tests for scripts/healthcheck.py with one health file per alert instance.
"""
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'healthcheck.py'


@pytest.fixture
def healthcheck(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('healthcheck', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'HEALTH_DIR', tmp_path)
    monkeypatch.setenv('SCHEDULE_FREQUENCY_HOURS', '24')
    monkeypatch.setenv('SCHEDULE_TIMES_TIMEZONE', 'Europe/Athens')
    return module


def write_status(directory, name, status='OK', age_minutes=5, error=''):
    stamp = datetime.now(tz=ZoneInfo('Europe/Athens')) - timedelta(minutes=age_minutes)
    lines = [f"{status} {stamp.isoformat()}", "ALERT_TYPE: MasterChangeAlert", "TIMEZONE: Europe/Athens"]
    if error:
        lines.append(f"ERROR_MSG: {error}")
    (directory / name).write_text("\n".join(lines) + "\n")


def run(healthcheck):
    with pytest.raises(SystemExit) as exit_info:
        healthcheck.main()
    return exit_info.value.code


def test_healthy_when_every_file_is_ok(healthcheck, tmp_path, capsys):
    write_status(tmp_path, 'health_status.txt')
    write_status(tmp_path, 'health_status_triton.txt')
    assert run(healthcheck) == 0
    out = capsys.readouterr().out
    assert 'health_status.txt' in out and 'health_status_triton.txt' in out


def test_unhealthy_when_one_database_failed(healthcheck, tmp_path, capsys):
    write_status(tmp_path, 'health_status.txt')
    write_status(tmp_path, 'health_status_triton.txt', status='ERROR', error='connection timed out')
    assert run(healthcheck) == 1
    err = capsys.readouterr().err
    assert 'health_status_triton.txt' in err and 'connection timed out' in err


def test_unhealthy_when_one_file_is_stale(healthcheck, tmp_path, capsys):
    write_status(tmp_path, 'health_status.txt', age_minutes=3 * 24 * 60)
    write_status(tmp_path, 'health_status_triton.txt')
    assert run(healthcheck) == 1
    assert 'health_status.txt: too old' in capsys.readouterr().err


def test_unhealthy_without_any_health_file(healthcheck):
    assert run(healthcheck) == 1


def test_temporary_files_are_ignored(healthcheck, tmp_path):
    write_status(tmp_path, 'health_status.txt')
    (tmp_path / 'health_status_triton.tmp').write_text('partial')
    assert run(healthcheck) == 0
