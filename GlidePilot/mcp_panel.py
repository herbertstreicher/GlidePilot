"""Mac-only controls for a single, explicitly approved local MCP client."""
import queue
import tkinter as tk
from mcp_bridge import Bridge
from mcp_desktop import create
from pilot_ui import BG, MINT, LIGHT, MUTED, WARN, PAD, INNER, Button, label

MENU = 'MCP Server'


class AgentPanel:
    def __init__(self, panel, driver, *, auto=False):
        self.panel = panel
        self.driver = driver
        self.auto = auto
        self.bridge = self.new_bridge()
        self.review = None
        self.clip = None
        self.code = ''
        self.page = p = tk.Frame(panel.frame, bg=BG)
        self.menu = tk.Menu(panel.win, tearoff=False)
        session = tk.Menu(self.menu, tearoff=False)
        self.menu.add_cascade(label='Session', menu=session)
        session.add_command(label='Stop MCP Server', command=self.stop, accelerator='Escape')
        session.add_command(label='Show Controls', command=lambda:panel.restore_controls('menu'))
        label(p, 'MCP Server', 20, LIGHT, True).place(x=PAD, y=24)
        label(p, 'Mic muted  ·  Live off', 12, MINT).place(x=216, y=32)
        self.state = label(p, 'Waiting for an agent', 17, MINT, True, 'center')
        self.state.place(x=PAD, y=84, width=INNER, height=30)
        self.client = label(p, '', 14, LIGHT, align='center', wraplength=INNER)
        self.client.place(x=PAD, y=120, width=INNER, height=55)
        self.detail = label(p, 'Ask the agent to call desktop_connect. Compare its code here before granting control.',
                            14, LIGHT, align='center', wraplength=INNER-8)
        self.detail.place(x=PAD, y=180, width=INNER, height=110)
        self.warning = label(p, 'An approved agent can read all displays and control private apps. It may send screen data to its provider.',
                             13, WARN, align='center', wraplength=INNER)
        self.warning.place(x=PAD, y=293, width=INNER, height=80)
        self.allow = Button(p, 'Allow this agent', self.approve, height=46, style='start')
        self.record = Button(p, 'Start recording', lambda:self.answer(True), 170, 46, style='start')
        self.deny = Button(p, 'Decline', lambda:self.answer(False), 166, 46, style='secondary')
        self.stop_clip = Button(p, 'Stop recording', self.end_clip, height=46, style='secondary')
        self.disconnect = Button(p, 'Stop MCP Server', self.stop, height=46, style='stop')
        self.disconnect.place(x=PAD,y=441)
        label(p, 'Press Esc twice anywhere to stop', 12, MUTED, align='center').place(x=PAD,y=504,width=INNER)
        if auto:
            self.toggle = Button(p, 'MCP · Auto-approve until quit', self.stop, height=36, tail='switch')
            self.toggle.effect(on=True)
            self.toggle.place(x=PAD,y=58)
            self.state.place_configure(y=104)
            self.client.place_configure(y=138)
            self.detail.place_configure(y=193,height=96)
            self.waiting()

    def new_bridge(self):
        # Each reconnect gets independent cancellation, reviews and view IDs.
        self.messages = messages = queue.SimpleQueue()
        direct = self.panel.model_chat.get()
        def report(key, value):
            messages.put((key, value))
        return Bridge(lambda stop: create(self.driver, stop, report, direct), auto_approve=self.auto)

    def waiting(self):
        self.state.configure(text='Waiting for an agent')
        self.client.configure(text='Auto-approval is on')
        self.detail.configure(text='Any local app running as you can connect without a code. Disconnecting leaves MCP ready for the next agent.')

    def start(self):
        self.bridge.start()
        p = self.panel
        p.switch(self.page)
        p.win.configure(menu=self.menu)
        self.disconnect.focus_set()

    def approve(self):
        self.bridge.approve(self.code)
        self.allow.place_forget()
        self.disconnect.focus_set()

    def answer(self, yes):
        if self.review:
            self.review.answer(yes and not self.bridge.stop.is_set())
            self.review = None
        self.record.place_forget()
        self.deny.place_forget()

    def end_clip(self):
        if self.bridge.controller:
            self.bridge.controller.s.recording.stop_now()

    def stop(self):
        if self.auto:
            self.auto = False
            self.toggle.effect(on=False)
            self.panel.mcp_switch.effect(on=False)
        self.bridge.cancel()
        self.answer(False)
        self.state.configure(text='Stopping…')

    def dispose(self):
        self.page.destroy()
        self.menu.destroy()

    def poll(self):
        b = self.bridge
        if not b.thread.is_alive():
            if self.auto:
                self.answer(False)
                self.clip = None
                self.stop_clip.place_forget()
                try:
                    if all(self.driver.permissions()):
                        self.bridge = self.new_bridge()
                        self.bridge.start()
                        self.waiting()
                        return
                    b.note = 'MCP stopped. Check screen and control access.'
                except Exception:
                    b.note = 'MCP stopped. Could not reopen the server.'
            self.stop()
            p = self.panel
            p.win.configure(menu=p.menu)
            p.agent = None
            p.switch(p.home)
            p.notice_text(b.note)
            self.dispose()
            return
        if b.stop.is_set():
            return
        if b.code and not self.code:
            self.code = b.code
            self.state.configure(text='Check pairing code  '+b.code)
            self.client.configure(text='Reported name · '+b.label)
            self.detail.configure(text='Only allow a connection you requested. Compare the six digits with the code returned to your agent.')
            self.allow.place(x=PAD,y=382)
            self.panel.restore_controls('menu')
        if not b.approved.is_set():
            return
        if self.auto:
            self.client.configure(text='Auto-approved · '+b.label)
        while not self.messages.empty():
            key, value = self.messages.get()
            if key == 'recording':
                self.clip = value
            if key == 'local_review' and not value.done.is_set():
                self.review = value
                self.deny.place(x=PAD,y=382)
                self.record.place(x=PAD+180,y=382)
                self.deny.focus_set()
                self.panel.restore_controls('review',value.target.display[0])
        if self.review and self.review.done.is_set():
            self.answer(False)
        if self.review:
            w = self.review.target
            target = w.label if self.review.kind == 'record_display' else f'{w.name[:32]} · {w.ref}'
            self.state.configure(text='Confirm recording')
            self.detail.configure(text=f'Record {target}? Video only, including visible private information. Saved in Movies/GlidePilot.')
        else:
            self.state.configure(text='Recording video' if self.clip else 'Agent connected')
            if self.clip:
                self.stop_clip.place(x=PAD,y=382)
            else:
                self.stop_clip.place_forget()
            self.detail.configure(text=('Recording · '+self.clip+'\n' if self.clip else '')+
                                  ('Last request · '+b.last_tool if b.last_tool else 'Ready for desktop tools')+
                                  '\nAccess expires after 10 minutes idle.')
