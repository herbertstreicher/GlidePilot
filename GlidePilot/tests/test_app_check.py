import unittest
from unittest.mock import MagicMock
from PIL import Image, ImageDraw
from desktop import MacDesktop
from app_check import crop


class AppCheckTests(unittest.TestCase):
    def test_retina_coordinates(self):
        screen = Image.new("RGB", (2000, 1600), "navy")
        ImageDraw.Draw(screen).rectangle((340, 400, 1659, 1199), outline="#23cbae", width=28)
        image, bounds = crop(screen, True, 1000, 800)
        self.assertEqual(image.size, (1320, 800))
        self.assertEqual(bounds, (170, 200, 660, 400))

    def test_unrelated_window_is_rejected(self):
        with self.assertRaises(RuntimeError):
            crop(Image.new('RGB', (2000,1600), 'white'), True, 1000, 800)

    def test_textedit_removes_titlebar(self):
        _, bounds = crop(Image.new('RGB', (1454,1090)), False, 727, 545)
        self.assertEqual(bounds, (0,90,690,250))

    def test_per_app_grant_is_not_full_control(self):
        driver = MacDesktop.__new__(MacDesktop)
        ax = driver.ax = MagicMock()
        ax.kAXTrustedCheckOptionTargetBundleIdentifier = "target"
        ax.kAXTrustedCheckTargetAllApplications = "*"
        ax.AXIsProcessTrusted.return_value = True
        ax.AXIsProcessTrustedWithOptions.side_effect = lambda opts: opts["target"] == "test.app"
        driver.running = MagicMock()
        driver.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value = "test.app"
        self.assertTrue(driver.input_allowed(1))
        self.assertFalse(driver.input_allowed())
