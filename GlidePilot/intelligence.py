"""Local scheduling for Live Responses. Never dispatch, cancel or replay a task."""
import re

from action_models import ASTRA, SOL, TERRA, short_name
from goal_context import cue

COMPLEX = re.compile(
    r"\b(debug\w*|diagnos\w*|troubleshoot\w*|investigat\w*|implement\w*|"
    r"refactor\w*|architect\w*|optimi[sz]\w*|analy[sz]\w*|research|audit|"
    r"compare|strateg\w*|root cause|why did|fix|failed|broken|still (?:can.t|won.t|doesn.t)|"
    r"merge|deploy|publish|purchase|payment|permissions?|passwords?|security)\b", re.I)
# Don't escalate on a conjunction or an arbitrary four-word caption. Wait
# for a meaningful goal. Unknown short requests start on the routine model.
MULTI = re.compile(
    r"\b(review|draft|compose|write|create|record\w*|remember|summar\w*|"
    r"yesterday|verify|send|plan|explain|organize|organise|translate|schedule|"
    r"design|spreadsheet|formula|reconcile|across|multiple)\b", re.I)
SEQUENCE = re.compile(r"\b(then|afterwards|before|after|followed by)\b", re.I)
SIMPLE = re.compile(
    r"\b(open|switch|focus|scroll|click|press|type|paste|select|close|show|"
    r"move|zoom|navigate|go to|bring up|launch|copy|expand|search|check|find|read|point|play|minimi[sz]e)\b", re.I)
FOLLOW = re.compile(
    r"^(?:yes|okay|ok|please|sure|go ahead|keep going|don.t stop|continue|resume|"
    r"proceed|do it|try again|carry on|that one|no|correct|thanks?|thank you)[ .,!]*$", re.I)


REMOVAL = re.compile(r"\b(?:delete|remove|tear down|decommission)\b",re.I)
HIGH_IMPACT = re.compile(
    r"\b(?:prod(?:uction)?|shared|live|customer\w*|database\w*|backup\w*|subscription\w*|"
    r"tenant\w*|account\w*|entire|all|everything|permanently|irreversible|bulk|recursive\w*|"
    r"dependencies|except|unless|unsure|uncertain|resource groups?)\b",re.I)
EDIT = re.compile(r"^(?:please )?(?:remove|delete) (?:the |this |that )?"
                  r"(?:last |first |selected )?(?:word|letter|character|comma|space|sentence)[.! ]*$",re.I)
BACKCHANNEL = re.compile(r"^(?:(?:h+m+|u+h+|um+|yes|no|yeah|okay|ok|right|sure|well|so)\b[\s.,!?]*)+$",re.I)
STATUS = re.compile(r"^(?:(?:ok(?:ay)?|so|and|now|then|well)[, ]+)*"
                    r"(?:(?:is |are |has )?(?:it|that|this|they)(?:['’]s| is| are)? )?"
                    r"(?:all |still )?(?:done|finished|complete|completed|pending|running|in progress)"
                    r"(?: now| yet)?[.?! ]*$",re.I)


# Match completed handoffs only. Partial captions such as "password" can
# still introduce a security decision. An acknowledgment never issues input.
HANDOFF = re.compile(
    r"^(?:(?:ok(?:ay)?|now|yes|so|done)[, ]+)*(?:(?:the|my) )?"
    r"(?:password|passcode|code|pin)(?:['’]s| is| has been)? (?:in|entered|filled in|accepted)"
    r"(?: now)?[.! ]*$|^(?:i(?:['’]ve| have)? )?(?:entered|typed|filled in) (?:the |my )?"
    r"(?:password|passcode|code|pin)[.! ]*$",re.I)
POSSIBLE_HANDOFF = re.compile(
    r"^(?:(?:ok(?:ay)?|now|yes|so|done)[, ]+)*(?:(?:the|my) )?"
    r"(?:password|passcode)(?:['’]s| is| has been)?[ .,!]*$",re.I)
SENSITIVE = re.compile(
    r"\b(?:security|credentials?|passwords?|passcode|permissions?|purchase|payment|"
    r"deploy|merge|publish|authorize|transfer funds|submit order|production|irreversible)\b",re.I)
ROUTINE = frozenset(('focus_window','open_app','raise_window','navigate','scroll_run',
                     'scroll','click','double_click','point','inspect_controls','search_field'))
REFRESH = frozenset(('changed_pixels','stale_frame','changed_focus'))


def navigation(plan):
    """Only explicit desktop navigation. Never infer progress from a caption."""
    if plan['kind']!='sequence':return plan['kind'] in ROUTINE
    steps=[step['kind'] for step,_ in plan['groups'] if step['kind'] not in ('observe','magnify')]
    return bool(steps) and all(kind in ROUTINE for kind in steps)


