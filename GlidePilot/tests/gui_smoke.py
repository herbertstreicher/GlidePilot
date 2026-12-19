"""Run with a window server. All interactions stay inside the app's offline fixture."""
import sys
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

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
        import tempfile, diagnostics
        with tempfile.TemporaryDirectory() as tmp, patch.object(diagnostics,'DIRECTORY',Path(tmp)), \
             patch.object(StreamPanel,"devices"), patch("stream_panel.timer_preference",return_value=False) as pref, patch("live_probe.run") as probe:
            app.open_stream()
            app.stream.win.attributes("-alpha",0.0)
            root.update()
            assert app.stream.stop is None and not app.stream.actions.get()
            panel=app.stream
            with patch('stream_panel.displays',return_value={3:'External',1:'Built-in'}):
                panel.refresh_screens()
                assert panel.display.itemcget(panel.screen_label,'text')=='All 2 displays'
                assert panel.session_menu.entrycget('end','label')=='All 2 displays included'
                assert not hasattr(panel.display,'current')
            assert panel.win is root and not app.compact_panel.winfo_ismapped() and not app.body.winfo_ismapped()
            assert panel.home.winfo_ismapped() and not panel.settings.winfo_ismapped()
            panel.session_menu.invoke('Start Local Navigation')
            assert panel.stop is None and 'Control my Mac' in panel.notice
            panel.tools.invoke()
            assert panel.actions.get()
            with patch.object(panel,'start') as launch:
                panel.session_menu.invoke('Start Local Navigation')
                launch.assert_called_once_with(False,local=True)
            panel.tools.invoke()
            panel.gear.invoke()
            root.update()
            assert panel.settings.winfo_ismapped() and not panel.home.winfo_ismapped()
            assert not panel.no_limit.on and '5 min' in panel.billing['text']
            panel.no_limit.invoke()
            pref.assert_called_with(True)
            assert panel.unlimited.get() and 'No time limit' in panel.billing['text']
            panel.session_menu.invoke('No time limit')
            pref.assert_called_with(False)
            assert not panel.no_limit.on
            panel.no_limit.invoke()
            panel.escape()
            root.update()
            assert panel.home.winfo_ismapped()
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
            assert panel.elapsed and 'No time limit' in panel.details['text']
            assert str(panel.session_menu.entrycget('No time limit','state'))=='disabled'
            panel.events.put(('stats',({},3671)))
            panel.events.put(('action','Delivered input'))
            wait(lambda:panel.action['text']=='Delivered input')
            assert panel.clock['text']=='1:01:11 elapsed'
            print('No time limit switch, menu, elapsed clock and bounded probe passed')
            assert panel.stop_btn.winfo_ismapped() and not hasattr(panel,'review_row')
            assert panel.stop_btn.winfo_y()+panel.stop_btn.winfo_height()<=panel.live.winfo_height()
            panel.escape()
            assert panel.stop.is_set()
            panel.events.put(('done',None))
            wait(lambda:panel.stop is None)
            panel.previous()
            root.update()
            assert app.stream is None and app.compact_panel.winfo_ismapped()
            app.open_stream()
            root.update()
            assert app.stream.win is root and not app.compact_panel.winfo_ismapped()
            app.stream.close()
            print("Single-window navigation, direct actions and emergency stop passed")
            print("Stream UI, offline probe and muted default passed")
    finally:
        app.close()


if __name__ == "__main__":
    run()
