import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

from crestron_cli import main as main_module
from crestron_cli import state as state_module
from crestron_cli.state import default_state, get_state_path, load_state, save_state

APP_DIR_STATE = Path(state_module.__file__).resolve().parent.parent / "state.yaml"


class StatePathEnvMixin:
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("CRESTRON_STATE_PATH", None)

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()


class GetStatePathTests(StatePathEnvMixin, unittest.TestCase):
    def test_default_is_app_dir_state_when_unset(self) -> None:
        self.assertEqual(get_state_path(), APP_DIR_STATE)
        self.assertEqual(get_state_path().name, "state.yaml")

    def test_default_is_app_dir_state_when_blank(self) -> None:
        for blank in ("", "   "):
            os.environ["CRESTRON_STATE_PATH"] = blank
            self.assertEqual(get_state_path(), APP_DIR_STATE)

    def test_env_var_overrides_default(self) -> None:
        custom = self.tmp / "custom-state.yaml"
        os.environ["CRESTRON_STATE_PATH"] = str(custom)
        self.assertEqual(get_state_path(), custom)

    def test_env_var_expands_tilde(self) -> None:
        os.environ["HOME"] = str(self.tmp)
        os.environ["CRESTRON_STATE_PATH"] = "~/crestron/state.yaml"
        self.assertEqual(get_state_path(), self.tmp / "crestron" / "state.yaml")

    def test_state_path_constant_is_still_exported(self) -> None:
        self.assertIsInstance(state_module.STATE_PATH, Path)


class LoadSaveStatePathTests(StatePathEnvMixin, unittest.TestCase):
    def _write(self, path: Path, marker: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = default_state()
        data["base_url"] = marker
        path.write_text(yaml.safe_dump(data, sort_keys=False))

    def test_load_state_reads_env_path(self) -> None:
        custom = self.tmp / "nested" / "state.yaml"
        self._write(custom, "from-custom")
        os.environ["CRESTRON_STATE_PATH"] = str(custom)
        self.assertEqual(load_state()["base_url"], "from-custom")

    def test_load_state_reads_tilde_env_path(self) -> None:
        os.environ["HOME"] = str(self.tmp)
        self._write(self.tmp / "home-state.yaml", "from-home")
        os.environ["CRESTRON_STATE_PATH"] = "~/home-state.yaml"
        self.assertEqual(load_state()["base_url"], "from-home")

    def test_save_state_writes_env_path(self) -> None:
        custom = self.tmp / "out" / "state.yaml"
        os.environ["CRESTRON_STATE_PATH"] = str(custom)
        state = default_state()
        state["base_url"] = "saved-custom"
        save_state(state)
        self.assertTrue(custom.exists())
        self.assertEqual(yaml.safe_load(custom.read_text())["base_url"], "saved-custom")

    def test_save_state_writes_tilde_env_path(self) -> None:
        os.environ["HOME"] = str(self.tmp)
        os.environ["CRESTRON_STATE_PATH"] = "~/saved/state.yaml"
        save_state(default_state())
        self.assertTrue((self.tmp / "saved" / "state.yaml").exists())

    def test_explicit_path_argument_still_wins(self) -> None:
        os.environ["CRESTRON_STATE_PATH"] = str(self.tmp / "env-state.yaml")
        explicit = self.tmp / "explicit-state.yaml"
        save_state(default_state(), explicit)
        self.assertTrue(explicit.exists())
        self.assertFalse((self.tmp / "env-state.yaml").exists())
        self.assertIsInstance(load_state(explicit), dict)

    def test_runtime_env_change_is_picked_up(self) -> None:
        first = self.tmp / "first.yaml"
        second = self.tmp / "second.yaml"
        os.environ["CRESTRON_STATE_PATH"] = str(first)
        save_state(default_state())
        os.environ["CRESTRON_STATE_PATH"] = str(second)
        save_state(default_state())
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())


