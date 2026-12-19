import threading,unittest
from unittest.mock import Mock,patch
from dataclasses import replace
from types import SimpleNamespace as NS
from PIL import Image
from core import Action
from desktop import encoded
from context_actions import search_url
from video_route import Choice,match_choice,player_motion,select,playback
from safari_window import Window,WindowChanged,current_tab,valid_window,check_window

URL='https://www.youtube.com/watch?v=7E26JaRkdxA'
SELECTED=Choice('Avengers: Doomsday - Movie Review','Dan Murrell',URL)
ANSWER=Action('done','Identified exact title and channel','routine',text=SELECTED.title+' | Dan Murrell')
RESULT=Window(150,6,(15,21,1800,800),'example - YouTube',search_url('example'))

class VideoVerification(unittest.TestCase):
    def test_exact_match(self):
        self.assertEqual(match_choice(ANSWER,[SELECTED]),SELECTED)
        self.assertIsNone(match_choice(ANSWER,[replace(SELECTED,channel='Different')]))
        self.assertIsNone(match_choice(ANSWER,[SELECTED,replace(SELECTED,url=URL[:-1]+'B')]))
        self.assertIsNone(match_choice(replace(ANSWER,kind='ask'),[SELECTED]))
    def test_never_follow_arbitrary_url(self):
        self.assertIsNone(match_choice(ANSWER,[replace(SELECTED,url='https://example.org/')]))
        self.assertIsNone(match_choice(replace(ANSWER,text=URL),[SELECTED]))
    def test_title_fallback_is_exact(self):
        w=replace(RESULT,address=None)
        self.assertTrue(valid_window(w,RESULT.title,RESULT.address))
        self.assertFalse(valid_window(w,'example - YouTube other tab',RESULT.address))
        self.assertFalse(valid_window(RESULT,RESULT.title,URL))
    def test_chrome_fallback(self):
        field=dict(AXRole='AXTextField',AXIdentifier='WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD',AXValue=URL)
        win=dict(AXChildren=[field,dict(AXRole='AXWebArea')])
        self.assertEqual(current_tab(win,dict.get),URL)
        field['AXFocused']=True
        with self.assertRaises(WindowChanged): current_tab(win,dict.get)
    def test_conflicting_urls(self):
        win=dict(AXDocument=URL,AXChildren=[dict(AXRole='AXWebArea',AXURL=URL[:-1]+'X')])
        with self.assertRaises(WindowChanged): current_tab(win,dict.get)
    def test_identity_checks(self):
        for field,val in [('wid',7),('pid',151),('address',URL),('box',(1,2,3,4))]:
            with patch('desktop_check.tick'),patch('safari_window.safari_window',return_value=replace(RESULT,**{field:val})):
                with self.assertRaises(WindowChanged): check_window(Mock(),'example',RESULT)
    def test_static_image_never_passes(self):
        frame=NS(jpeg=encoded(Image.new('RGB',(500,280),'blue'),500)[0])
        self.assertEqual(player_motion([frame]*3),[0.,0.])
        stop=Mock()
        stop.wait.return_value=False
        with patch('video_route.wait_window'),patch('video_route.capture_window',return_value=frame),patch('video_route.ask') as ask:
            with self.assertRaisesRegex(RuntimeError,'motion'): playback(Mock(),'example',SELECTED,stop,Mock())
            ask.assert_not_called()
    def test_focus_loss_after_selection(self):
        stop=Mock()
        stop.wait.return_value=stop.is_set.return_value=False
        driver=Mock()
        driver.permissions.return_value=(True,False)
        with patch('safari_window.safari_window',return_value=RESULT),patch('video_route.wait_window',return_value=RESULT),patch('video_route.capture_window'),patch('video_route.ask',return_value=ANSWER),patch('video_route.check_window',side_effect=WindowChanged()),patch('video_route.open_video') as launch:
            with self.assertRaises(WindowChanged): select(driver,'example','play review',[SELECTED],stop,Mock())
            launch.assert_not_called()
    def test_cancel_before_launch(self):
        stop=threading.Event()
        stop.set()
        with patch('video_route.open_video') as launch:
            with self.assertRaisesRegex(RuntimeError,'Cancelled'): select(Mock(),'example','play review',[SELECTED],stop,Mock())
            launch.assert_not_called()
