#!/usr/bin/env python3
"""窗口切换器单元测试（Windows）。

直接导入真实的 window_switcher.pyw（通过 SourceFileLoader），
而不是复制函数，避免测试与实现漂移。
"""

import ctypes
import importlib.util
import shutil
import struct
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("window_switcher.pyw")
_spec = importlib.util.spec_from_loader(
    "window_switcher", SourceFileLoader("window_switcher", str(MODULE_PATH))
)
ws = importlib.util.module_from_spec(_spec)
sys.modules["window_switcher"] = ws
_spec.loader.exec_module(ws)


class TestParseHHMM(unittest.TestCase):
    def test_valid_times(self):
        cases = [
            ("18:00", (18, 0)),
            ("09:30", (9, 30)),
            ("00:00", (0, 0)),
            ("23:59", (23, 59)),
            (" 7:05 ", (7, 5)),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(ws.parse_hhmm(text), expected)

    def test_invalid_times(self):
        for text in ("", "   ", "abc", "25:00", "18:60", "18:00:00", "18", ":", None, 123):
            with self.subTest(text=text):
                self.assertIsNone(ws.parse_hhmm(text))


class TestNormalizeConfig(unittest.TestCase):
    def test_defaults_when_empty(self):
        self.assertEqual(ws.normalize_config({}), ws.DEFAULT_CONFIG)

    def test_partial_update_keeps_defaults(self):
        result = ws.normalize_config({"min_interval": 45})
        self.assertEqual(result["min_interval"], 45)
        self.assertEqual(result["max_interval"], 300)

    def test_clamps_and_type_coercion(self):
        result = ws.normalize_config({
            "min_interval": "5",           # 低于下限 -> 10
            "max_interval": 99999,         # 高于上限 -> 3600
            "burst_chance": 2.5,           # 高于上限 -> 1.0
            "idle_threshold": -10,         # 低于下限 -> 0
            "input_sim_chance": "bad",     # 非法 -> 默认值
            "input_sim_enabled": "no",     # 字符串假值 -> False
        })
        self.assertEqual(result["min_interval"], 10)
        self.assertEqual(result["max_interval"], 3600)
        self.assertEqual(result["burst_chance"], 1.0)
        self.assertEqual(result["idle_threshold"], 0)
        self.assertEqual(result["input_sim_chance"], ws.DEFAULT_CONFIG["input_sim_chance"])
        self.assertFalse(result["input_sim_enabled"])

    def test_max_interval_not_below_min(self):
        result = ws.normalize_config({"min_interval": 200, "max_interval": 50})
        self.assertEqual(result["max_interval"], 200)

    def test_extra_keys_are_dropped(self):
        result = ws.normalize_config({"unknown": 1, "min_interval": 50})
        self.assertNotIn("unknown", result)
        self.assertEqual(result["min_interval"], 50)

    def test_auto_stop_validation(self):
        self.assertEqual(
            ws.normalize_config({"auto_stop_time": " 17:30 "})["auto_stop_time"], "17:30"
        )
        self.assertEqual(ws.normalize_config({"auto_stop_time": ""})["auto_stop_time"], "")
        self.assertEqual(
            ws.normalize_config({"auto_stop_time": "25:00"})["auto_stop_time"],
            ws.DEFAULT_CONFIG["auto_stop_time"],
        )


class TestConfigPersistence(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="switcher_test_")
        self.path = Path(self.tmpdir) / "config.json"

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_and_load_roundtrip(self):
        cfg = ws.Config(self.path)
        cfg.data = ws.normalize_config({
            "min_interval": 45,
            "max_interval": 90,
            "auto_stop_time": "17:30",
            "input_sim_enabled": False,
        })
        cfg.save()

        loaded = ws.Config(self.path)
        self.assertEqual(loaded.min_interval, 45)
        self.assertEqual(loaded.max_interval, 90)
        self.assertEqual(loaded.auto_stop_time, "17:30")
        self.assertFalse(loaded.input_sim_enabled)

    def test_missing_file_uses_defaults(self):
        cfg = ws.Config(self.path)
        self.assertEqual(cfg.data, ws.DEFAULT_CONFIG)

    def test_corrupted_json_falls_back_to_defaults(self):
        self.path.write_text("{{{broken", encoding="utf-8")
        with patch.object(ws.log, "warning"):
            cfg = ws.Config(self.path)
        self.assertEqual(cfg.min_interval, ws.DEFAULT_CONFIG["min_interval"])


class TestICOGeneration(unittest.TestCase):
    def test_valid_ico_structure(self):
        ico = ws._generate_ico_bytes(32, 76, 175, 80)
        reserved, icon_type, count = struct.unpack_from("<HHH", ico, 0)
        self.assertEqual((reserved, icon_type, count), (0, 1, 1))
        self.assertGreater(len(ico), 100)

    def test_size_matches_calculation(self):
        for size in (16, 32, 48):
            with self.subTest(size=size):
                ico = ws._generate_ico_bytes(size, 0, 0, 0)
                row = ((size + 7) // 8 + 3) // 4 * 4
                expected = 6 + 16 + 40 + size * size * 4 + row * size
                self.assertEqual(len(ico), expected)

    def test_bpp_is_32(self):
        ico = ws._generate_ico_bytes(32, 100, 100, 100)
        self.assertEqual(struct.unpack_from("<H", ico, 6 + 6)[0], 32)


class TestInputStructure(unittest.TestCase):
    """SendInput 对 cbSize 极其敏感：结构体必须与 Win32 INPUT 完全一致。"""

    def test_input_size_matches_win32(self):
        expected = 40 if struct.calcsize("P") == 8 else 28
        self.assertEqual(ctypes.sizeof(ws.INPUT_S), expected)

    def test_keyboard_union_offset(self):
        expected_offset = 8 if struct.calcsize("P") == 8 else 4
        self.assertEqual(ws.INPUT_S.ki.offset, expected_offset)

    def test_simulate_key_press_uses_correct_cb_size(self):
        with patch.object(ws.user32, "SendInput", return_value=2) as send:
            ws.WindowManager.simulate_key_press(0x28)  # VK_DOWN
            args = send.call_args.args
            self.assertEqual(args[0], 2)
            self.assertEqual(args[2], ctypes.sizeof(ws.INPUT_S))


class TestSwitchOnce(unittest.TestCase):
    """覆盖切换决策路径；全部通过 mock 阻止真实窗口/按键操作。"""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="switcher_test_")
        cfg = ws.Config(Path(self.tmpdir) / "config.json")
        cfg.data = ws.normalize_config({
            "min_interval": 10,
            "max_interval": 10,
            "idle_threshold": 0,
            "input_sim_enabled": False,
        })
        self.engine = ws.SwitcherEngine(cfg)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _window_patches(self, windows=None, foreground=1, idle=999):
        if windows is None:
            windows = [(1, "窗口A"), (2, "窗口B")]
        return (
            patch.object(ws.WindowManager, "enum_visible_windows", return_value=windows),
            patch.object(ws.WindowManager, "get_foreground_window", return_value=foreground),
            patch.object(ws.WindowManager, "get_idle_seconds", return_value=idle),
            patch.object(ws.WindowManager, "switch_to_window"),
            patch.object(ws.WindowManager, "simulate_scroll_action"),
        )

    def test_switch_once_actually_switches(self):
        """回归测试：原实现因 target_title 未定义导致此处抛 NameError。"""
        with ExitStack() as stack:
            mocks = [stack.enter_context(p) for p in self._window_patches()]
            self.engine._switch_once()
            switch_mock = mocks[3]
            switch_mock.assert_called_once()
            self.assertIn(switch_mock.call_args.args[0], (1, 2))
            mocks[4].assert_not_called()

    def test_idle_user_skips_switch(self):
        self.engine.config.data["idle_threshold"] = 60
        with ExitStack() as stack:
            mocks = [stack.enter_context(p) for p in self._window_patches(idle=5)]
            self.engine._switch_once()
            mocks[3].assert_not_called()

    def test_no_visible_window_skips_switch(self):
        with ExitStack() as stack:
            mocks = [stack.enter_context(p) for p in self._window_patches(windows=[])]
            self.engine._switch_once()
            mocks[3].assert_not_called()

    def test_input_simulation_when_enabled(self):
        self.engine.config.data["input_sim_enabled"] = True
        self.engine.config.data["input_sim_chance"] = 1.0
        with ExitStack() as stack:
            stack.enter_context(patch.object(ws.time, "sleep"))
            mocks = [stack.enter_context(p) for p in self._window_patches()]
            self.engine._switch_once()
            mocks[4].assert_called_once()

    def test_switch_now_works_while_running(self):
        self.engine.running = True
        with patch.object(self.engine, "_switch_once") as switch_mock:
            self.engine.switch_now()
            switch_mock.assert_called_once()


class TestAutoStop(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="switcher_test_")
        cfg = ws.Config(Path(self.tmpdir) / "config.json")
        now_text = datetime.now().strftime("%H:%M")
        cfg.data = ws.normalize_config({"auto_stop_time": now_text})
        self.engine = ws.SwitcherEngine(cfg)
        self.engine.running = True
        # 模拟 _check_auto_stop 运行在切换线程内：旧的 stop() 会 self.join() 崩溃
        self.engine._thread = threading.current_thread()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_auto_stop_triggers_callback_without_self_join(self):
        called = []
        self.engine.set_stop_callback(lambda: called.append(True))
        result = self.engine._check_auto_stop()

        self.assertTrue(result)
        self.assertFalse(self.engine.running)
        self.assertEqual(called, [True])

    def test_auto_stop_triggers_only_once_per_day(self):
        called = []
        self.engine.set_stop_callback(lambda: called.append(True))
        self.assertTrue(self.engine._check_auto_stop())
        self.assertFalse(self.engine._check_auto_stop())
        self.assertEqual(called, [True])

    def test_auto_stop_disabled_when_empty(self):
        self.engine.config.data["auto_stop_time"] = ""
        self.assertFalse(self.engine._check_auto_stop())


if __name__ == "__main__":
    unittest.main(verbosity=2)
