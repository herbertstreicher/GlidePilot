import unittest
from unittest.mock import patch
from natural import Request,understand,route,run

class NaturalRequests(unittest.TestCase):
    def test_direct_site(self):
        for phrase in ("Open up YouTube.","Open up your tube","Can you open YouTube for me?","Go to You Tube",
                       "Please take me to youtube.com","Could you pull up YouTube in Safari?",
                       "Let's open YouTube","bring up youtube"):
            with self.subTest(phrase):
                self.assertEqual(understand(phrase),Request("site","youtube"))

    def test_app_and_note(self):
        self.assertEqual(understand("Open up Text Edit"),Request("app","textedit"))
        for phrase in ("Write green apple in TextEdit","Open TextEdit and write green apple",
                       "In Text Edit, type green apple","Open up Text Edit and write green apple"):
            self.assertEqual(understand(phrase),Request("note","textedit","green apple"))

    def test_unknown_or_negated_is_not_executed(self):
        for phrase in ("don't open youtube","I told her to open Youtube","you tube","the","and","your tube","do not open your tube","open your tube and play a song",
                       "open youtube and delete everything","stop","go to http://localhost",
                       "open YouTube; ls", "open Terminal", "click yes", "open youtube or mail",
                       "open YouTube and search for whales","never open TextEdit","open up -a terminal"):
            self.assertIsNone(understand(phrase),phrase)

    def test_route(self):
        self.assertEqual(route("In Safari, enter green apple and click preview"),("Safari","enter green apple and click preview"))
        self.assertEqual(route("Please find the note in TextEdit"),("TextEdit","find the note"))
        self.assertIsNone(route("don't open safari"))

    def test_open_is_fixed(self):
        with patch("natural.subprocess.run") as launcher:
            run(understand('Open up YouTube'))
            self.assertEqual(launcher.call_args.args[0],['/usr/bin/open','-b','com.apple.Safari','https://www.youtube.com/'])
            self.assertFalse(launcher.call_args.kwargs.get('shell',False))

    def test_live_headset_transcripts(self):
        self.assertEqual(route("what is the notes saying textedit"),("TextEdit","what does the note say"))
        self.assertEqual(route("what does the note say text edit"),("TextEdit","what does the note say"))
        self.assertEqual(route("Please read the note in TextEdit"),("TextEdit","read the note"))
        self.assertIsNone(route("read the page in safari and show it in textedit"))
        self.assertIsNone(understand("pun youtube"))
        self.assertIsNone(understand("don't open youtube"))

    def test_explicit_confirmation_only(self):
        from voice_commands import command
        for phrase in ("Please share this window","share this window","share window","share the window"):
            self.assertEqual(command(phrase),("share",""))
        for phrase in ("chair window","don't share this window","we should share this window","share","yes"):
            self.assertNotEqual(command(phrase),("share",""))