class _FakeClient:
    def __init__(self, config: object) -> None:
        self.config = config
        self.authkey = "fake-authkey"

    def get_rooms(self):
        return []

    def get_lights(self):
        return []

    def get_scenes(self):
        return []

    def get_speakers(self):
        return []


class InitializeStatePathOutputTests(StatePathEnvMixin, unittest.TestCase):
    def _initialize_state_path(self) -> str:
        config = SimpleNamespace(base_url="http://controller.example/cws/api")
        buffer = io.StringIO()
        with (
            mock.patch.object(main_module, "load_config", return_value=config),
            mock.patch.object(main_module, "CrestronClient", _FakeClient),
            redirect_stdout(buffer),
        ):
            code = main_module.main(["initialize", "--json"])
        self.assertEqual(code, 0, buffer.getvalue())
        payload = json.loads(buffer.getvalue())
        self.assertTrue(payload["success"])
        return payload["data"]["state_path"]

    def test_initialize_reports_default_app_dir_path(self) -> None:
        # Point the module file into the temp dir so the default path never
        # resolves to the real <repo>/state.yaml.
        fake_module = self.tmp / "app" / "crestron_cli" / "state.py"
        fake_module.parent.mkdir(parents=True)
        fake_state = self.tmp / "app" / "state.yaml"
        real_before = APP_DIR_STATE.read_bytes() if APP_DIR_STATE.exists() else None
        with mock.patch.object(state_module, "__file__", str(fake_module)):
            reported = self._initialize_state_path()
        self.assertEqual(reported, str(fake_state.resolve()))
        self.assertNotIn(".openclaw", reported)
        self.assertTrue(fake_state.exists())
        self.assertTrue(fake_state.resolve().is_relative_to(self.tmp.resolve()))
        if real_before is None:
            self.assertFalse(APP_DIR_STATE.exists())
        else:
            self.assertEqual(APP_DIR_STATE.read_bytes(), real_before)

    def test_initialize_reports_env_path(self) -> None:
        custom = self.tmp / "reported" / "state.yaml"
        os.environ["CRESTRON_STATE_PATH"] = str(custom)
        self.assertEqual(self._initialize_state_path(), str(custom))
        self.assertTrue(custom.exists())


class SaveStatePermissionTests(StatePathEnvMixin, unittest.TestCase):
    def test_save_state_creates_file_with_0600(self) -> None:
        target = self.tmp / "secure" / "state.yaml"
        save_state(default_state(), target)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(sorted(x.name for x in target.parent.iterdir()), ["state.yaml"])

    def test_save_state_tightens_existing_0644_file(self) -> None:
        target = self.tmp / "loose.yaml"
        target.write_text("base_url: old\n")
        os.chmod(target, 0o644)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
        state = default_state()
        state["base_url"] = "new"
        save_state(state, target)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(yaml.safe_load(target.read_text())["base_url"], "new")

    def test_failed_write_keeps_existing_file_and_removes_tmp(self) -> None:
        target = self.tmp / "keep" / "state.yaml"
        target.parent.mkdir()
        original = "base_url: keep-me\n"
        target.write_text(original)
        os.chmod(target, 0o600)
        with mock.patch.object(state_module.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                save_state(default_state(), target)
        self.assertEqual(target.read_text(), original)
        self.assertEqual(sorted(x.name for x in target.parent.iterdir()), ["state.yaml"])

    def test_failed_fsync_keeps_existing_file_and_removes_tmp(self) -> None:
        target = self.tmp / "keep2" / "state.yaml"
        target.parent.mkdir()
        original = "base_url: keep-me\n"
        target.write_text(original)
        with mock.patch.object(state_module.os, "fsync", side_effect=OSError("fsync failed")):
            with self.assertRaises(OSError):
                save_state(default_state(), target)
        self.assertEqual(target.read_text(), original)
        self.assertEqual(sorted(x.name for x in target.parent.iterdir()), ["state.yaml"])


if __name__ == "__main__":
    unittest.main()
