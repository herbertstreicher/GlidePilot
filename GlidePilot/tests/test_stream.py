import threading,unittest,asyncio,time,json
from unittest.mock import Mock,patch
import numpy as np
from live_desktop import DesktopSource,config,Mic
from live_api import LiveError
import context_actions as m

class Guard(unittest.TestCase):
    def setUp(self):
        self.stop=threading.Event()
        self.driver=Mock()
        self.driver.displays.return_value=[(1,True,(0,0,1000,800)),(2,False,(1000,0,1500,900))]
        self.driver.front_window.return_value=(92,(20,30,860,700))
        self.page=m.Page(10,92,'https://www.youtube.com/',(
            m.Video('Avengers: Doomsday - Movie Review','https://www.youtube.com/watch?v=7E26JaRkdxA'),
            m.Video('Doomsday trailer','https://www.youtube.com/watch?v=XXXXXXXXXXX')))
    def test_no_actions_by_default(self):
        self.assertEqual(config(False)['delegation'],{'type':'client'})
        self.assertFalse(config(True)['delegation']['responses']['parallel_tool_calls'])
    def test_resampling(self):
        mic=Mic((2,'headset'),Mock())
        self.assertEqual(mic.read(),bytes(1920))
        for n in (320,480,882,960):
            mic.frames.append(np.ones(n)*.3)
            self.assertEqual(len(mic.read()),1920)
    def test_reopen_once(self):
        mic=Mic((2,'headset'),Mock())
        mic.open=Mock()
        asyncio.run(mic.check())
        with self.assertRaises(LiveError): asyncio.run(mic.check())
        mic.open.assert_called_once()
