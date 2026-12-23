"""Local event journal. Fixed metadata by default, opt-in text for interactive sessions."""
import datetime, json, os, re, secrets, stat, sys, threading, time
from pathlib import Path
import log_details

from app_version import VERSION, MAC_BUILD, WINDOWS_BUILD
from host import WINDOWS, LOGS as DIRECTORY

def owned(st):
    return not (getattr(st,'st_file_attributes',0) & 0x400) if WINDOWS else st.st_uid==os.getuid()

LIMIT=2*1024*1024
KEEP=40
SOURCES={'visual_loop','file_service','drag_control','accessible_controls','display_capture','display_map','window_index','workspace_control','calculator_math','direct_actions','calculator_input','app','diagnostics','desktop','voice_ui','live_api','live_desktop','live_probe',
         'live_session','mac_actions','stream_panel','speech','providers','core',
         'natural','safari_window','context_actions','chatgpt_cli','video_route'}
EVENTS=set('''delegation.stale speech.interrupt file.index file.results file.error drag.route drag.release focus.retry intent.match intent.commit search.submitted controls.scan controls.change input.target window.settle speech.continued windows.scan windows.error window.attempt window.result keyboard.route action.view action.replan calculator.parse calculator.result calculator.read_error action.reused action.out_of_scope calculator.duplicate action.check action.exception action.plan action.result api.accepted api.connect api.error
api.event_error app.exception async.error backend.interrupted backend.non_action
backend.response capture.error channel.closed channel.send_failed delegation.created
devices.error devices.ready devices.selected display.gap display.ready driver.error
input.sending input.sent local.mic_error log.end log.start logs.open_error media.end
media.error media.stats mic.closed mic.open mic.retry mic.stalled mic.stats peer.end peer.start
peer.state permission.mic preflight.blocked reply.started review.request review.result
session.closed session.ending session.error session.ready session.stop session.timeout
speech.delta speech.stop speech.summary target.matched target.rejected task.exception
task.finish task.state thread.exception tool.cancelled tool.duplicate tool.exception
tool.received tool.returned tool.unsupported transcript.start ui.exception'''.split())
TAGS=set('''mac_files file_find file_list file_info file_reveal file_open file_copy file_move file_rename file_create_folder file_trash stale missing denied conflict bad_ref bad_path not_folder not_app invalid_target trash_failed io_error open_failed mac_drag drag move_window wrong_window open_url end_sharing finish_task ack mute stop status search_field inspect_controls activate_control site focus_window close_window minimize_window zoom_window terminal window_ref verified ambiguous_window dialog unsupported_control unverified raise_window single shortcut global observed replan reveal_app observe app_mismatch dock frontmost menubar already_done spoken_math model_math unsupported_math missing_type_intent
text_mismatch protected_app shortcut_mismatch return_mismatch outside_request in_progress app stream probe starting running finished stopped failed cancelled incomplete
connecting connected new checking disconnected closed completed unknown error ready
desktop mac_control youtube search play textedit note safari open_app click double_click
right_click scroll point type key other calculator finder microphone display audio video
approved declined expired interrupted backend api session response input output
session_expired request_expired speech_changed no_speech turn_expired stop_requested
speech_expired duplicate_step step_limit malformed invalid_action unauthorized
wrong_app wrong_display no_display clipped covered changed_window unavailable no_window
changed_focus changed_pixels stale_frame wrong_label outside_window secure_field
ambiguous_app app_not_found activation_unverified app_active requested delivered
target_unverified review_declined permission_denied no_key no_device user timeout
audio_stopped video_stopped channel_closed transport_failed remote_closed no_start
api_error invalid_event peer audio_output missing_audio missing_video rejected
invalid_api_key insufficient_quota rate_limit_exceeded invalid_request_error
server_error model_not_found invalid_value permission_denied unsupported_value
http network view_only simulated ok blocked empty cancelled_by_speech
action_interrupt response_failed response_cancelled response_incomplete
limit numeric api_timeout session_rejected planning acting review question paused done observing capturing thinking'''.split())
COUNTERS=set('''approximate destination_id web_areas headings fields matched_labels missed_hits partial speech replied control test display_id mic_index inputs displays rate width height audio video
received silent overflows dropped underflows packets generation original age_ms elapsed_ms
pending new_turn chars actions step seq left count status line active ready closed
attempt delivered input_chars output_chars speech_changes tool_calls errors blocked
reviews approved cancelled duplicate last_input_ms duration_ms delay_ms no_tools
response_items response_calls had_speech active_turn has_key attempted remaining_ms
source_ready matched listening'''.split())
COUNTERS.update({'detail','size_bytes'})
TAGS.update({'visual','magnify','task_blocked','stop_task','file_wait_download','download_pending','download_missing'})
COUNTERS.add('audio_code')
EVENTS.update({'model.selected','speaker.error','speaker.open','speaker.closed','speaker.setting','log.detail'})
EVENTS.update(log_details.FIELDS)
COUNTERS.update({'detailed','enabled','first_ms'})
TAGS.update({'progress','result','speaker_error','status','assistant','error'})
SOURCES.update({'reply_audio','visual_entry','mac_keys'})
TAGS.update({'middle_click','visual_type'})
TAGS.update({'astra','terra','sol','luna','custom'})
SOURCES.update({'keyboard_sequence','navigation','local_navigation'})
EVENTS.update({'keyboard.sequence','sequence.step','initial.view','controls.enable'})
SOURCES.update({'action_sequence','chat_route'})
TAGS.update({'chat_prepare','chat_check','chat_draft','chat_send','session_log','retry_limit','chat','delivery_unknown'})
TAGS.add('sequence')
EVENTS.update({'decisions.received','decisions.route','decisions.fallback','decisions.enabled'})
TAGS.update({'fields','buttons','refresh','local_logs','latest_reply','plan'})
SOURCES.update({'quick_decisions','chat_editor'})
from chat_editor import REASONS as EDITOR_REASONS
TAGS.update(EDITOR_REASONS)
EVENTS.update({'chat.editor','recording.state','decisions.ignored'})
TAGS.update({'placeholder','empty','content','unknown_value','record_window','stop_recording','recording_status',
             'recording','saved','discarded','starting','denied','expired','stale','low_confidence','invalid_event','superseded'})
