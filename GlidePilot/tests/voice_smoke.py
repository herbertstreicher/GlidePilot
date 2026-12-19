"""Mac voices render into private WAVs. The microphone is never requested."""
from pathlib import Path
from unittest.mock import patch
if __name__=="__main__":
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import subprocess, tempfile, wave, time
import tkinter as tk
import numpy as np
import sounddevice
import AVFoundation
from app import Pilot
from speech import Microphone, Decoder
from providers import CHATGPT_ROUTE, DEMO_ROUTE
from core import Action

def run():
    decoder=Decoder()
    root=tk.Tk(className="GlidePilot")
    root.attributes("-alpha",0.0)
    p=Pilot(root)
    p.top.set(False)
    p.float_changed()
    v=p.speech
    def wait(fn):
        end=time.monotonic()+6
        while not fn():
            root.update()
            if time.monotonic()>end: raise AssertionError((p.status.get(),v.caption.get()))
            time.sleep(.01)
        root.update()
    def heard(phrase,rate=16000):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'test.wav'
            subprocess.run(['/usr/bin/say','-v','Samantha','-o',str(path),'--file-format=WAVE',
                            '--data-format=LEI16@'+str(rate),phrase],check=True,timeout=10)
            with wave.open(str(path)) as wav:
                samples=np.pad(np.frombuffer(wav.readframes(wav.getnframes()),'<i2').astype('float32')/32768,
                               (int(rate*.2),int(rate*1.7)))
        decoder.reset()
        n=int(rate*.08)
        for start in range(0,len(samples),n):
            event=decoder.feed(samples[start:start+n],rate)
            if event:
                v.receive(v.mic,*event,v.mic.revision)
                if event[0]=='final':
                    print("Local speech",phrase,"=>",event[1],flush=True)
                    return
        raise AssertionError("No endpoint for "+phrase)
    try:
        with patch("sounddevice.InputStream",side_effect=AssertionError("No mic allowed")),patch("app.messagebox.showerror",side_effect=AssertionError("Unexpected alert")):
            root.update()
            assert v.mic is None and not v.ready and v.button.winfo_ismapped()
            assert not v.replies.get()
            v.mic=Microphone()
            v.ready=True
            v.replies.set(False)
            v.help()
            root.update()
            assert v.guide.winfo_viewable()
            v.hide()
            heard("find my documents",48000)
            assert p.task.get("1.0","end").strip()=="find my documents"
            heard("start")
            wait(lambda:p.status.get()=="REVIEW")
            heard("no")
            assert p.status.get()=="QUESTION"
            heard("answer the second one")
            assert p.task.get("1.0","end").strip()=="the second one"
            heard("continue")
            wait(lambda:p.status.get()=="REVIEW")
            heard("yes")
            wait(lambda:p.status.get()=="DONE")
            print("Hands-free demo completed without a microphone or network.",flush=True)
            v.handle("start")
            wait(lambda:p.status.get()=="REVIEW")
            v.handle("pause")
            assert p.status.get()=="PAUSED"
            v.handle("resume")
            wait(lambda:p.status.get()=="REVIEW")
            heard("stop")
            assert p.status.get()=="STOPPED" and v.ready
            with patch.object(v,"apps",return_value=[(125,"Safari")]):
                heard("target Safari")
                assert p.target_pid==125 and p.route.get()==CHATGPT_ROUTE
                assert p.auto.get()
                with patch.object(p,"start") as launch:
                    v.handle("start")
                    launch.assert_called_once_with(voice_confirmed=True)
                    assert v.challenge is None
                p.auto.set(False)  # Explicit manual review workflow below.
                with patch.object(p,"start") as launch:
                    v.handle("start")
                    assert v.challenge
                    v.handle("yes")
                    launch.assert_not_called()
                    v.handle("start")
                    p.task.insert("end"," changed")
                    v.handle("share window")
                    launch.assert_not_called()
                    v.handle("start")
                    heard("share window")
                    launch.assert_called_once_with(voice_confirmed=True)
            p.active=True
            p.driver=object()
            p.set_pending(Action("type","Type text","routine",text="hi"))
            p.set_status("REVIEW")
            v.review()
            with patch.object(p,"approve") as approve:
                prev=v.mic.revision
                v.handle("yes")
                assert v.challenge
                approve.assert_not_called()
                v.receive(v.mic,"final","confirm "+v.challenge.color,prev)
                approve.assert_not_called()
                v.handle("confirm "+v.challenge.color)
                approve.assert_called_once()
                v.handle("confirm red")
                approve.assert_called_once()
            p.stop_now()
            v.handle("compact")
            root.update()
            assert p.compact
            v.handle("expand")
            root.update()
            assert v.button.winfo_ismapped()
            with patch("natural.run",return_value=("Safari","Opened YouTube in Safari")) as direct,patch.object(v,"apps",return_value=[(125,"Safari"),(126,"TextEdit")]),patch.object(p,"start") as launch:
                heard("Open up YouTube")
                assert direct.call_count==1 and direct.call_args.args[0].key=="youtube"
                assert v.challenge is None and p.target_name=="Safari"
                launch.assert_not_called()
                v.replies.set(True)
                with patch("voice_ui.subprocess.Popen") as speaker:
                    old=p.task.get("1.0","end")
                    v.handle("and")
                    v.handle("just talking")
                    v.handle("don't open YouTube")
                    assert old==p.task.get("1.0","end")
                    v.draft("some text")
                    speaker.assert_not_called()
                v.replies.set(False)
                v.handle("In Safari, enter green apple in the note and click preview.")
                assert v.challenge and v.challenge.purpose=="start" and p.target_pid==125
                launch.assert_not_called()
                v.handle("cancel")
                v.handle("what if it rains tomorrow")
                assert v.challenge is None
                v.handle("In Safari read the heading")
                assert v.challenge and p.target_pid==125
                stale=v.mic.revision
                v.handle("what is the notes saying textedit")
                v.receive(v.mic, "final", "share this window", stale)
                launch.assert_not_called()
                assert p.target_pid==126 and v.challenge and v.challenge.purpose=="start"
                v.handle("cancel")
                v.handle("read the page in safari and show it in textedit")
                assert not v.challenge and p.target_pid is None
                v.handle("share this window")
                launch.assert_not_called()
                heard("Open up TextEdit and write green apple")
                assert direct.call_count==2 and direct.call_args.args[0].text=="green apple"
                assert v.challenge is None
            from context_actions import Page,Video
            review=Video("Avengers: Doomsday - Movie Review","https://www.youtube.com/watch?v=7E26JaRkdxA")
            trailer=Video("Avengers: Doomsday - Official Trailer","https://www.youtube.com/watch?v=BBBBBBBBBBB")
            page=Page(125,2,"https://www.youtube.com/",(trailer,review))
            with patch("context_actions.safari_page",return_value=page),patch("context_actions.open_video") as opened,patch.object(p,"mac_driver",return_value=object()),patch.object(p,"start") as launch:
                heard("play the doomsday movie review")
                wait(lambda:v.media_stop is None)
                opened.assert_called_once_with(review.url)
                assert not v.challenge
                opened.reset_mock()
                v.handle("play a video")
                wait(lambda:v.media_stop is None)
                assert "Which video?" in v.caption.get()
                v.handle("even just doomstein movie")
                wait(lambda:v.media_stop is None)
                opened.assert_called_once_with(review.url)
                opened.reset_mock()
                p.target_name="Safari"
                p.target_pid=125
                p.frame=None
                p.goal="Play a video on YouTube"
                p.active=True
                p.answering=True
                p.set_status("QUESTION")
                p.approval_label.set("Which video would you like to play?")
                v.follow("answer",p.approval_label.get(),None)
                v.handle("even just doomstein movie")
                wait(lambda:v.media_stop is None)
                opened.assert_called_once_with(review.url)
                assert not p.active and not p.pending and not v.challenge
                launch.assert_not_called()
                print("Screen context matched both playback requests, without a search or click approval.",flush=True)
                opened.reset_mock()
                another=Video("Avengers Doomsday movie review - spoilers","https://www.youtube.com/watch?v=CCCCCCCCCCC")
                with patch("context_actions.safari_page",return_value=Page(125,2,page.url,(trailer,another,review))):
                    v.handle("play the doomsday movie review")
                    wait(lambda:v.media_stop is None)
                    opened.assert_not_called()
                    v.handle("the second one")
                    wait(lambda:v.media_stop is None)
                    opened.assert_called_once_with(review.url)
                p.auto.set(True)
                p.task.insert("end","Test navigation")
                v.handle("start")
                assert v.challenge is None
                launch.assert_called_once_with(voice_confirmed=True)
                launch.reset_mock()
                p.auto.set(False)
                v.handle("share window")
                launch.assert_not_called()
            heard("mute microphone")
            assert v.mic is None and not v.ready
            print("Voice controls, pause, stop, stale events, live share and action confirmation passed.",flush=True)
    finally:
        p.close()
if __name__=="__main__": run()