def classify(text):
    """None leaves the current task's model in place during incomplete speech."""
    text = text.strip().lstrip('.,!? ')
    if BACKCHANNEL.fullmatch(text):
        return None
    if not text or FOLLOW.fullmatch(text) or cue(text) in ('reaffirm','stop','mute','clip_end','question'):
        return None
    if STATUS.fullmatch(text):
        return None
    if HANDOFF.fullmatch(text):
        return TERRA
    if COMPLEX.search(text) or SENSITIVE.search(text):
        return ASTRA
    if REMOVAL.search(text):
        # A model choice grants no authority. Keep a scoped operation on
        # one worker across synonymous corrections and reserve Astra for risk.
        if EDIT.fullmatch(text):return TERRA
        return ASTRA if HIGH_IMPACT.search(text) else SOL
    if (MULTI.search(text) or SEQUENCE.search(text) or len(text.split()) > 15
            or len(SIMPLE.findall(text)) >= 2):
        return SOL
    if SIMPLE.search(text):
        return TERRA
    return TERRA if len(text.split()) >= 4 else None


class Router:
    def __init__(self, call):
        self.call = call
        self.current = self.desired = TERRA
        self.pending = None
        self.turn = None
        self.tail = ''
        self.recovering = False
        self.failures = 0
        self.frozen = False
        self.serial = 0
        self.due = 0
        self.latest = None
        self.repair = None
        self.inherited = TERRA
        self.boosted = False
        self.base = TERRA
        self.protected = self.prior_protected = False
        self.routine_steps = 0
        self.corrected_schema = False

    def heard(self, turn, delta, now, halt):
        if self.frozen:
            return
        if turn != self.turn:
            self.turn, self.tail, self.recovering = turn, '', False
            # A completed recovery can have a Terra update still in flight.
            self.inherited = self.desired if self.pending else self.current
            self.prior_protected = self.protected
            self.routine_steps = 0
            self.desired = self.inherited
            self.failures = 0
            self.corrected_schema = False
        if halt:
            self.desired, self.tail = self.current, ''
            return
        self.tail = (self.tail + delta)[-1600:]
        model = classify(self.tail)
        # Do not move a production operation down a tier on "remove it"
        # after a clarification. A new specific request still routes normally.
        if (model==SOL and self.inherited==ASTRA and REMOVAL.search(self.tail)
                and re.search(r"\b(?:it|that|those|them|continue|proceed)\b",self.tail,re.I)):
            model=ASTRA
        if HANDOFF.fullmatch(self.tail.strip().lstrip('.,!? ')):
            # A partial "password" caption can itself select Astra. Only
            # carry protection that existed before this report began.
            if self.prior_protected:
                self.desired = self.inherited
                self.protected = True
                return
            self.recovering = self.boosted = False
        if self.recovering and model != ASTRA:
            return
        if model == ASTRA:
            # Security and destructive work cannot be downgraded merely
            # because the intervening actions look like navigation.
            self.protected = bool(SENSITIVE.search(self.tail) or REMOVAL.search(self.tail)
                                  or self.prior_protected)
            # A complex goal owns Astra independently of a temporary boost.
            self.boosted = self.recovering = False
        if model is None:
            # In particular an unfinished "please go ahead with it" must
            # not leave a speculative downgrade queued.
            self.desired = self.inherited
            self.protected = self.prior_protected
            return
        # Keep a complex clarification on its existing worker until a
        # concrete new command. Never bounce on every streaming fragment.
        if (self.inherited != TERRA and model == TERRA and not HANDOFF.fullmatch(self.tail.strip()) and
                not SIMPLE.search(self.tail) and not EDIT.fullmatch(self.tail.strip()) and
                (cue(self.tail) == 'followup' or re.match(r'^\s*(?:why not|no[ ,]|i meant|yes[ ,]|continue\b)',self.tail,re.I))):
            self.desired = self.inherited
            return
        # Do not upgrade for a dangling connector or a partial second verb.
        # Delay only the model update, never the delegation or a tool result.
        if (model == SOL and not MULTI.search(self.tail) and
                re.search(r'\b(then|before|after|followed by|and|or)\s*$', self.tail, re.I)):
            self.desired = self.inherited
            return
        if model!=ASTRA:
            self.protected = bool(REMOVAL.search(self.tail) and model!=TERRA)
        if model != self.desired:
            self.desired = model
            # Coalesce fragments without delaying a response or a tool result.
            self.due = now + (0 if model == ASTRA else .16)
        if model==ASTRA and POSSIBLE_HANDOFF.fullmatch(self.tail.strip()):
            # Coalesce a possible handoff report without delaying a tool.
            self.due=now+.35
        if (model == SOL and not MULTI.search(self.tail) and not SEQUENCE.search(self.tail)
                and not REMOVAL.search(self.tail)):
            self.due = now + .45
        if model == TERRA and self.inherited != TERRA:
            self.due = now + (.16 if SIMPLE.search(self.tail) else .45)
        if model != self.inherited:
            self.boosted = False
        self.poll(now)

    def task_ended(self, now):
        """An explicit terminal action ends the premium phase, even without a boost."""
        if self.frozen or self.call.stop.is_set():return
        self.protected=self.prior_protected=False
        self.tail=''
        self.routine_steps=self.failures=0
        self.corrected_schema=self.recovering=self.boosted=False
        self.inherited=self.base=self.desired=TERRA
        self.due=now
        self.poll(now)

    def progress(self, now, plan, outcome, changed):
        """Forget previous misses on real progress. This is not a success receipt."""
        if self.frozen or self.call.stop.is_set():return
        verified=outcome in ('app_active','verified') and plan['kind']!='chat_check'
        moved=outcome=='delivered' and changed and navigation(plan)
        if not (verified or moved):
            if outcome!='observed':self.routine_steps=0
            return
        self.failures=0
        self.corrected_schema=False
        if not navigation(plan):
            self.routine_steps=0
            if verified:self.resolved(now)
            return
        self.routine_steps+=1
        if self.protected or self.pending or self.current!=self.desired:return
        if self.boosted and (verified or self.routine_steps>=2):
            self.resolved(now)
            return
        # Allow a planning phase. Require consecutive navigational progress
        # before changing model once, without waiting or issuing a new call.
        if (self.current==SOL and self.routine_steps>=2 or
                self.current==ASTRA and self.routine_steps>=3):
            self.inherited=self.base=self.desired=TERRA
            self.routine_steps=0
            self.due=now
            self.poll(now)

    def resolved(self, now):
        """Restore the original planner and start a fresh navigation count."""
        if not self.boosted or self.frozen or self.call.stop.is_set():
            return
        self.boosted = self.recovering = False
        self.routine_steps = self.failures = 0
        self.inherited = self.desired = self.base
        self.due = now
        self.poll(now)

    def recovery(self, now, reason):
        # Count evidence from the current speech turn only. Never run a tool,
        # repeat an input, or climb two levels on an unacknowledged switch.
        if self.frozen or self.call.stop.is_set():
            return
        # More reasoning cannot tell which of two overlapping windows owns
        # the keyboard. Reconcile locally and retain the existing retry limit.
        # A different worker cannot supply missing native identity evidence.
        if reason in ('changed_window','thread_mismatch','thread_separator','thread_missing','thread_conflict'):
            self.call.log('route.local', reason=reason)
            return
        self.routine_steps=0
        self.failures += 1
        if self.pending or self.desired == ASTRA:
            return
        # A schema error before dispatch can be corrected on the current
        # worker once, even when Sol was selected for another problem.
        if reason == 'invalid_action' and not self.corrected_schema:
            self.corrected_schema = True
            self.call.log('route.local', reason=reason)
            return
        # A stale view can justify a Sol replan after repeated misses.
        # More model changes cannot restore old pixels or a lost editor.
        if reason in REFRESH and (self.failures == 1 or self.current==SOL):
            self.call.log('route.local', reason=reason)
            return
        if not self.boosted:
            self.base = self.current
        self.boosted = self.recovering = True
        self.desired = SOL if self.current == TERRA else ASTRA
        self.due = now
        self.poll(now)

    def update(self, model, now):
        self.serial += 1
        self.latest = 'gp_route_' + str(self.serial)
        self.pending = (model, now)
        self.call.send(dict(type='session.update', event_id=self.latest,
                            session=dict(delegation=dict(type='responses', responses=dict(model=model)))))
        self.call.log('route.request', target=short_name(model).lower())

    def poll(self, now):
        if self.call.stop.is_set():
            return
        if self.pending:
            if now - self.pending[1] >= 4:
                self.freeze('timeout')
            return
        if not self.frozen and now >= self.due and self.desired != self.current:
            self.update(self.desired, now)

    def freeze(self, reason):
        self.frozen, self.pending = True, None
        self.call.log('route.paused', reason=reason)
        self.call.report('route', 'Auto paused')

    def event(self, event, now):
        if event.get('type') not in ('session.updated', 'error', 'session.error'):
            return False
        err = event.get('error') or {}
        key = err.get('client_event_id') or event.get('client_event_id')
        if not key or key != self.latest:
            # A validation failure for a superseded configuration must not
            # roll back the more recent request or close its session.
            if (err.get('code') == 'responses_validation_failed' and isinstance(key, str)
                    and re.fullmatch(r'gp_route_[1-9][0-9]{0,8}', key)
                    and int(key.split('_')[-1]) < self.serial):
                self.call.log('route.paused', reason='superseded')
                return True
            return False
        if event['type'] == 'session.updated':
            if self.pending:
                model = event.get('session', {}).get('delegation', {}).get('responses', {}).get('model')
                if model != self.pending[0]:
                    self.freeze('invalid_event')
                else:
                    self.current, self.pending = model, None
                    self.call.log('route.applied', target=short_name(model).lower())
                    label = short_name(model)
                    self.call.report('route', label + ' fixed' if self.frozen else 'Auto · ' + label)
                    self.poll(now)
            return True
        # Validation can fail even after session.updated. Repair once with
        # the original negotiated settings, without recreating any work.
        validation = err.get('code') == 'responses_validation_failed'
        if self.repair or (not validation and err.get('code') not in
                           ('invalid_request_error','unsupported_value','invalid_value','model_not_found')):
            return False
        self.freeze('rejected')
        if validation:
            self.update(TERRA, now)
            self.repair = self.latest
        return True
