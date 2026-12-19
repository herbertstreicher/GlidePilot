"""Deterministic deadline tests. No API or wall-clock waits."""
import threading
import unittest
from unittest.mock import Mock
from live_api import Call, clock_text


class Timer(unittest.TestCase):
    def test_default_stops_at_five_minutes(self):
        call = Call(Mock(), threading.Event(), Mock())
        call.start_timer(100)
        self.assertEqual(call.deadline, 400)
        self.assertEqual(clock_text(call.clock_seconds(100), False), "5:00 left")
        self.assertEqual(call.clock_seconds(401), 0)

    def test_unlimited_survives_five_minutes_and_hours(self):
        call = Call(Mock(), threading.Event(), Mock(), limit=None)
        call.start_timer(100)
        self.assertGreater(call.deadline, 100 + 24 * 3600)
        self.assertEqual(clock_text(call.clock_seconds(401), True), "5:01 elapsed")
        self.assertEqual(clock_text(call.clock_seconds(3701), True), "1:00:01 elapsed")
        call.message('{"type":"session.closed"}')
        self.assertTrue(call.stop.is_set())

    def test_probe_deadlines_unchanged(self):
        for limit in (25, 27):
            call = Call(Mock(), threading.Event(), Mock(), limit=limit)
            call.start_timer(11)
            self.assertEqual(call.deadline, 11 + limit)
