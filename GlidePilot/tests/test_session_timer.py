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


class SessionCost(unittest.TestCase):
    def test_video_uses_combined_rate_per_second(self):
        from live_api import video_cost
        self.assertEqual([video_cost(t) for t in (0, 30, 60, 300, 368, 600, 1200, 3600)],
                         ['$0.00','$0.04','$0.07','$0.35','$0.43','$0.70','$1.40','$4.20'])

    def test_choices_and_upgrade(self):
        from stream_panel import timer_preference
        prefs=Mock()
        values={}
        prefs.boolForKey_.side_effect=lambda k:bool(values.get(k))
        prefs.integerForKey_.side_effect=lambda k:values.get(k,0)
        prefs.setInteger_forKey_.side_effect=prefs.setBool_forKey_.side_effect=lambda v,k:values.update({k:v})
        self.assertEqual(timer_preference(prefs=prefs),5)
        values['UnlimitedLiveTime']=True
        self.assertEqual(timer_preference(prefs=prefs),0)
        for choice in (5,0,10,20):
            timer_preference(choice,prefs=prefs)
            self.assertEqual(timer_preference(prefs=prefs),choice)
        with self.assertRaises(ValueError):timer_preference(42,prefs=prefs)
        values['SessionLimitMinutes']=42
        self.assertEqual(timer_preference(prefs=prefs),5)

    def test_active_seconds_ignore_setup_and_do_not_count_down(self):
        from unittest.mock import patch
        for minutes in (5,10,20,0):
            report=Mock()
            c=Call(Mock(),threading.Event(),report,limit=minutes*60 or None)
            c.start_timer(0)
            c.report_clock(3.5)
            self.assertEqual(report.call_args.args[1][0]['video_seconds'],0)
            with patch('live_api.time.monotonic',return_value=4):
                c.message('{"type":"session.started"}')
            c.report_clock(64.2)
            stats,clock=report.call_args.args[1]
            self.assertEqual(stats['video_seconds'],60)
            self.assertEqual(clock,minutes*60-60 if minutes else 60)
            if minutes:self.assertEqual(c.deadline,4+minutes*60)
