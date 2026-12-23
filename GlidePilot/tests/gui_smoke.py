"""Run with a window server. All interactions stay inside the app's offline fixture."""
import tempfile
import sys
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Pilot
from providers import STUDIO_ROUTE, DEMO_ROUTE


def run():
    root = tk.Tk(className="GlidePilot")
    root.attributes("-alpha", 0.0)
    app = Pilot(root)
    app.top.set(False)
    app.float_changed()
    def wait(predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while not predicate():
            root.update()
            if time.monotonic() >= deadline:
                raise AssertionError((app.status.get(), app.approval_label.get(), app.check_note.get()))
            time.sleep(.015)
        root.update()

    try:
        for size in ("1100x720", "900x630"):
            root.geometry(size)
            root.update()
            for control in (app.approve_btn, app.reject_btn, app.proposal, app.settings_btn, app.run_btn):
                assert control.winfo_ismapped() and control.winfo_height() > 20, str(control)
        print("Default and minimum size controls visible")
        with patch("app.MacDesktop", side_effect=AssertionError("No native access in demo")), \
                patch("providers.exchange", side_effect=AssertionError("No network in demo")):
            app.run_btn.invoke()
            wait(lambda: app.status.get() == "REVIEW")
            assert app.pending.kind == "click" and app.demo.step == 1
            app.toggle_compact()
            root.update()
            assert app.compact_approve.winfo_ismapped()
            app.compact_approve.invoke()
            root.update()
            assert app.approve_btn.winfo_ismapped()
            app.reject_btn.invoke()
            assert app.status.get() == "QUESTION" and app.demo.step == 1
            app.redirect()
            wait(lambda: app.status.get() == "REVIEW")
            app.approve_btn.invoke()
            wait(lambda: app.status.get() == "DONE")
            assert app.demo.step == 2
            print("Offline demo passed review, compact, reject, redirect, approve and done")
            app.start()
            app.stop_now()
            assert app.status.get() == "STOPPED"
            app.limit.set(1)
            app.start()
            wait(lambda: app.status.get() == "LIMIT")
            print("Stop, restart and step budget passed")
        with patch("app.MacDesktop", side_effect=AssertionError("No desktop")), \
                patch("app.discover", return_value=["demo-vision"]):
            app.settings.attributes("-alpha",0.0)
            app.settings_btn.invoke()
            root.update()
            app.route.set(STUDIO_ROUTE)
            app.route_changed()
            app.list_btn.invoke()
            wait(lambda: app.model.get() == "demo-vision")
            assert app.check_btn.winfo_ismapped()
            token = app.check_id
            app.route.set(DEMO_ROUTE)
            app.route_changed()
            app.check_result(token, ["stale"])
            assert not app.model.get()
            app.close_settings()
            print("Model picker, discarded stale replies and settings close passed")
        from live_probe import Probe
        from stream_panel import StreamPanel
        assert Probe().picture().size==(960,540)
        import tempfile, diagnostics, conversation_recall
        with tempfile.TemporaryDirectory() as tmp, patch.object(diagnostics,'DIRECTORY',Path(tmp)), \
             patch('live_cost.ALERT_FILE',Path(tmp)/'alert'), patch('stream_panel.CHAT_SWITCH',Path(tmp)/'chat'), patch('conversation_recall.SWITCH',Path(tmp)/'search'),patch('task_memory.SWITCH',Path(tmp)/'remember'), patch('task_memory.FILE',Path(tmp)/'tasks.json'), patch('quick_decisions.DISABLED',Path(tmp)/'quick.txt'), patch('log_details.PREFERENCE',Path(tmp)/'detail.txt'), patch('reply_audio.PREFERENCE',Path(tmp)/'speech.txt'), patch('action_models.PREFERENCE',Path(tmp)/'model.txt'), patch.object(StreamPanel,"devices"), patch("stream_panel.timer_preference",return_value=5) as pref, patch("live_probe.run") as probe:
            app.open_stream()
            app.stream.win.attributes("-alpha",0.0)
            root.update()
            assert app.stream.stop is None and not app.stream.actions.get()
            panel=app.stream
            import quick_decisions
            if not quick_decisions.host.WINDOWS:
                import stream_panel,local_flags
                assert not panel.model_chat.get()
                for active in (True,False):
                    panel.session_menu.invoke(stream_panel.CHAT_MENU)
                    assert panel.model_chat.get()==active==local_flags.enabled(stream_panel.CHAT_SWITCH)
                print('Model chat switch and saved preference passed')
                assert panel.quick.get() and quick_decisions.enabled()
                panel.session_menu.invoke(quick_decisions.MENU)
                assert not panel.quick.get() and not quick_decisions.enabled()
                panel.session_menu.invoke(quick_decisions.MENU)
                assert panel.quick.get() and quick_decisions.enabled()
                print('Quick decisions switch and saved preference passed')
                with patch.object(app,'mac_driver',return_value=Mock(permissions=lambda:(True,True))), patch('mcp_wire.Path.home',return_value=Path(tmp)):
                    panel.session_menu.invoke('MCP Server')
                    root.update()
                    assert panel.agent and panel.agent.disconnect.winfo_ismapped()
                    panel.start(False)
                    assert panel.stop is None
                    panel.escape()
                    wait(lambda:panel.agent is None)
                    assert panel.page is panel.home
                print('Local MCP panel, sharing exclusion and Escape passed')
                import socket, mcp_wire
                with patch.object(app,'mac_driver',return_value=Mock(permissions=lambda:(True,True))), patch('mcp_wire.Path.home',return_value=Path(tmp)):
                    panel.preferences()
                    root.update()
                    assert panel.mcp_switch.winfo_ismapped() and not panel.mcp_switch.on
                    panel.mcp_switch.invoke()
                    root.update()
                    agent = panel.agent
                    assert agent.auto and agent.toggle.on and agent.toggle.winfo_ismapped()
                    assert agent.toggle.winfo_y()+agent.toggle.winfo_height() <= agent.state.winfo_y()
                    for i in range(2):
                        bridge = agent.bridge
                        with socket.socket(socket.AF_UNIX) as client:
                            client.settimeout(2)
                            client.connect(bridge.path)
                            client.sendall(mcp_wire.frame(dict(name='desktop_connect',arguments={},client='Fixture')))
                            assert b'Connected.' in client.recv(4096)
                            wait(lambda: 'Fixture' in agent.client['text'])
                            assert not agent.allow.winfo_ismapped() and not bridge.code
                            if i == 0:
                                client.sendall(mcp_wire.frame(dict(name='desktop_disconnect',arguments={})))
                                assert b'Disconnected.' in client.recv(4096)
                                wait(lambda: agent.bridge is not bridge)
                            else:
                                agent.toggle.invoke()
                                assert client.recv(1)==b''
                    wait(lambda:panel.agent is None)
                    assert not panel.mcp_switch.on and not Path(bridge.path).exists()
                    panel.preferences()
                    panel.mcp_switch.invoke()
                    panel.escape()
                    wait(lambda: panel.agent is None)
                    assert not panel.mcp_switch.on and not Path(bridge.path).exists()
                print('MCP auto-approval, reconnect, switch off and Escape passed')
            import reply_audio, log_details
            assert not panel.detailed.get() and not panel.log_badge['text']
            panel.session_menu.invoke('Detailed local logs')
            assert panel.log_badge['text'] and panel.detail_switch.on and log_details.enabled()
            assert panel.speech_switch.winfo_ismapped() and not panel.spoken.get()
            assert panel.speech_switch.winfo_y()+panel.speech_switch.winfo_height()<=panel.tools.winfo_y()
            panel.speech_switch.invoke()
            assert panel.spoken.get() and panel.speech_switch.on and reply_audio.enabled()
            assert panel.stop is None and not panel.actions.get()
            panel.session_menu.invoke('Spoken responses')
            assert not panel.spoken.get() and not panel.speech_switch.on and not reply_audio.enabled()
            with patch('stream_panel.displays',return_value={3:'External',1:'Built-in'}):
                panel.refresh_screens()
                assert panel.display.itemcget(panel.screen_label,'text')=='All 2 displays'
                assert panel.session_menu.entrycget('end','label')=='All 2 displays included'
                assert not hasattr(panel.display,'current')
            assert panel.win is root and not app.compact_panel.winfo_ismapped() and not app.body.winfo_ismapped()
            assert panel.home.winfo_ismapped() and not panel.settings.winfo_ismapped()
            panel.session_menu.invoke('Start Local Navigation')
            assert panel.stop is None and __import__('host').CONTROL in panel.notice
            panel.tools.invoke()
            assert panel.actions.get()
            if not quick_decisions.host.WINDOWS:
                assert 'with control' in panel.start_btn.text
                panel.tools.invoke()
                assert 'view only' in panel.start_btn.text and 'view only' in panel.session_menu.entrycget(0,'label')
                panel.tools.invoke()
                print('Sharing mode visible before starting passed')
                import codex_test
                with patch('tkinter.messagebox.askokcancel',return_value=False), patch('codex_test.wait_for_click') as check:
                    panel.session_menu.invoke(codex_test.MENU)
                    check.assert_not_called()
                    assert not panel.typing_cancel
                with patch('tkinter.messagebox.askokcancel',return_value=True), patch.object(app,'mac_driver'), \
                     patch('codex_test.wait_for_click',return_value='Verified test draft in Codex.') as check:
                    panel.session_menu.invoke(codex_test.MENU)
                    assert panel.page is panel.typing_page and not panel.stop
                    panel.start_sharing()
                    wait(lambda:panel.page is panel.home)
                    assert not panel.stop and 'Verified test' in panel.stats['text']
                    check.assert_called_once()
                with patch('tkinter.messagebox.askokcancel',return_value=True), patch.object(app,'mac_driver'), \
                     patch('codex_test.wait_for_click',side_effect=lambda d,c,l:c.wait(.5) and 'Cancelled') as check:
                    panel.session_menu.invoke(codex_test.MENU)
                    token=panel.typing_cancel
                    panel.escape()
                    assert token.is_set() and panel.page is panel.home and not panel.stop
                print('Offline unsent Codex test, explicit approval, cancellation and muted result passed')
            with patch.object(panel,'start') as launch:
                panel.session_menu.invoke('Start Local Navigation')
                launch.assert_called_once_with(False,local=True)
            panel.tools.invoke()
            panel.gear.invoke()
            root.update()
            assert panel.settings.winfo_ismapped() and not panel.home.winfo_ismapped()
            if not quick_decisions.host.WINDOWS:
                import task_memory
                panel.memory_button.invoke()
                root.update()
                assert panel.history.winfo_ismapped() and not panel.memory_switch.on
                assert panel.memory_switch.winfo_ismapped() and panel.clear_button.winfo_ismapped()
                panel.memory_switch.invoke()
                assert panel.memory_switch.on and task_memory.enabled()
                assert panel.memory_note.winfo_reqheight()<=panel.memory_note.winfo_height()
                assert panel.search_switch.winfo_ismapped() and not panel.search_switch.on
                panel.search_switch.invoke()
                assert panel.search_switch.on and local_flags.enabled(conversation_recall.SWITCH)
                panel.session_menu.invoke(conversation_recall.MENU)
                assert not panel.search_switch.on and not local_flags.enabled(conversation_recall.SWITCH)
                assert panel.privacy.winfo_reqwidth()<=350
                import project_memory as projects
                from contextlib import ExitStack
                with ExitStack() as stack:
                    for flag,name in [('SWITCH','projects.txt'),('PAUSED','paused.txt'),('FILE','memory/test.sqlite3')]:
                        stack.enter_context(patch.object(projects,flag,Path(tmp)/name))
                    panel.projects_button.invoke()
                    root.update()
                    page=panel.projects_page
                    assert page.frame.winfo_ismapped() and not page.enable.on
                    assert page.hint.winfo_reqheight()<=page.hint.winfo_height()
                    page.enable.invoke()
                    assert page.enable.on and local_flags.enabled(projects.SWITCH)
                    page.auto.invoke()
                    assert not page.auto.on and local_flags.enabled(projects.PAUSED)
                    page.auto.invoke()
                    with projects.database() as db:
                        projects.put(db,'Kite','open','sail','Check frame','model summary')
                    page.refresh()
                    assert 'Check frame' in page.detail.get('1.0','end')
                    with patch('tkinter.simpledialog.askstring',return_value='Review fabric'):
                        page.edit.invoke()
                    assert 'Review fabric' in page.detail.get('1.0','end')
                    with patch('tkinter.messagebox.askyesno',side_effect=[False,True]):
                        page.change('forget')
                        assert page.items
                        page.change('forget')
                        assert not page.items
                    panel.escape()
                    root.update()
                    assert panel.history.winfo_ismapped()
                    print('Project review, switches, editing, cancellation and forgetting passed')
                task_memory.History(Mock()).finish('Blocked','Sample task')
                panel.session_menu.invoke(task_memory.MENU)
                assert not panel.remember.get() and not task_memory.enabled() and task_memory.load()
                panel.session_menu.invoke('Review task memory')
                assert 'Sample task' in panel.memory_text.get('1.0','end')
                with patch('tkinter.messagebox.askyesno',side_effect=[False,True]):
                    panel.clear_button.invoke()
                    assert task_memory.load()
                    panel.clear_button.invoke()
                    assert not task_memory.FILE.exists()
                panel.escape()
                root.update()
                assert panel.page is panel.settings
                print('Memory review, independent switch, retention and clear confirmation passed')
            assert panel.detail_switch.winfo_ismapped()
            assert panel.logstate.winfo_reqheight()<=panel.logstate.winfo_height()
            assert panel.advanced.winfo_y()+panel.advanced.winfo_height()<=panel.settings.winfo_height()
            panel.detail_switch.invoke()
            assert not panel.detailed.get() and not log_details.enabled()
            panel.detail_switch.invoke()
            with tempfile.TemporaryDirectory() as tmp, patch('custom_instructions.PREFERENCES',Path(tmp)/'prefs.txt'):
                panel.personalize.invoke()
                root.update()
                assert panel.editor.winfo_ismapped()
                assert str(panel.session_menu.entrycget('Start Local Navigation','state'))=='disabled'
                field=panel.instructions
                field.insert('1.0','Use my library for books.')
                panel.save_button.invoke()
                assert panel.page is panel.settings
                panel.session_menu.invoke('Custom instructions')
                assert field.get('1.0','end-1c')=='Use my library for books.'
                field.insert('end','discard')
                panel.escape()
                panel.personalize.invoke()
                assert field.get('1.0','end-1c')=='Use my library for books.'
                field.delete('1.0','end')
                panel.save_button.invoke()
                assert not (Path(tmp)/'prefs.txt').exists()
                assert panel.page is panel.settings
            print('Custom instructions saved, reloaded, cancelled and cleared')
            assert panel.minutes.get()==5 and '5 min' in panel.billing['text']
            for minutes,amount in [(10,'$0.70'),(20,'$1.40'),(5,'$0.35'),(0,'$0.07/min')]:
                panel.limits[minutes].invoke()
                root.update()
                pref.assert_called_with(minutes)
                assert panel.minutes.get()==minutes and amount in panel.time_note['text']
                assert panel.billing.winfo_reqwidth()<=panel.billing.winfo_width()
                assert panel.time_note.winfo_reqwidth()<=panel.time_note.winfo_width()
                assert sum(b.style=='start' for b in panel.limits.values())==1
            panel.time_menu.invoke('20 min')
            assert panel.minutes.get()==20
            import action_models
            for model in action_models.MENU_CHOICES:
                panel.model_menu.invoke(action_models.LABELS[model])
                assert panel.backend.get()==action_models.selected()==model
                assert action_models.short_name(model) in panel.billing['text']
                if not quick_decisions.host.WINDOWS:assert panel.model_buttons[model].style=='start'
            panel.model_menu.invoke(action_models.LABELS[action_models.ASTRA])
            print('Saved intelligence choices and menu synchronization passed')
            panel.time_menu.invoke('No time limit')
            assert panel.minutes.get()==0
            panel.escape()
            root.update()
            assert panel.home.winfo_ismapped()
            if not quick_decisions.host.WINDOWS:
                assert tuple(panel.model_buttons)==action_models.MENU_CHOICES
                import live_cost,local_flags
                assert not panel.spend_alert.get()
                for expected in (True,False):
                    panel.session_menu.invoke(live_cost.ALERT_MENU)
                    assert panel.spend_alert.get()==local_flags.enabled(live_cost.ALERT_FILE)==expected
                assert panel.intelligence_label.winfo_reqwidth()<=panel.intelligence_label.winfo_width()
                for model,button in panel.model_buttons.items():
                    assert button.winfo_ismapped()
                    assert button.winfo_y()>=panel.stats.winfo_y()+panel.stats.winfo_height()
                    assert button.winfo_y()+button.winfo_height()<panel.mic.master.winfo_y()
                    button.invoke()
                    root.update()
                    assert panel.backend.get()==action_models.selected()==model
                    assert action_models.LABELS[model] in panel.billing['text']
                    assert panel.billing.winfo_reqwidth()<=panel.billing.winfo_width()
                    assert button.style=='start' and sum(b.style=='start' for b in panel.model_buttons.values())==1
                    assert panel.stop is None and not panel.actions.get()
                print('Muted panel Auto, Terra, Sol and Astra buttons, spending alert, layout and persistence passed')
            app.stream.key.delete(0,'end')
            app.stream.probe.invoke()
            assert 'no_key' in app.stream.log.path.read_text()
            probe.assert_not_called()
            app.stream.key.insert(0,"fixture")
            app.stream.probe.invoke()
            wait(lambda:app.stream.stop is None)
            probe.assert_called_once()
            assert not panel.elapsed
            data=app.stream.log.path.read_text()
            assert 'log.end' in data and 'fixture' not in data
            if sys.platform=='win32':
                with patch('os.startfile') as reveal:
                    app.stream.show_logs()
                    reveal.assert_called_once_with(Path(tmp))
            else:
                with patch('subprocess.Popen') as reveal:
                    app.stream.show_logs()
                    assert reveal.call_args.args[0][-1]==str(app.stream.log.path)
            print("Local diagnostics, masked key exclusion and log reveal passed")
            import threading
            with patch.object(panel,'start') as start:
                panel.session_menu.invoke(0)
                start.assert_called_once_with(False)
            print("Session menu and keyboard entry point passed")
            panel.stop=threading.Event()
            panel.testing=False
            panel.lock(True)
            root.update()
            assert panel.live_speech.winfo_ismapped()
            if not quick_decisions.host.WINDOWS:
                assert panel.session_menu.entrycget('Intelligence model','state')=='disabled'
                assert panel.session_menu.entrycget(codex_test.MENU,'state')=='disabled'
                panel.model_buttons[action_models.SOL].invoke()
                assert panel.backend.get()==action_models.ASTRA
                from window_recording import Review, DisplayTarget
                target=Mock(ref='@2',display=(3,False,()))
                target.name='Example'
                for kind,accepted in [('record',False),('draft',True),('record_display',False)]:
                    if kind=='record_display':target=DisplayTarget((3,False,(-1920,0,1920,1080)))
                    review=Review(kind,target)
                    panel.show_review(review)
                    root.update()
                    if kind=='record_display':
                        prompt=panel.review_label.cget('text')
                        assert 'External display 3' in prompt and 'entire display' in prompt
                    assert panel.review_box.winfo_ismapped() and panel.stop_btn.winfo_ismapped()
                    assert panel.review_label.winfo_reqheight()<=panel.review_label.winfo_height()
                    (panel.accept if accepted else panel.decline).invoke()
                    assert review.done.is_set() and review.accepted is accepted and panel.review is None
                panel.show_recording('Example')
                root.update()
                assert panel.stop_video.winfo_ismapped() and panel.recording_label.winfo_ismapped()
                assert panel.stop_video.winfo_y()+panel.stop_video.winfo_height()<panel.live_speech.winfo_y()
                panel.show_recording(None)
                print('Local draft and recording review, decline and visible stop passed')
                import panel_recovery as recovery
                displays=recovery.displays()
                window=recovery.controls()
                def visible(did):
                    x,y,w,h=recovery.bounds(window.frame())
                    left,bottom,width,height=dict(displays)[did]
                    return (window.isVisible() and not window.isMiniaturized() and window.alphaValue()==1
                            and window.isOnActiveSpace() and panel.stop_btn.winfo_ismapped()
                            and left<=x and bottom<=y and x+w<=left+width and y+h<=bottom+height)
                for did,(x,y,width,height) in displays:
                    if width<window.frame().size.width or height<window.frame().size.height:continue
                    window.setFrameOrigin_((x+30,y+30))
                    root.update()
                    root.attributes('-alpha',0.0)
                    window.orderOut_(None)
                    result=f'Verified test on display {did}'
                    panel.events.put(('recording',None))
                    panel.events.put(('clip_result',result))
                    wait(lambda:panel.clip_result==result and visible(did),2)
                    assert not panel.stop_video.winfo_ismapped()
                    print('Recording recovery passed on display',did)
                for trigger in (lambda:root.tk.call('::tk::mac::ReopenApplication'),
                                lambda:panel.session_menu.invoke('Show Controls')):
                    root.withdraw()
                    root.update()
                    assert not window.isVisible()
                    trigger()
                    wait(lambda:any(visible(did) for did,_ in displays),2)
                    assert not panel.stop.is_set()
                print('Dock reopen handler and Session menu recovered withdrawn controls')
                import demo_panel
                if any(name.startswith('Built-in') for name in stream_panel.displays().values()):
                    import AppKit as A
                    import visual_loop
                    panel.session_menu.invoke(demo_panel.MENU)
                    root.update()
                    assert panel.demo and panel.demo_on.get()
                    hud=panel.demo.window
                    assert hud.ignoresMouseEvents() and not hud.isKeyWindow()
                    assert hud.collectionBehavior() & A.NSWindowCollectionBehaviorCanJoinAllSpaces
                    assert hud.collectionBehavior() & A.NSWindowCollectionBehaviorCanJoinAllApplications
                    assert hud.level()>A.NSFloatingWindowLevel and not hud.hidesOnDeactivate()
                    assert int(hud.screen().deviceDescription()['NSScreenNumber'])==panel.demo.did
                    hud.orderOut_(None)
                    panel.update_demo(True)
                    root.update()
                    assert hud.isVisible() and not hud.isKeyWindow()
                    panel.demo_corner.set('Bottom left')
                    panel.move_demo()
                    assert tuple(hud.frame().origin)==panel.demo.origin(hud.screen())
                    panel.show_recording('Entire display')
                    panel.update_demo(True)
                    assert 'REC' in panel.demo.badge.stringValue()
                    layer=panel.demo.publish()
                    tile,x,y,width,height=layer.snapshot
                    assert tile.size==(332,154) and tile.getpixel((60,40))[3]==255
                    assert tile.getpixel((0,0))[3]==0 and 0<=x<width and 0<=y<height
                    assert any(r>180 and g<180 for r,g,b,a in tile.crop((205,8,320,35)).getdata())
                    panel.show_recording(None)
                    panel.session_menu.invoke(demo_panel.MENU)
                    assert panel.demo is None and visual_loop.passive_panel is None
                    assert layer.snapshot is None
                    print('Demo on built-in display, all Spaces, click-through, corner, recording and recovery passed')
                panel.clip_result=''
                root.attributes('-alpha',0.0)
            assert panel.live_log_badge['text']
            panel.session_menu.invoke('Detailed local logs')
            assert not panel.live_log_badge['text'] and not panel.stop.is_set()
            panel.session_menu.invoke('Detailed local logs')
            assert panel.live_log_badge['text'] and not panel.stop.is_set()
            print('Detailed log switches, active indicator and private settings passed')
            assert panel.live_speech.winfo_y()+panel.live_speech.winfo_height()<=panel.stop_btn.winfo_y()
            panel.source=Mock()
            panel.source.speaker.request=None
            from live_desktop import Mic
            panel.source.mic=Mic(None,Mock(),panel.stop)
            assert panel.mute_btn.winfo_ismapped() and panel.mute_btn.text=='Mute mic'
            assert panel.mute_btn.winfo_x()+panel.mute_btn.winfo_width()<panel.stop_btn.winfo_x()
            panel.mute_btn.invoke()
            panel.events.put(('status','Streaming'))
            wait(lambda:panel.state['text']=='Sharing')
            assert panel.mute_badge.winfo_ismapped() and not panel.level.winfo_ismapped()
            assert panel.mute_btn.text=='Unmute mic' and panel.source.mic.muted
            assert not panel.stop.is_set()
            panel.source.speaker.enable.assert_not_called()
            panel.live_speech.invoke()
            panel.source.speaker.enable.assert_called_once_with(True)
            assert panel.source.mic.muted
            panel.session_menu.invoke('Unmute microphone')
            root.update()
            assert panel.mute_btn.text=='Mute mic' and not panel.source.mic.muted
            assert panel.state['text']=='Listening'
            assert not panel.mute_badge.winfo_ismapped() and panel.level.winfo_ismapped()
            print('Temporary mic mute, live status, independent output and menu unmute passed')
            assert panel.live_speech.on and panel.speech_switch.on and not panel.stop.is_set()
            panel.events.put(('speaker_error',None))
            panel.events.put(('output','Still captioning'))
            wait(lambda:panel.answer['text']=='Still captioning')
            assert not panel.live_speech.on and not panel.stop.is_set()
            panel.session_menu.invoke('Spoken responses')
            assert panel.live_speech.on and reply_audio.enabled()
            panel.mute_btn.invoke()
            assert panel.source.mic.muted
            panel.source=None
            print('Independent spoken responses, captions, retry and live menu passed')
            assert panel.elapsed and 'No time limit' in panel.details['text']
            assert str(panel.session_menu.entrycget('Session length','state'))=='disabled'
            panel.events.put(('stats',({'video_seconds':3671},3671)))
            panel.events.put(('action','Delivered input'))
            wait(lambda:panel.action['text']=='Delivered input')
            assert panel.clock['text']=='1:01:11 elapsed'
            assert panel.cost['text']=='≈$4.28'
            assert panel.cost.winfo_reqwidth()<=panel.cost.winfo_width()
            assert panel.clock.winfo_reqwidth()<=panel.clock.winfo_width()
            if not quick_decisions.host.WINDOWS:
                assert panel.session_menu.entrycget(live_cost.ALERT_MENU,'state')=='disabled'
                panel.live_detail='Live control · No time limit'
                panel.events.put(('route','Auto · Astra'))
                for alert,needle in ((False,'Partial'),(True,'$2 alert')):
                    panel.events.put(('stats',(dict(estimate='≈$5.27',partial=True,alert=alert),3671)))
                    wait(lambda:needle in panel.fees['text'])
                    assert panel.cost['text']=='≈$5.27' and not panel.stop.is_set()
                    assert panel.fees.winfo_reqwidth()<=panel.fees.winfo_width()
                    assert panel.details.winfo_reqwidth()<=panel.details.winfo_width()
                    assert 'Auto · Astra' in panel.details['text']
                print('Live model, partial estimate and nonblocking cost alert passed')
            print('Time presets, menu, estimated video cost and bounded probe passed')
            assert panel.stop_btn.winfo_ismapped() and not hasattr(panel,'review_row')
            assert panel.stop_btn.winfo_y()+panel.stop_btn.winfo_height()<=panel.live.winfo_height()
            panel.escape()
            assert panel.stop.is_set()
            panel.events.put(('done',None))
            wait(lambda:panel.stop is None)
            for minutes in (5,10,20):
                panel.set_limit(minutes)
                panel.stop=threading.Event()
                panel.local=minutes==10
                panel.lock(True)
                assert not panel.elapsed and panel.session_limit==minutes*60
                panel.events.put(('stats',({'video_seconds':30},minutes*60-30)))
                wait(lambda:panel.clock['text'].endswith('left'))
                assert bool(panel.live_speech.winfo_ismapped()) != panel.local
                assert panel.mute_btn.winfo_ismapped() and panel.mute_btn.text=='Mute mic'
                assert not panel.mute_badge.winfo_ismapped()
                assert panel.cost['text']==('$0.00' if panel.local else '≈$0.04')
                assert panel.details.winfo_reqwidth()<=panel.details.winfo_width()
                assert panel.fees.winfo_reqwidth()<=panel.fees.winfo_width()
                panel.end()
                panel.events.put(('done',None))
                wait(lambda:panel.stop is None)
            panel.previous()
            root.update()
            assert app.stream is None and app.compact_panel.winfo_ismapped()
            app.open_stream()
            root.update()
            assert app.stream.win is root and not app.compact_panel.winfo_ismapped()
            assert app.stream.detail_switch.on and app.stream.log_badge['text']
            assert app.stream.speech_switch.on and app.stream.stop is None
            app.stream.close()
            print("Single-window navigation, direct actions and emergency stop passed")
            print("Stream UI, offline probe and muted default passed")
    finally:
        app.close()


if __name__ == "__main__":
    run()
