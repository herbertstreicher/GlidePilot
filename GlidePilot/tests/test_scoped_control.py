import threading
import unittest
from unittest.mock import MagicMock
from desktop import MacDesktop, Frame
from core import Action
from providers import Cancelled


class ScopedControlTests(unittest.TestCase):
    def setUp(self):
        d = self.desktop = MacDesktop.__new__(MacDesktop)
        d.target_only = True
        d.ax = MagicMock()
        d.q = MagicMock()
        d.foreground = MagicMock(return_value=(720, 'Pad'))
        d.input_allowed = MagicMock(return_value=True)
        self.stop = threading.Event()
        self.frame = Frame(b'', (1560, 1020), (100, 400, 780, 510), 720, 'Pad')
        self.a = Action("click", "Open", "routine", x=500, y=500)
        d.ax.AXUIElementCopyElementAtPosition.return_value = (0, 'button')
        d.ax.AXUIElementGetPid.return_value = (0, 720)
        d.ax.AXUIElementCopyAttributeValue.return_value = (0, "AXButton")
        d.ax.AXUIElementPerformAction.return_value = 0

    def test_control_at_point(self):
        d = self.desktop
        self.assertEqual(d.execute(self.a, self.frame, self.stop), 'AXButton')
        self.assertEqual(d.ax.AXUIElementCopyElementAtPosition.call_args.args[1:3], (490, 655))
        d.ax.AXUIElementPerformAction.assert_called_once_with('button', d.ax.kAXPressAction)
        d.q.CGEventPost.assert_not_called()

    def test_focus(self):
        d = self.desktop
        d.ax.AXUIElementCopyAttributeValue.return_value = (0, d.ax.kAXTextFieldRole)
        d.ax.AXUIElementSetAttributeValue.return_value = 0
        d.execute(self.a, self.frame, self.stop)
        d.ax.AXUIElementSetAttributeValue.assert_called_once_with('button', d.ax.kAXFocusedAttribute, True)
        d.ax.AXUIElementPerformAction.assert_not_called()

    def test_wrong_owner(self):
        d = self.desktop
        d.ax.AXUIElementGetPid.return_value = (0, 721)
        with self.assertRaises(RuntimeError):
            d.execute(self.a, self.frame, self.stop)
        d.ax.AXUIElementPerformAction.assert_not_called()
        d.q.CGEventPost.assert_not_called()

    def test_stop(self):
        self.stop.set()
        with self.assertRaises(Cancelled):
            self.desktop.execute(self.a, self.frame, self.stop)

    def test_missing_permission(self):
        d = self.desktop
        d.input_allowed.return_value = False
        with self.assertRaises(RuntimeError):
            d.execute(self.a, self.frame, self.stop)
        d.ax.AXUIElementCopyElementAtPosition.assert_not_called()

    def test_targeted_typing(self):
        d = self.desktop
        d.execute(Action('type', 'Enter note', 'routine', text='GlidePilot live test 742'), self.frame, self.stop)
        d.q.CGEventPost.assert_not_called()
        self.assertEqual(d.q.CGEventPostToPid.call_count, 4)
        self.assertEqual({call.args[0] for call in d.q.CGEventPostToPid.call_args_list}, {720})
