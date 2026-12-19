import threading
import unittest
from unittest.mock import Mock
from dataclasses import replace
from types import SimpleNamespace as NS
import context_actions as c
from core import build_prompt

REVIEW=c.Video('Avengers: Doomsday - Movie Review','https://www.youtube.com/watch?v=7E26JaRkdxA')
TRAILER=c.Video('Avengers: Doomsday Official Trailer','https://www.youtube.com/watch?v=AAAAAAAAAAA')
OTHER=c.Video('Mac settings tutorial','https://www.youtube.com/watch?v=BBBBBBBBBBB')
PAGE=c.Page(101,13,'https://www.youtube.com/',(OTHER,TRAILER,REVIEW))

class Context(unittest.TestCase):
    def setUp(self):
        self.stop=threading.Event()
        self.open=Mock()
    def resolve(self,phrase,page=PAGE,answer=False):
        return c.resolve(c.intent(phrase,answer),lambda:page,self.open,self.stop)
    def test_direct(self):
        self.resolve('could you play the doomsday movie review please')
        self.open.assert_called_once_with(REVIEW.url)
    def test_misheard(self):
        self.assertIsNone(c.intent('even just doomstein movie'))
        self.resolve('even just doomstein movie',answer=True)
        self.open.assert_called_once_with(REVIEW.url)
    def test_ordinal(self):
        self.resolve('play the second one')
        self.open.assert_called_once_with(TRAILER.url)
    def test_clarify(self):
        self.assertTrue(self.resolve('play a video').startswith('Which video?'))
        self.open.assert_not_called()
    def test_tie(self):
        also=c.Video('Avengers Doomsday Movie Review with spoilers',OTHER.url)
        self.assertIn('Which video?',self.resolve('play the doomsday movie review',replace(PAGE,videos=(also,REVIEW))))
        self.open.assert_not_called()
    def test_context_only(self):
        self.resolve('play a blue sky review',None)
        self.resolve('the weather is beautiful',answer=True)
        self.open.assert_not_called()
    def test_changes(self):
        for page in (None,replace(PAGE,pid=302),replace(PAGE,window=14),replace(PAGE,url=PAGE.url+'foo'),replace(PAGE,videos=(OTHER,))):
            with self.assertRaises(c.StalePage):
                c.resolve(c.intent('play the movie review'),Mock(side_effect=[PAGE,page]),self.open,self.stop)
        self.open.assert_not_called()
    def test_invalid(self):
        for text in ("play and then send","don't play the review","never play my video","play the video and click ok","search my documents","find my documents","search for emails in TextEdit","play https://example.com","play the video and buy a ticket"):
            self.assertIsNone(c.intent(text),text)
    def test_untrusted_urls(self):
        for url in ('https://youtube.com.evil/watch?v=7E26JaRkdxA','https://youtube.com@other.org/watch?v=7E26JaRkdxA','https://youtube.com/watch?v=1234','file:///tmp/file','https://youtube.com/watch?v=7E26JaRkdxA&v=AAAAAAAAAAA'):
            self.assertIsNone(c.watch_url(url))
        self.assertEqual(c.watch_url(REVIEW.url+'&list=garbage'),REVIEW.url)
    def test_fallback_search(self):
        query="doomsday movie review"
        present=replace(PAGE,videos=(TRAILER,))
        results=replace(PAGE,url=c.search_url(query))
        c.resolve(c.intent('play '+query),Mock(side_effect=[present,present,present,results,results]),self.open,self.stop)
        self.assertEqual([call.args[0] for call in self.open.call_args_list],[c.search_url(query),REVIEW.url])
    def test_cancel(self):
        def read():
            self.stop.set()
            return PAGE
        c.resolve(c.intent('play the movie review'),read,self.open,self.stop)
        self.open.assert_not_called()
    def test_prompt(self):
        s=build_prompt('play a video',['Which video?'],(1200,780),'the second one','Safari')
        for t in ('Which video?','the second one','Safari','play a video'): self.assertIn(t,s)

    def test_safari_accessibility(self):
        def node(role,box=(0,0,900,800),**attrs):
            x,y,w,h=box
            return dict(AXRole=role,AXPosition=NS(x=x,y=y),AXSize=NS(width=w,height=h),**attrs)
        def link(video,y):
            return node('AXLink',(40,y,150,50),AXURL=video.url,AXDescription=video.title)
        web=node('AXWebArea',AXChildren=[link(OTHER,1200),link(REVIEW,450),link(TRAILER,200)],AXURL=PAGE.url)
        win=node('AXWindow',AXChildren=[node('AXTabGroup',AXChildren=[web])],AXDocument=PAGE.url)
        ax=NS(AXUIElementCreateApplication=lambda pid:dict(AXFocusedWindow=win),
              AXUIElementCopyAttributeValue=lambda el,key,_:(0,el.get(key)),
              AXValueGetValue=lambda v,*args:(True,v),kAXValueCGPointType=1,kAXValueCGSizeType=2)
        d=NS(own_pid=11,ax=ax,foreground=lambda:(101,'Safari'),input_allowed=lambda pid:True,
             front_window=lambda pid:(13,(0,0,900,800)),separate_spaces=True,
             displays=lambda:((1,True,(0,0,1920,1080)),),
             running=NS(runningApplicationWithProcessIdentifier_=lambda pid:NS(bundleIdentifier=lambda:'com.apple.Safari')))
        self.assertEqual(c.safari_page(d,self.stop),replace(PAGE,videos=(TRAILER,REVIEW)))
        win['AXDocument']='https://example.org'
        self.assertIsNone(c.safari_page(d,self.stop))
