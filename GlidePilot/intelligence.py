"""Local scheduling for Live Responses. Never dispatch, cancel or replay a task."""
import re

from action_models import ASTRA, SOL, TERRA, short_name
from goal_context import cue

COMPLEX = re.compile(
    r"\b(debug\w*|diagnos\w*|troubleshoot\w*|investigat\w*|implement\w*|"
    r"refactor\w*|architect\w*|optimi[sz]\w*|analy[sz]\w*|research|audit|"
    r"compare|strateg\w*|root cause|why did|fix|failed|broken|still (?:can.t|won.t|doesn.t)|"
    r"merge|deploy|publish|delete|purchase|payment|permissions?|passwords?|security)\b", re.I)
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


def classify(text):
    """None leaves the current task's model in place during incomplete speech."""
    text = text.strip()
    if not text or FOLLOW.fullmatch(text) or cue(text) in ('reaffirm','stop','mute','clip_end','question'):
        return None
    if COMPLEX.search(text) or len(text.split()) >= 45:
        return ASTRA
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

    def heard(self, turn, delta, now, halt):
        if self.frozen:
            return
        if turn != self.turn:
            self.turn, self.tail, self.recovering = turn, '', False
            self.inherited = self.desired = self.current
            self.failures = 0
        if halt:
            self.desired, self.tail = self.current, ''
            return
        self.tail = (self.tail + delta)[-1600:]
        model = classify(self.tail)
        if self.recovering:
            return
        if model is None:
            # In particular an unfinished "please go ahead with it" must
            # not leave a speculative downgrade queued.
            self.desired = self.inherited
            return
        # Keep a complex clarification on its existing worker until a
        # concrete new command. Never bounce on every streaming fragment.
        if (self.inherited != TERRA and model == TERRA and
                not SIMPLE.search(self.tail) and cue(self.tail) == 'followup'):
            self.desired = self.inherited
            return
        if model != self.desired:
            self.desired = model
            # Coalesce fragments without delaying a response or a tool result.
            self.due = now + (0 if model == ASTRA else .16)
        if model == TERRA and self.inherited != TERRA and not SIMPLE.search(self.tail):
            self.due = now + .4
        self.poll(now)

    def recovery(self, now, reason):
        # Count evidence from the current speech turn only. Never run a tool,
        # repeat an input, or climb two levels on an unacknowledged switch.
        if self.frozen or self.call.stop.is_set():
            return
        self.failures += 1
        if self.pending or self.desired == ASTRA:
            return
        if (self.failures == 1 and reason in ('invalid_action', 'changed_pixels', 'stale_frame')
                and self.current == self.desired == TERRA):
            self.call.log('route.local', reason=reason)
            return
        self.recovering = True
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
