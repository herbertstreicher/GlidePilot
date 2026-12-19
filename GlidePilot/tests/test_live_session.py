import unittest,threading,time
from unittest.mock import Mock,patch
from live_session import Session,useful

class Live(unittest.TestCase):
    def setUp(self):
        self.v=Mock()
        self.p=self.v.p
        p=self.p
        p.active=False
        p.settings.winfo_viewable.return_value=False
        p.root.grab_current.return_value=None
        p.selecting=False
        p.stop=threading.Event()
        p.run_id=6
        p.target_pid=300
        p.mac_driver.return_value.foreground.return_value=(300,'Safari')
        self.v.apps.return_value=[(300,'Safari')]
        self.s=Session(self.v)
        self.s.on=True
    def send(self,t):
        self.s.voice_start()
        self.s.dispatch(t,'draft',t)
    def test_front_window(self):
        self.send('show me where the reviews are')
        self.v.select.assert_called_with((300,'Safari'),announce=False)
        self.p.start.assert_called_once_with(voice_confirmed=True)
    def test_steer(self):
        self.p.active=True
        self.p.status.get.return_value='THINKING'
        self.s.voice_start()
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(self.p.run_id,7)
        self.p.status.get.return_value='PAUSED'
        self.s.dispatch('actually the other one','draft','actually the other one')
        self.p.redirect.assert_called_once()
    def test_unrelated_speech(self):
        self.send('nice weather outside')
        self.p.start.assert_not_called()
    def test_question(self):
        self.p.active=self.p.answering=True
        self.p.status.get.return_value='QUESTION'
        self.v.reply_until=time.monotonic()+20
        self.send('the green one')
        self.v.draft.assert_called_with('the green one')
        self.p.redirect.assert_called_once()
    def test_changed_focus(self):
        self.s.voice_start()
        self.p.mac_driver.return_value.foreground.return_value=(777,'TextEdit')
        self.s.dispatch('read the note','draft','read the note')
        self.p.start.assert_not_called()
    def test_protected(self):
        self.p.mac_driver.return_value.foreground.return_value=(777,'System Settings')
        self.send('read this')
        self.p.start.assert_not_called()
    def test_credentials(self):
        self.send('enter my password')
        self.p.start.assert_not_called()
    def test_muted(self):
        self.s.clear()
        self.send('show the first review')
        self.p.start.assert_not_called()
    def test_takeover(self):
        self.p.active=True
        self.p.status.get.return_value='THINKING'
        q=self.p.mac_driver.return_value.q
        q.CGEventSourceSecondsSinceLastEventType.return_value=4
        q.CGEventGetLocation.side_effect=[Mock(x=25,y=18),Mock(x=60,y=35)]
        self.s.take_over()
        self.s.take_over()
        self.assertTrue(self.p.stop.is_set())
        self.p.set_status.assert_called_once_with('PAUSED')
