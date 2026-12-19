import time
import threading
import unittest
from dataclasses import replace
from unittest.mock import patch, Mock
from speech import Microphone
from voice_commands import command,match_app,addressed,Challenge


class Commands(unittest.TestCase):
    def test_no_wake_word(self):
        self.assertEqual(command("Find my Documents."),("draft","find my documents"))
        self.assertEqual(command(" Start! "),("start",""))
        self.assertEqual(command("go ahead"),("yes",""))
        self.assertEqual(command("No"),("reject",""))
        self.assertEqual(command("No instead choose the second one"),("answer","choose the second one"))

    def test_does_not_execute_contained_commands(self):
        for text in ("don't approve","approve everything","confirm green now","yes or no",
                     "new task approve","share the window later","write stop in this field"):
            self.assertIn(command(text)[0],("task","draft","unknown"))

    def test_control(self):
        for text,name in (("mute microphone","mute"),("stop listening","mute"),("stop","stop"),
                          ("pause","pause"),("resume","resume"),("show commands","help"),
                          ("status","status"),("use chat","chat"),("compact","compact")):
            self.assertEqual(command(text)[0],name)

    def test_match(self):
        apps=[(52,"Safari"),(55,"TextEdit")]
        self.assertEqual(match_app("the browser",apps),apps[0])
        self.assertEqual(match_app("text edit",apps),apps[1])
        self.assertEqual(match_app("editor",apps),apps[1])
        self.assertIsNone(match_app("Saf",apps))
        self.assertIsNone(match_app("Safari",apps+[(72,"Safari")]))
        self.assertEqual(addressed("in safari find blue flowers",apps),(apps[0],"find blue flowers"))
        self.assertEqual(addressed("open text edit and write a note",apps),(apps[1],"write a note"))

    def test_expiry_and_binding(self):
        c=Challenge.new("approve",(1,"TextEdit","a"))
        self.assertTrue(c.matches(c.color,c.context))
        self.assertFalse(c.matches("",c.context))
        self.assertFalse(c.matches(c.color,(1,"Safari","a")))
        self.assertFalse(replace(c,expires=time.monotonic()-1).matches(c.color,c.context))

    def test_muted_never_opens_audio(self):
        mic=Microphone()
        with patch("speech.Decoder") as dec:
            mic.close()
            mic.start()
            dec.assert_not_called()
            self.assertIsNone(mic.thread)

    def simulate_gap(self,partial):
        import numpy as np
        mic=Microphone()
        fed=threading.Event()
        with patch("speech.Decoder") as dec,patch("sounddevice.query_devices",return_value={"default_samplerate":48000}),patch("sounddevice.InputStream") as get:
            stream=get.return_value.__enter__.return_value
            dec.return_value.last=partial
            dec.return_value.feed.side_effect=lambda *args: fed.set()
            mic.start()
            self.assertEqual(mic.events.get(timeout=4)[0],"ready")
            callback=get.call_args.kwargs['callback']
            samples=np.zeros((1920,1),dtype="float32")
            callback(samples,1920,None,Mock(input_overflow=True))
            for _ in range(22): callback(samples,1920,None,Mock(input_overflow=False))
            self.assertTrue(fed.wait(2))
            mic.close()
            mic.thread.join(2)
            self.assertEqual(mic.gaps,1)
            get.return_value.__exit__.assert_called_once()
            self.assertFalse(mic.thread.is_alive())
            return mic.events

    def test_audio_closes_and_idle_overflow_is_silent(self):
        self.assertTrue(self.simulate_gap("").empty())

    def test_mid_phrase_gap_discards_fragment(self):
        events=self.simulate_gap("confirm")
        self.assertEqual(events.get_nowait()[0],"gap")
        self.assertTrue(events.empty())

    def test_overloaded_decoder_drops_stale_command(self):
        import numpy as np
        mic=Microphone()
        busy=threading.Event()
        release=threading.Event()
        def slow(*args):
            busy.set()
            release.wait(2)
            return "final","yes"
        with patch("speech.Decoder") as dec,patch("sounddevice.query_devices",return_value={"default_samplerate":48000}),patch("sounddevice.InputStream") as get:
            dec.return_value.feed.side_effect=slow
            mic.start()
            self.assertEqual(mic.events.get(timeout=4)[0],"ready")
            callback=get.call_args.kwargs['callback']
            args=(np.zeros((1920,1),dtype="float32"),1920,None,Mock(input_overflow=False))
            callback(*args)
            self.assertTrue(busy.wait(2))
            for _ in range(50): callback(*args)
            self.assertGreater(mic.dropped,0)
            release.set()
            time.sleep(.1)
            mic.close()
            mic.thread.join(2)
            self.assertTrue(mic.events.empty())
