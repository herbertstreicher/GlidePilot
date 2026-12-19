import io, json, threading, unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
from core import parse_action, approval_required, build_prompt, action_position
from providers import ProviderConfig, generate, DEMO_ROUTE, checked_base, Cancelled, CLI_ROUTE, claude_subscription
from desktop import Frame, DemoDesktop, diff, encoded

def action(kind="click",risk="routine",reason="Select search",**kwargs):
    return parse_action(json.dumps({"kind":kind,"reason":reason,"risk":risk,**kwargs}))

class ProtocolTests(unittest.TestCase):
    def test_valid_click(self):
        a=action(x=950,y=250)
        self.assertEqual(action_position(a,(0,0,1440,900)),(1368.,225.))
    def test_boundary_clamp(self):
        self.assertEqual(action_position(action(x=1000,y=1000),(10,20,1440,900)),(1449,919))
    def test_reject_out_of_range(self):
        for value in [-1,1001,True,4.0,"300"]:
            with self.subTest(value=value),self.assertRaises(ValueError):action(x=value,y=100)
    def test_deny_unknown(self):
        with self.assertRaises(ValueError):action("shell",text="rm -rf /")
    def test_extra_fields(self):
        with self.assertRaises(ValueError):action(x=1,y=2,command="evil")
    def test_unknown_key(self):
        with self.assertRaises(ValueError):action("key",key="cmd+sudo")
    def test_normalized_key(self):
        self.assertEqual(action("key",key="CMD+A").key,"cmd+a")
    def test_type_control(self):
        for text in ["foo\nbar","abc\txyz","abc\x00"]:
            with self.assertRaises(ValueError):action("type",text=text)
    def test_duplicate(self):
        with self.assertRaises(ValueError):parse_action('{"kind":"done","kind":"ask","risk":"routine","reason":"a","text":"x"}')
    def test_scroll_bounds(self):
        for delta in [0,7,-7,True]:
            with self.assertRaises(ValueError):action("scroll",x=4,y=5,delta=delta)
    def test_object_only(self):
        with self.assertRaises(ValueError):parse_action('first {"kind":"observe","reason":"x","risk":"routine"} then')
    def test_review(self):
        click=action(x=40,y=50)
        self.assertTrue(approval_required(click,False,"Find document"))
        self.assertFalse(approval_required(click,True,"Find document"))
    def test_continuous_safety(self):
        self.assertTrue(approval_required(action(x=40,y=50,risk="confirm"),True,"Find document"))
        self.assertTrue(approval_required(action(x=40,y=50,reason="Click Send"),True,"Compose email"))
        self.assertTrue(approval_required(action(x=40,y=50),True,"Buy a book"))
        self.assertTrue(approval_required(action("type",text="hello"),True,"Edit document"))
        self.assertTrue(approval_required(action("key",key="enter"),True,"Edit document"))
        self.assertTrue(approval_required(action("double_click",x=2,y=4),True,"Open app"))
    def test_no_entered_text_in_history(self):
        self.assertNotIn("my entered string",action("type",text="my entered string").history())
    def test_prompt(self):
        p=build_prompt("task",["past"],(800,600),"new")
        self.assertIn("800 x 600",p);self.assertIn("new",p);self.assertIn("past",p)

class ProviderTests(unittest.TestCase):
    def test_endpoint(self):
        self.assertEqual(checked_base("http://127.0.0.1:1234/v1/"),"http://127.0.0.1:1234/v1")
        self.assertEqual(checked_base("https://example.com/v1"),"https://example.com/v1")
        for bad in ["http://example.com","http://localhost.evil.com","https://user:pass@example.com","ftp://localhost","https://example.com?q=key"]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):checked_base(bad)
    def test_demo(self):
        e=threading.Event(); cfg=ProviderConfig(DEMO_ROUTE)
        for i,kind in enumerate(["point","click","done"]):
            self.assertEqual(parse_action(generate(cfg,"task",b"",e,i)).kind,kind)
    def test_cancelled(self):
        e=threading.Event();e.set()
        with self.assertRaises(Cancelled):generate(ProviderConfig(DEMO_ROUTE),"task",b"",e)
    def test_anthropic_payload(self):
        with patch("providers.post_json",return_value={"content":[{"type":"text","text":'{"kind":"done"}'}]}) as post:
            cfg=ProviderConfig("Anthropic API","model","https://api.anthropic.com/v1","secret")
            generate(cfg,"task",b"abc",threading.Event())
            url,payload,headers,_=post.call_args.args
            self.assertEqual(url,"https://api.anthropic.com/v1/messages")
            self.assertEqual(headers["x-api-key"],"secret")
            self.assertEqual(payload["messages"][0]["content"][0]["source"]["data"],"YWJj")
    def test_compatible_payload(self):
        with patch("providers.post_json",return_value={"choices":[{"message":{"content":"result"}}]}) as post:
            cfg=ProviderConfig("LM Studio / Ollama / OpenAI-compatible","vision","http://127.0.0.1:1234/v1")
            self.assertEqual(generate(cfg,"task",b"abc",threading.Event()),"result")
            self.assertEqual(post.call_args.args[1]["model"],"vision")
            self.assertIn("YWJj",post.call_args.args[1]["messages"][1]["content"][1]["image_url"]["url"])
    def test_gemini_payload(self):
        with patch("providers.post_json",return_value={"candidates":[{"content":{"parts":[{"text":"result"}]}}]}) as post:
            self.assertEqual(generate(ProviderConfig("Google Gemini API","models/demo","https://generativelanguage.googleapis.com/v1beta","k"),"task",b"abc",threading.Event()),"result")
            self.assertIn("/models/demo:generateContent",post.call_args.args[0])
            self.assertEqual(post.call_args.args[2],{"x-goog-api-key":"k"})

class DesktopTests(unittest.TestCase):
    def test_frame(self):
        d=DemoDesktop();f=d.capture(1024,threading.Event())
        self.assertEqual(f.size,(1024,640))
        self.assertEqual(Image.open(io.BytesIO(f.jpeg)).format,"JPEG")
    def test_stale_local_target(self):
        im=Image.new("RGB",(800,600),"white"); v,size=encoded(im,1000)
        f=Frame(v,size,(0,0,800,600),1,"app")
        im2=im.copy();draw=ImageDraw.Draw(im2);draw.rectangle((370,270,430,330),fill="black")
        v2,_=encoded(im2,1000);f2=Frame(v2,size,f.bounds,1,"app")
        self.assertFalse(diff(f,f2,action(x=500,y=500)))
        self.assertTrue(diff(f,f,action(x=500,y=500)))
    def test_target_pid_changed(self):
        im=Image.new("RGB",(800,600),"white");v,size=encoded(im,1000)
        self.assertFalse(diff(Frame(v,size,(0,0,800,600),1,"a"),Frame(v,size,(0,0,800,600),2,"b"),action(x=500,y=500)))

if __name__=="__main__":unittest.main()
