"""One full-duplex WebRTC call. The API key is only used for the SDP exchange."""
import asyncio, json, math, time, urllib.request, urllib.error, re
from diagnostics import Journal, recorder
from intent import boundary
from intelligence import Router, STATUS
from goal_context import PENDING, COMPLETE, cue
from live_cost import Estimate, VIDEO_CENTS_PER_MINUTE
from fractions import Fraction
from aiortc import (RTCPeerConnection, RTCConfiguration, RTCSessionDescription,
                    MediaStreamTrack, RTCRtpSender)
from aiortc.mediastreams import MediaStreamError
from av import AudioFrame, VideoFrame
from providers import NoRedirect

URL='https://api.openai.com/v1/live/sessions'

class LiveError(Exception):
    pass

class TriggerRejected(LiveError):
    pass

def exchange(key, session, sdp):
    if not key or not key.isascii() or any(ord(c)<33 or ord(c)>126 for c in key):
        raise LiveError("Enter an OpenAI project key.")
    data=json.dumps(dict(session=session,transport=dict(type='webrtc',sdp=sdp))).encode()
    request=urllib.request.Request(URL,data,{'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=12) as reply:
            answer=json.loads(reply.read(256000))['transport']['sdp']
            if not isinstance(answer,str) or not re.search(r'^m=video [1-9]',answer,re.M):
                raise LiveError('Live did not accept video.')
            return answer
    except urllib.error.HTTPError as exc:
        # Never log response text. Invalid-key errors may echo credentials.
        with exc:
            try: error=json.loads(exc.read(24000))['error']
            except Exception: error={}
        if not isinstance(error,dict): error={}
        code=error.get('code')
        param=error.get('param')
        if ('triggers' in session and exc.code in (400,403,422) and (
                str(param).startswith(('session.triggers','triggers')) or
                'api.decisions.write' in str(error.get('message')) or
                'session.triggers' in str(error.get('message')))):
            raise TriggerRejected('Live rejected the Decisions trigger.') from None
        known={'session','session.model','session.delegation','session.delegation.responses',
               'session.delegation.responses.model','session.delegation.responses.include_input_audio',
               'session.delegation.responses.tools','transport.sdp','session.instructions'}
        field=' · '+param if isinstance(param,str) and param in known else ''
        code=code if isinstance(code,str) and re.fullmatch('[a-z_]{3,55}',code) and code!=key else ''
        advice={400:'Session settings rejected.',401:'Check your API key.',403:'Check project access to GPT-Live.',429:'Check API credits and limits.'}
        raise LiveError(f'OpenAI HTTP {exc.code} {code}{field} '+advice.get(exc.code,'')) from None
    except (TimeoutError, OSError, ValueError, KeyError, TypeError):
        raise LiveError('Could not establish a Live session. Check the network and API status.') from None

class Track(MediaStreamTrack):
    def __init__(self,call,kind):
        super().__init__()
        self.kind=kind
        self.call=call
        self.step=.02 if kind=='audio' else .2
        self.next_at=None
        self.pts=0

    async def recv(self):
        c=self.call
        if self.next_at is None: self.next_at=time.monotonic()
        await asyncio.sleep(max(0,self.next_at-time.monotonic()))
        self.next_at=max(self.next_at+self.step,time.monotonic())
        if c.stop.is_set() or self.readyState!='live': raise MediaStreamError
        try:
            if self.kind=='video':
                image=await asyncio.to_thread(c.source.picture)
                frame=VideoFrame.from_image(image)
                rate=90000
            else:
                frame=AudioFrame(format='s16',layout='mono',samples=960)
                frame.sample_rate=rate=48000
                frame.planes[0].update(c.source.pcm())
            if c.stop.is_set(): raise MediaStreamError
            frame.pts=self.pts
            frame.time_base=Fraction(1,rate)
            self.pts+=round(rate*self.step)
            c.count[self.kind]+=1
            return frame
        except MediaStreamError: raise
        except Exception as e:
            c.log('capture.error',track=self.kind,exc=e)
            c.fail(str(e) if isinstance(e,LiveError) else self.kind+' capture stopped.')
            raise MediaStreamError from None

DEFAULT_LIMIT = 5 * 60
# https://developers.openai.com/api/docs/pricing#live-session-duration
# GPT-Live-1.2 video includes audio. Neither model tokens nor tool fees are included.



def video_cost(seconds):
    """Whole active seconds, rounded half up to cents only for display."""
    cents = (max(0, int(seconds)) * VIDEO_CENTS_PER_MINUTE + 30) // 60
    return f"${cents // 100}.{cents % 100:02d}"


def clock_text(seconds, unlimited):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    minutes = f"{hours}:{minutes:02d}" if hours else str(minutes)
    return f"{minutes}:{seconds:02d} " + ("elapsed" if unlimited else "left")


class Call:
    def __init__(self,source,stop,report,limit=DEFAULT_LIMIT):
        self.source,self.stop,self.report,self.limit=source,stop,report,limit
        self.log=recorder(report)
        self.chars={'input':0,'output':0}
        self.last_who=None
        self.caption=''
        self.input_tail=''
        self.delegation_id=None
        self.seen_delegations={}
        self.count={'video':0,'audio':0,'received':0}
        self.error=None
        self.ready=False
        self.closed=False
        self.transcripts={'input':'','output':''}
        self.work=set()
        self.channel=None
        self.deadline=0
        self.active_since=None
        self.router=self.estimate=None
        self.closed_turn=None
        self.extra_delegations={}
        self.finish_notices=set()
        self.steer_finish=False
        self.pending_turn=None
        self.pending_notice=None
        self.pending_after=0
        self.status_followup=False
        self.warned_completion=False
        self.last_spoken=None
        self.worker_turn=None
        self.review_turn=None
        self.expensive_worker=False

    def start_timer(self, now):
        # The same deadline protects input, file waits and the transport.
        self.started_at = now
        self.deadline = float("inf") if self.limit is None else now + self.limit

    def clock_seconds(self, now):
        if self.limit is None:
            return max(0, int(now - self.started_at))
        return max(0, math.ceil(self.deadline - now))

    def report_clock(self, now):
        seconds = 0 if self.active_since is None else max(0, int(now-self.active_since))
        if isinstance(self.log,Journal):self.log.flush_words(idle=True)
        stats=dict(self.count,video_seconds=seconds)
        if self.estimate:
            stats.update(self.estimate.stats(seconds))
        self.report('stats',(stats,self.clock_seconds(now)))

    def fail(self,message):
        if not self.stop.is_set(): self.error=message
        self.stop.set()

    def send(self,obj):
        if self.channel.readyState=='open':
            self.channel.send(json.dumps(obj))
        else:
            self.log('channel.send_failed',reason='channel_closed')
            self.fail('Live channel disconnected.')

    def task_finished(self,turn,generation):
        """One non-speaking Live hint, never another backend response."""
        if (self.estimate is None or turn==self.closed_turn or self.stop.is_set()
                or not self.ready or not self.delegation_id or not turn):
            return
        self.closed_turn=turn
        if not self.steer_finish:return
        event_id='gp_finished_'+str(generation)
        self.finish_notices.add(event_id)
        self.log('delegation.finished',generation=generation)
        self.send(dict(type='session.thinking.append',delegation_id=None,event_id=event_id,
                       content='The worker has finished this request. Use its final report once. '
                               'Do not delegate again just to confirm or repeat that report. '
                               'Honor new speech and corrections immediately.'))

    def pending_report(self, text):
        # A non-speaking hint for Live. Never issue input, start a worker
        # or retry a task. Keep no transcript or target in this state.
        if (not self.steer_finish or self.closed or self.stop.is_set() or not self.ready
                or not self.delegation_id or not self.source.first_input
                or self.pending_notice==self.source.generation
                or not isinstance(text,str) or not PENDING.search(text)):
            return
        self.pending_turn=self.source.input_turn
        self.pending_notice=self.source.generation
        self.pending_after=len(self.source.calls)
        self.warned_completion=False
        self.status_followup=False
        event_id='gp_pending_'+str(self.pending_notice)
        self.finish_notices.add(event_id)
        self.log('outcome.pending',generation=self.pending_notice)
        self.send(dict(type='session.thinking.append',delegation_id=None,event_id=event_id,
                       content='Pending operation. Do not claim completion without a fresh read-only '
                               'status check and explicit final evidence. Never repeat the operation. '
                               'Respect stops and corrections. Do not poll.'))

    def needs_check(self):
        return self.pending_turn is not None and (
            self.pending_turn==self.source.input_turn or self.status_followup)

    def rechecked(self,seq):
        if not self.needs_check() or seq<=self.pending_after:return
        self.log('outcome.rechecked',generation=self.source.generation,seq=seq)
        # Only the model can interpret the new image. A capture is never
        # itself a successful outcome or an authorization to take action.
        self.pending_turn=None
        self.status_followup=False

    def review_delegation(self):
        # Another worker may be necessary. Provide one reminder to Live
        # without closing the open goal or denying a later status check.
        s=self.source
        if not self.router or not self.steer_finish or self.closed or self.stop.is_set():return
        if (self.worker_turn!=s.input_turn or self.review_turn==s.input_turn
                or self.needs_check() or s.cancel.is_set() or s.pending
                or not s.first_tool or not self.expensive_worker):return
        self.review_turn=s.input_turn
        self.log('delegation.review',generation=s.generation)
        event_id='gp_review_'+str(s.generation)
        self.finish_notices.add(event_id)
        self.send(dict(type='session.thinking.append',delegation_id=None,event_id=event_id,
                       content='Same request as the prior worker. Use available verified evidence. '
                               'Keep the current worker for unfinished steps. Avoid another delegation '
                               'solely to repeat a view or restate the answer. Check new evidence when needed. '
                               'Honor corrections and stops. Never replay uncertain input.'))

    def ended_turn(self):
        # Incomplete attempts are terminal for dispatch only. Never send
        # a success notice for a blocker or carry it over to new speech.
        if self.closed_turn is not None and self.source.input_turn==self.closed_turn:
            return self.closed_turn
        if (self.steer_finish and getattr(self.source,'cancel_reason',None)=='already_done'
                and self.source.finished_turn==self.source.input_turn):
            return self.source.input_turn

    def message(self,raw):
        try:
            e=json.loads(raw)
            kind=e['type']
            if kind=='session.closed':
                self.log('session.closed',reason='stop_requested' if self.stop.is_set() else 'remote_closed')
                self.closed=True
                self.stop.set()
                self.report('closed',True)
                return
            if self.stop.is_set(): return
            if self.finish_notices and kind in ('session.thinking.appended','error'):
                err=e.get('error') or {}
                key=err.get('client_event_id') or e.get('client_event_id')
                if key in self.finish_notices:
                    self.finish_notices.discard(key)
                    if kind=='error':
                        self.steer_finish=False
                        self.log('delegation.notice_error',reason='rejected')
                    return
            if self.router and self.router.event(e,time.monotonic()):return
            if kind=='error' or kind=='session.error':
                code=(e.get('error') or {}).get('code','')
                detail={}
                if isinstance(self.log,Journal) and self.log.detailed:
                    detail['message']=(e.get('error') or {}).get('message')
                self.log('api.error',code=code,**detail)
                self.fail('Live API error '+(code if re.fullmatch('[a-z_]{2,64}',str(code)) else ''))
            elif kind=='session.started' and not self.ready:
                self.log('session.ready')
                if getattr(self.source,'quick',None) is not None:self.log('decisions.enabled',enabled=True)
                self.active_since=time.monotonic()
                if self.limit is None or self.limit >= DEFAULT_LIMIT:
                    self.start_timer(self.active_since)
                self.ready=True
                self.source.connected()
                self.report('status','Streaming')
                if self.router:self.report('route','Auto · Terra')
            elif self.ready and kind in ('session.input_transcript.delta','session.output_transcript.delta'):
                who=kind.split('.')[1].split('_')[0]
                speaker_changed=self.last_who!=who
                if speaker_changed:
                    self.log('transcript.start',kind=who,generation=getattr(self.source,'generation',0))
                    self.caption=''
                    if who=='input':self.report('output','')
                    self.last_who=who
                if who=='input' and e['delta'] and hasattr(self.source,'input_activity'):
                    now=time.monotonic()
                    last=getattr(self.source,'last_input',None)
                    goal=getattr(self.source,'goal',None)
                    if last is None or now-last>=1.25 or (goal and speaker_changed):
                        self.input_tail=''
                    delta=e['delta']
                    self.input_tail=(self.input_tail+delta)[-120:]
                    # Only signals cross this boundary. A caption can inhibit
                    # input, never issue a command, resume, or end a session.
                    halt=(any(boundary(t) in ('stop','mute') for t in (delta,self.input_tail))
                          or bool(re.search(r'\b(?:stop|cancel|pause|mute)\s*[.!]?$',self.input_tail,re.I)))
                    if goal:
                        signal=cue(self.input_tail)
                        goal.heard(signal)
                        # Keep the words on both sides of a delegation boundary together.
                        # A trailing "stop" alone can be part of "don't stop".
                        halt=signal in ('stop','mute','clip_end') or (halt and signal!='reaffirm')
                    continuation=bool(re.match(r'^\s*(and|then|also|with|into|to)\b',delta,re.I))
                    # A quick reply can arrive within the normal fragment window.
                    # Preserve the existing handling of a clause joined by "and".
                    if goal and speaker_changed and not continuation:
                        self.source.input_activity(now,halt=halt,new_turn=True)
                    else:
                        self.source.input_activity(now,halt=halt,continuation=continuation)
                    if self.pending_turn is not None:
                        self.status_followup=bool(STATUS.fullmatch(self.input_tail.strip()))
                        if halt:
                            self.pending_turn=None
                            self.status_followup=False
                    if self.router:self.router.heard(self.source.input_turn,delta,now,halt)
                    route=getattr(self.source,'quick',None)
                    if route is not None:route.heard(e.get('event_id'),self.source.input_turn,halt,delta)
                projects=getattr(self.source,'projects',None)
                if projects is not None and getattr(self.source,'memory',None) is not None:
                    projects.caption(who,e['delta'],self.source.input_turn)
                if isinstance(self.log,Journal):self.log.transcript(who,e['delta'])
                self.chars[who]+=len(e['delta'])
                self.transcripts[who]=(self.transcripts[who]+e['delta'])[-1800:]
                self.caption=(self.caption+e['delta'])[-1800:]
                if who=='output' and self.steer_finish:
                    now=time.monotonic()
                    if speaker_changed or self.last_spoken is None or now-self.last_spoken>1.5:
                        self.spoken_tail=''
                    self.last_spoken=now
                    self.spoken_tail=(self.spoken_tail+e['delta'])[-320:]
                    self.pending_report(self.spoken_tail)
                    if (self.needs_check() and not self.warned_completion
                            and COMPLETE.search(self.spoken_tail) and not PENDING.search(self.spoken_tail)):
                        self.warned_completion=True
                        self.log('outcome.unconfirmed',generation=self.source.generation)
                        self.report('blocked','Completion needs a fresh status check. Do not repeat the operation.')
                self.report(who,self.caption)
            elif self.ready and kind=='decision.event':
                route=getattr(self.source,'quick',None)
                if route is not None:
                    pick=route.receive(e,self.source.input_turn)
                    if isinstance(pick,str):
                        self.log('decisions.received',kind=pick,stage=route.method,
                                 confidence_milli=route.score,duration_ms=int((time.monotonic()-route.choice_at)*1000))
                    elif route.rejected:
                        self.log('decisions.ignored',reason=route.rejected,confidence_milli=route.score)
            elif self.ready and kind=='session.delegation.created':
                meta=e.get('delegation') or {}
                # Decision events are advisory. They do not replace the active
                # Responses worker or invalidate its pending tool calls.
                if meta.get('target','responses')!='responses':
                    self.log('delegation.ignored')
                    return
                delegation=meta.get('id')
                if delegation:
                    if delegation in self.seen_delegations:return
                    self.seen_delegations[delegation]=len(self.seen_delegations)+1
                    # The service can initiate another delegation after a
                    # completed task. Keep the existing owner and its final
                    # answer. A new user turn is always eligible immediately.
                    ended=self.ended_turn()
                    if ended is not None:
                        self.extra_delegations[delegation]=ended
                        self.log('delegation.redundant',generation=self.source.generation)
                        return
                if (hasattr(self.source,'redundant_recovery') and
                        self.source.redundant_recovery() is True):
                    self.log('delegation.stale',generation=self.source.generation)
                    return
                if self.router:
                    self.review_delegation()
                    self.worker_turn=self.source.input_turn
                    self.expensive_worker=False
                self.delegation_id=delegation
                if not getattr(self.source,'goal',None):self.input_tail=''
                if hasattr(self.source,'delegated'):self.source.delegated()
                if isinstance(meta.get('response_id'),str) and hasattr(self.source,'bind_response'):
                    self.source.bind_response(meta['response_id'])
                last=getattr(self.source,'last_input',None)
                self.log('delegation.created',generation=getattr(self.source,'generation',0),
                         last_input_ms=int((time.monotonic()-last)*1000) if last is not None else None)
            elif self.ready and kind=='response.event':
                # A late event can have a previously unseen response ID. Never
                # attach a superseded worker's first tool call to the new task.
                owner=e.get('delegation_id')
                if self.estimate:
                    # Usage can arrive after a handoff. Zero means unattributed.
                    costly=self.estimate.observe(e['event'],worker=self.seen_delegations.get(owner,0))
                    if (costly is True and self.router and owner and owner==self.delegation_id
                            and self.worker_turn==self.source.input_turn):
                        self.expensive_worker=True
                if owner and owner in self.extra_delegations:
                    # Usage was already counted. Acknowledge any pending tool
                    # with a terminal result, never run it or adopt its worker.
                    event=e['event']
                    item=event.get('item') or {}
                    if (event.get('type')=='response.output_item.done'
                            and item.get('type')=='function_call'
                            and self.ended_turn()==self.extra_delegations[owner]):
                        self.source.dismiss_redundant(self,item)
                    return
                if owner and self.delegation_id and owner!=self.delegation_id:
                    self.log('delegation.stale',generation=getattr(self.source,'generation',0))
                    return
                self.source.backend(self,e['event'])
        except Exception as exc:
            self.log('api.event_error',exc=exc)
            self.fail('Unexpected Live session event.')

    async def drain(self,track):
        try:
            while not self.stop.is_set():
                frame=await track.recv()
                self.count['received']+=1
                self.source.output(frame)
        except MediaStreamError:
            if not self.stop.is_set():
                self.log('media.end',reason='audio_stopped')
                self.fail('The incoming audio stream ended.')
        except Exception as exc:
            self.log('media.error',exc=exc)
            self.fail('Audio output failed.')

    async def negotiate(self,offer,key,sdp):
        import action_models
        session=self.source.session()
        options=session.get('delegation',{}).get('responses',{})
        if not action_models.host.WINDOWS and isinstance(getattr(self.source,'spend_alert',None),bool):
            self.estimate=Estimate(self.log,self.source.spend_alert)
            self.steer_finish=bool(options and getattr(self.source,'goal',None))
            if options and getattr(self.source,'auto_route',False) is True:
                self.router=Router(self)
        if options:
            self.log('model.selected',target=action_models.short_name(options.get('model')).lower())
        try:
            return await asyncio.to_thread(offer,key,session,sdp)
        except TriggerRejected:
            # Retry only an explicit pre-session rejection of the optional trigger.
            if self.stop.is_set() or not session.get('triggers'):raise
            self.source.quick=None
            self.log('decisions.fallback',reason='session_rejected')
            self.report('status','Quick decisions unavailable · Connecting with action model')
            plain={k:v for k,v in session.items() if k!='triggers'}
            return await asyncio.to_thread(offer,key,plain,sdp)
        except LiveError as exc:
            # Only retry a rejected model, never an ambiguous timeout or a
            # live session that might already have started or delivered input.
            if (self.stop.is_set() or not options or
                    not re.match(r'^OpenAI HTTP (?:400|404) model_not_found\b',str(exc))):
                raise
            model=options['model']
            if not action_models.host.WINDOWS and model in action_models.INTELLIGENCE:
                raise LiveError(f'{action_models.LABELS[model]} unavailable. Check project access or choose another intelligence model.') from exc
            if model in (action_models.ASTRA,action_models.LUNA):raise
            self.log('model.fallback',target='luna')
            self.report('status','Using GPT-6 Luna for this session')
            self.report('model_fallback',action_models.LUNA)
            options['model']=action_models.LUNA
            return await asyncio.to_thread(offer,key,session,sdp)

    async def run(self,key,offer=exchange):
        # No external STUN service. The API supplies the remote candidates.
        def unexpected(loop,context):
            self.log('async.error',exc=context.get('exception'))
        asyncio.get_running_loop().set_exception_handler(unexpected)
        self.log('peer.start')
        peer=RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.channel=ch=peer.createDataChannel('oai-events')
        ch.on('message',self.message)
        @ch.on('close')
        def disconnected():
            self.log('channel.closed',pending=not self.stop.is_set())
            self.fail('Live channel disconnected.')
        @peer.on('track')
        def audio(track):
            if track.kind=='audio': self.work.add(asyncio.create_task(self.drain(track)))
        @peer.on('connectionstatechange')
        def state():
            self.log('peer.state',state=peer.connectionState)
            if peer.connectionState in ('closed','failed','disconnected'):
                self.fail('WebRTC disconnected. Check your network.')
        try:
            peer.addTrack(Track(self,'audio'))
            video=peer.addTransceiver(Track(self,'video'),direction='sendonly')
            video.setCodecPreferences([x for x in RTCRtpSender.getCapabilities('video').codecs
                                       if x.mimeType.lower()=='video/h264'])
            await peer.setLocalDescription(await peer.createOffer())
            if self.stop.is_set(): return
            self.report('status','Connecting to GPT-Live-1.2')
            self.start_timer(time.monotonic())
            self.log('api.connect')
            answer=await self.negotiate(offer,key,peer.localDescription.sdp)
            self.log('api.accepted')
            del key
            if self.stop.is_set(): return
            await asyncio.wait_for(peer.setRemoteDescription(RTCSessionDescription(sdp=answer,type='answer')),8)
            start=time.monotonic()
            last=last_log=0
            while not self.stop.is_set():
                now=time.monotonic()
                if now>=self.deadline:
                    self.log('session.stop',reason='limit')
                    break
                if not self.ready and now-start>14:
                    self.log('session.timeout',reason='no_start')
                    self.fail('No session.started event. Check WebRTC access.')
                if now-last_log>=5:
                    last_log=now
                    self.log('media.stats',**self.count,input_chars=self.chars['input'],output_chars=self.chars['output'],ready=self.ready)
                if now-last>=1:
                    last=now
                    self.report_clock(now)
                if self.ready and self.router:self.router.poll(now)
                await self.source.tick(self)
                await asyncio.sleep(.04)
        finally:
            self.stop.set()
            if self.active_since is not None: self.report_clock(time.monotonic())
            tasks=list(self.work)
            self.log('session.ending',pending=len(tasks),pending_tools=len(getattr(self.source,'pending',{})),input_chars=self.chars['input'],output_chars=self.chars['output'],**self.count)
            for task in tasks: task.cancel()
            if tasks: await asyncio.gather(*tasks,return_exceptions=True)
            try:
                self.source.close()
                if not self.closed and self.ready and ch.readyState=='open':
                    self.send({'type':'session.close'})
                    for _ in range(50):
                        if self.closed: break
                        await asyncio.sleep(.05)
            finally:
                await peer.close()
                self.log('peer.end',closed=self.closed,ready=self.ready,state='failed' if self.error else 'closed')
        if self.error: raise LiveError(self.error)
