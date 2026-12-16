"""Exercise PySide signals and timers without touching a real lamp."""

import os
import time
import unittest
from threading import Event
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from controller import Result
from milight import App


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        end = time.monotonic() + 3
        while not condition():
            self.assertLess(time.monotonic(), end)
            self.app.processEvents()
            time.sleep(0.005)

    def setUp(self):
        with patch("milight.Controller") as controller, patch(
            "milight.QSystemTrayIcon"
        ):
            self.device = controller.return_value
            self.device.read.return_value = Result(
                "局域网", dict(on_2=True, brightness=60, color_temperature=4000)
            )
            self.device.apply.side_effect = lambda changes: Result("局域网", changes)
            self.ui = App(self.app, "test")
        self.addCleanup(self.ui.close)
        self.wait_for(lambda: self.ui.ready)

    def test_debounce_and_late_response(self):
        release = Event()
        self.addCleanup(release.set)

        def apply(changes):
            release.wait(2)
            return Result("云端", changes)

        self.device.apply.side_effect = apply
        slider = self.ui.sliders["brightness"]
        self.assertEqual(self.ui.debounce.interval(), 150)
        slider.setValue(61)
        slider.setValue(62)
        self.ui.refresh()
        self.device.apply.assert_not_called()
        self.wait_for(lambda: self.device.apply.called)
        slider.setValue(63)
        slider.setValue(64)
        self.wait_for(lambda: not self.ui.debounce.isActive())
        self.assertEqual(self.device.apply.call_count, 1)
        release.set()
        self.wait_for(lambda: not self.ui.busy and not self.ui.pending)
        self.assertEqual(
            [c.args[0] for c in self.device.apply.call_args_list],
            [{"brightness": 62}, {"brightness": 64}],
        )
        self.assertEqual(slider.value(), 64)
        self.assertIn("云端", self.ui.status.text())
        self.assertEqual(self.device.read.call_count, 1)

    def test_scene_and_external_change(self):
        self.assertIn("局域网", self.ui.status.text())
        self.ui.scenes[0].click()
        self.wait_for(lambda: not self.ui.busy)
        self.device.apply.assert_called_once_with(
            dict(on_2=True, brightness=85, color_temperature=4500)
        )
        self.device.read.return_value = Result(
            "局域网", dict(on_2=False, brightness=30, color_temperature=3500)
        )
        self.wait_for(lambda: not self.ui.on)
        self.assertEqual(self.ui.sliders["brightness"].value(), 30)
        self.assertFalse(self.ui.sliders["brightness"].isEnabled())
        self.assertEqual(self.device.apply.call_count, 1)

    def test_error_redaction_and_recovery(self):
        self.device.read.side_effect = RuntimeError("sensitive-data")
        self.ui.refresh()
        self.wait_for(lambda: not self.ui.busy)
        self.assertNotIn("sensitive-data", self.ui.status.text())
        self.assertFalse(self.ui.power.isEnabled())
        self.device.read.side_effect = None
        self.ui.refresh()
        self.wait_for(lambda: self.ui.ready)
        self.ui.power.click()
        self.wait_for(lambda: not self.ui.busy)
        self.device.apply.assert_called_once_with({"on_2": False})