SOURCES.update({'window_recording','panel_recovery','codex_test'})
EVENTS.update({'chat.field','chat.refocus','chat.test'})
TAGS.update({'AXTextField','AXTextArea','AXGroup','AXWebArea','AXUnknown','AXLayoutArea','codex_test'})
COUNTERS.update({'named','pointed','clicked','lower','sized'})
EVENTS.update({'panel.restore','review.result'})
TAGS.update({'clip_end','dock','menu','review','interrupted','accepted','declined','draft','record'})
COUNTERS.update({'ready','caret_start','hint_match','insert_only','known_count'})
TAGS.update({'native','window','selected'})
COUNTERS.update({'fixed_chars','worker'})
EVENTS.update({'context.reused','chat.identity','chat.guard','visual.limit','decisions.wait','access.check'})
TAGS.update({'window_list','composer','wait_change','permissions','target_access','system_access','self_target'})
TAGS.update({'native_editor','pid_editor','codex_keys'})
EVENTS.update({'chat.readback','chat.draft','chat.mode','chat.direct','chat.submit','chat.rebind'})
TAGS.update({'send_button','return_key','existing_echo','no_button','model_edit'})
COUNTERS.update({'unique_button','existing_echo'})
TAGS.update({'distinct','reverified','record_display'})
COUNTERS.update({'unchanged','prefix_seen','caret_end','range_match'})
TAGS.update({'mac_keyboard','keyboard','local','navigate','scroll_run'})
EVENTS.update({'navigation.first_input','navigation.first_tool','navigation.gap','navigation.end',
               'audio.quiet','model.fallback','visual.reused'})
EVENTS.update({'mic.open_failed','visual.change','download.wait','download.ready'})
EVENTS.update({'goal.context','goal.conflict','mic.muted'})
SOURCES.add('goal_context')
EVENTS.update({'history.search','delegation.ignored','delegation.nudge','delegation.timeout',
               'delegation.resumed','delegation.progress','goal.saved'})
SOURCES.update({'intelligence','live_cost'})
COUNTERS.update({'ordinary_tokens','confidence_milli'})
TAGS.update({'direct','corroborated','consensus'})
EVENTS.update({'visual.combined','delegation.finished','delegation.redundant','delegation.notice_error','visual.hover'})
EVENTS.update({'route.local','navigation.wait','navigation.timeout','cost.context'})
COUNTERS.update({'instruction_chars','tool_chars','history_chars','project_chars'})
EVENTS.update({'visual.overlap','cost.restart','delegation.review'})
EVENTS.update({'chat.local_focus','outcome.pending','outcome.rechecked','outcome.unconfirmed',
               'navigation.first_delta','navigation.tool_ready'})
