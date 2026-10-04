import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def bootstrap_module(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "pi_gateway_bootstrap", Path(__file__).resolve().parents[3] / "scripts/setup_pi_gateway.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    run = Mock(return_value=SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
        "base": sys._base_executable, "version": list(sys.version_info[:2]),
    })))
    monkeypatch.setattr(module.subprocess, "run", run)
    return module, run


def existing_venv(tmp_path, *, enabled=False):
    target = tmp_path / ".venv"
    (target / "bin").mkdir(parents=True)
    (target / "bin/python").touch()
    (target / "pyvenv.cfg").write_text(f"home = /usr/bin\ninclude-system-site-packages = {str(enabled).lower()}\n")
    (target / "installed-eim-package").write_text("preserve installed dependencies")
    return target


def test_new_venv_inherits_system_packages(monkeypatch, tmp_path):
    module, _ = bootstrap_module(monkeypatch)
    builder = Mock()
    monkeypatch.setattr(module.venv, "EnvBuilder", builder)
    target = tmp_path / ".venv"
    module.prepare_venv(target)
    builder.assert_called_once_with(system_site_packages=True, symlinks=True, with_pip=True)
    builder.return_value.create.assert_called_once_with(target)


@pytest.mark.parametrize("check_only", [False, True])
def test_isolated_existing_venv_is_not_modified_without_explicit_migration(monkeypatch, tmp_path, check_only):
    module, _ = bootstrap_module(monkeypatch)
    target = existing_venv(tmp_path)
    before = (target / "pyvenv.cfg").read_bytes()
    builder = Mock()
    monkeypatch.setattr(module.venv, "EnvBuilder", builder)
    with pytest.raises(RuntimeError, match="--enable-system-site-packages"):
        module.prepare_venv(target, check_only=check_only)
    assert (target / "pyvenv.cfg").read_bytes() == before
    assert not list(target.glob("pyvenv.cfg.before-*"))
    builder.assert_not_called()


def test_explicit_same_python_migration_backs_up_config_and_preserves_packages(monkeypatch, tmp_path):
    module, _ = bootstrap_module(monkeypatch)
    target = existing_venv(tmp_path)
    before = (target / "pyvenv.cfg").read_bytes()
    builder = Mock()
    builder.return_value.create.side_effect = lambda path: (path / "pyvenv.cfg").write_text(
        "include-system-site-packages = true\n"
    )
    monkeypatch.setattr(module.venv, "EnvBuilder", builder)
    module.prepare_venv(target, enable_system_packages=True)
    builder.assert_called_once_with(system_site_packages=True, symlinks=True, with_pip=False)
    backups = list(target.glob("pyvenv.cfg.before-*"))
    assert len(backups) == 1 and backups[0].read_bytes() == before
    assert (target / "installed-eim-package").read_text() == "preserve installed dependencies"
    assert "true" in (target / "pyvenv.cfg").read_text()


def test_failed_migration_restores_old_config(monkeypatch, tmp_path):
    module, _ = bootstrap_module(monkeypatch)
    target = existing_venv(tmp_path)
    before = (target / "pyvenv.cfg").read_bytes()
    builder = Mock()
    def broken_create(path):
        (path / "pyvenv.cfg").write_text("incomplete configuration")
        raise OSError("disk failure")
    builder.return_value.create.side_effect = broken_create
    monkeypatch.setattr(module.venv, "EnvBuilder", builder)
    with pytest.raises(OSError, match="disk failure"):
        module.prepare_venv(target, enable_system_packages=True)
    assert (target / "pyvenv.cfg").read_bytes() == before
    assert (target / "installed-eim-package").exists()


def test_wrong_python_abi_refuses_in_place_migration(monkeypatch, tmp_path):
    module, run = bootstrap_module(monkeypatch)
    target = existing_venv(tmp_path)
    before = (target / "pyvenv.cfg").read_bytes()
    run.return_value.stdout = json.dumps({"base": "/custom/python3", "version": [3, 8]})
    with pytest.raises(RuntimeError, match="Do not change its interpreter in place"):
        module.prepare_venv(target, enable_system_packages=True)
    assert (target / "pyvenv.cfg").read_bytes() == before
    assert not list(target.glob("pyvenv.cfg.before-*"))


def test_check_of_ready_venv_is_read_only(monkeypatch, tmp_path):
    module, _ = bootstrap_module(monkeypatch)
    target = existing_venv(tmp_path, enabled=True)
    builder = Mock()
    monkeypatch.setattr(module.venv, "EnvBuilder", builder)
    before = (target / "pyvenv.cfg").read_bytes()
    module.prepare_venv(target, check_only=True)
    builder.assert_not_called()
    assert (target / "pyvenv.cfg").read_bytes() == before


def test_check_does_not_create_missing_venv_and_non_venv_is_never_overwritten(monkeypatch, tmp_path):
    module, _ = bootstrap_module(monkeypatch)
    target = tmp_path / ".venv"
    with pytest.raises(RuntimeError, match="does not exist"):
        module.prepare_venv(target, check_only=True)
    assert not target.exists()
    target.mkdir()
    with pytest.raises(RuntimeError, match="Refusing to overwrite"):
        module.prepare_venv(target)


def test_missing_os_package_has_actionable_error_without_apt_or_pip_execution(monkeypatch):
    module, run = bootstrap_module(monkeypatch)
    run.return_value = SimpleNamespace(returncode=1, stdout="", stderr="No module named 'picamera2'")
    with pytest.raises(RuntimeError, match="sudo apt install python3-picamera2"):
        module.probe_picamera2(Path("/usr/bin/python3"))
    assert run.call_count == 1
    assert run.call_args.args[0][:2] == ["/usr/bin/python3", "-c"]