EVENTS.update({'route.request','route.applied','route.paused','cost.usage','cost.missing'})
COUNTERS.update({'input_tokens','output_tokens','cached_tokens','write_tokens','long_writes'})
COUNTERS.update({'pending_tools','shortened','saved'})
SOURCES.update({'conversation_recall','demo_panel'})
EVENTS.update({'demo.enabled','demo.restored','demo.error'})
TAGS.update({'project_note','project_lookup','recall_history','goal_check','reaffirm','followup','clarify','continuity'})
ERRORS={
    'Another window covers the click. Bring the target to the front.':'covered',
    'Permission to control this app is missing.':'permission_denied',
    'No visible target window. Bring it forward and try again.':'no_window',
    'Window or display moved before input.':'changed_window',
    'Foreground app changed; action blocked.':'changed_focus',
    'The selected window changed.':'changed_window',
    'No microphone data. Session ended. Reconnect the headset.':'missing_audio',
    'No microphone packets. Check your input before starting.':'missing_audio',
    'Display changed. Sharing ended.':'changed_window',
    'Display capture failed. Check Screen Recording access and the display.':'missing_video',
    'No active display.':'no_display',
    'Selected display is unavailable.':'no_display',
    'Microphone changed. Choose the headset again.':'no_device',
    'Live did not accept video.':'session_rejected',
    'Could not establish a Live session. Check the network and API status.':'network',
}

def noop(*args,**kwargs): pass

def recorder(report):
    return getattr(report,'diagnostic',noop)

def classify(exc):
    message=str(exc)
    http=re.match(r'^OpenAI HTTP ([1-5]\d\d) ([a-z_]+)?',message)
    if http: return dict(reason='http',status=int(http[1]),code=http[2] or 'unknown')
    return dict(reason=ERRORS.get(message,'clipped' if type(exc).__name__=='ClippedWindow' else 'unknown'))

class Journal:
    def __init__(self,mode,directory=None,*,detailed=False,secret="",**fields):
        self.folder=Path(directory or DIRECTORY)
        self.lock=threading.RLock()
        self.local=mode=='local'
        self.interactive=mode in ('stream','local')
        self.detailed=self.interactive and detailed is True
        self.secret=secret
        self.words=[]
        self.role=None
        self.last_delta=0
        self.has_details=self.detailed
        self.started=time.monotonic()
        self.id=secrets.token_hex(6)
        self.path=self.folder/(time.strftime('gp-%Y%m%d-%H%M%S-')+self.id+'.jsonl')
        self.failed=False
        self.counts=dict(errors=0,tool_calls=0,delivered=0,blocked=0,replans=0,reviews=0)
        try:
            self.folder.mkdir(parents=True,exist_ok=True,mode=0o700)
            st=self.folder.lstat()
            if not stat.S_ISDIR(st.st_mode) or not owned(st): raise PermissionError
            if not WINDOWS: self.folder.chmod(0o700)
            paths=[]
            for p in self.folder.glob('gp-*.jsonl'):
                if not re.fullmatch(r'gp-\d{8}-\d{6}-[a-f0-9]{12}\.jsonl',p.name): continue
                try:
                    info=p.lstat()
                    if stat.S_ISREG(info.st_mode) and owned(info): paths.append((info.st_mtime,p))
                except OSError: pass
            for i,(mtime,p) in enumerate(sorted(paths,reverse=True)):
                if i>=KEEP-1 or mtime<time.time()-7*86400: p.unlink(missing_ok=True)
            os.close(os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600))
        except OSError: self.failed=True
        self('log.start',mode=mode,detailed=self.detailed,**fields)

    def summary(self):
        # The file is changing throughout the session. Read fixed counters under
        # the same lock as the writer. Never reopen, copy or upload the JSONL.
        with self.lock:
            if self.failed:return 'Stopped. Local journal is unavailable.'
            return ('Observed current GlidePilot local session log '+str(self.path)+
                    '. Local operation counts only. Delivered input does not confirm a sent message. '+json.dumps(dict(self.counts,detailed=self.detailed))+
                    '. Backend service logs are separate and unavailable.')

    def set_detail(self,on):
        with self.lock:
            if not self.interactive:return
            self.flush_words()
            self.detailed=on is True
            if self.detailed:self.has_details=True
            self('log.detail',detailed=self.detailed)

    def transcript(self,role,delta):
        with self.lock:
            if not self.detailed or self.failed or not delta:return
            if self.role!=role:self.flush_words()
            now=time.monotonic()
            if not self.words:self.first_ms=int((now-self.started)*1000)
            self.role=role
            self.last_delta=now
            self.words.append(delta)

    def flush_words(self,idle=False):
        with self.lock:
            if not self.words or (idle and time.monotonic()-self.last_delta<1.5):return
            text=''.join(self.words)
            self.words.clear()
            self('transcript.message',kind=self.role,message=text,first_ms=self.first_ms)

    def panel(self,kind,value):
        if not self.detailed:return
        if kind in ('status','progress','action','result','blocked','error'):
            self('panel.message',kind=kind,message=value)
        elif kind=='speaker_error':
            self('panel.message',kind=kind,message='Output unavailable · Retry')
        elif kind in ('input','output') and self.local:
            self('transcript.message',kind=kind,message=value)

    def __call__(self,event,*,exc=None,**values):
        if self.failed:
            if event=='log.end':
                self.secret=''
                self.words.clear()
                self.detailed=self.interactive=False
            return
        try:
            with self.lock:
                if event in ('log.end','session.ending'):
                    self.flush_words()
                if event=='log.end':
                    self.interactive=self.detailed=False
                    self.secret=''
                now=datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')
                row=dict(time=now,ms=int(1000*(time.monotonic()-self.started)),session=self.id,
                         version=VERSION,build=WINDOWS_BUILD if WINDOWS else MAC_BUILD,event=event if event in EVENTS else 'unknown')
                if exc is not None:
                    self.counts['errors']+=1
                    row['exception']=type(exc).__name__ if type(exc).__name__ in {
                        'TypeError','PermissionError','OSError','ValueError','KeyError','RuntimeError','ConnectionResetError',
                        'LiveError','TimeoutError','AttributeError','IndexError','Cancelled','ClippedWindow',
                        'PortAudioError','TclError','JSONDecodeError','ConnectionError','URLError',
                        'AssertionError','FileNotFoundError','CancelledError','MediaStreamError'} else 'other'
                    tb=exc.__traceback__
                    while tb:
                        name=Path(tb.tb_frame.f_code.co_filename).stem
                        if name in SOURCES: row.update(module=name,line=tb.tb_lineno)
                        tb=tb.tb_next
                    values={**classify(exc),**values}
                for k,v in values.items():
                    if k in COUNTERS and type(v) in (bool,int): row[k]=v
                    if k in ('mode','reason','tool','kind','state','target','stage','code','result','track'):
                        if k=='target' and v=='menu bar': v='menubar'
                        row[k]=v if type(v)==str and v in TAGS else 'unknown'
                if self.detailed:
                    try:
                        row.update(log_details.fields(event,values,self.secret))
                    except (TypeError,ValueError,RecursionError):
                        row['detail_unavailable']=True
                if event=='tool.received': self.counts['tool_calls']+=1
                if event=='action.replan': self.counts['replans']+=1
                if event=='review.request': self.counts['reviews']+=1
                if event=='action.result':
                    if row.get('result') in ('delivered','verified'): self.counts['delivered']+=1
                    if row.get('result')=='blocked': self.counts['blocked']+=1
                if event=='log.end': row.update(self.counts)
                data=(json.dumps(row,separators=(',',':'),ensure_ascii=False)+'\n').encode('utf-8','backslashreplace')
                if WINDOWS and not owned(self.path.lstat()):raise OSError
                fd=os.open(self.path,os.O_WRONLY|os.O_APPEND|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0))
                try:
                    st=os.fstat(fd)
                    if (not stat.S_ISREG(st.st_mode) or not owned(st) or st.st_nlink!=1
                            or (not WINDOWS and st.st_mode & 0o077) or st.st_size+len(data)>(4*LIMIT if self.has_details else LIMIT)): raise OSError
                    if os.write(fd,data)!=len(data): raise OSError
                finally: os.close(fd)
        except Exception: self.failed=True  # Never interfere with the stop control.

def install(root,journal):
    global current
    current=journal
    root.report_callback_exception=lambda cls,exc,tb:journal('ui.exception',exc=exc)
    threading.excepthook=lambda args:journal('thread.exception',exc=args.exc_value)
    sys.excepthook=lambda cls,exc,tb:journal('app.exception',exc=exc)

current=noop
