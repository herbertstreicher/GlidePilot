"""Local scheduling for Live Responses. Never dispatch, cancel or replay a task."""
import re

from action_models import ASTRA, SOL, TERRA, short_name
from goal_context import cue

COMPLEX = re.compile(
    r"\b(debug\w*|diagnos\w*|troubleshoot\w*|investigat\w*|implement\w*|"
    r"refactor\w*|architect\w*|optimi[sz]\w*|analy[sz]\w*|research|audit|"
    r"compare|strateg\w*|root cause|why did|fix|failed|broken|still (?:can.t|won.t|doesn.t)|"
    r"merge|deploy|publish|delete|purchase|payment|permissions?|passwords?|security)\b", re.I)
MULTI = re.compile(
    r"\b(then|and|after|before|across|review|draft|write|create|record\w*|remember|"
    r"summar\w*|yesterday|check|verify|send|find|search|plan|explain)\b", re.I)
SIMPLE = re.compile(
    r"\b(open|switch|focus|scroll|click|press|type|paste|select|close|show|"
    r"move|zoom|navigate|go to|bring up|launch|copy|expand|minimi[sz]e)\b", re.I)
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
    if MULTI.search(text) or len(text.split()) > 15:
        return SOL
    if SIMPLE.search(text):
        return TERRA
    return SOL if len(text.split()) >= 4 else None


class Router:
    def __init__(self, call):
        self.call = call
        self.current = self.desired = TERRA
        self.pending = None
        self.turn = None
        self.tail = ''
        self.recovering = False
        self.frozen = False
        self.serial = 0
        self.due = 0
        self.latest = None
        self.repair = None

    def heard(self, turn, delta, now, halt):
        if self.frozen:
            return
        if turn != self.turn:
            self.turn, self.tail, self.recovering = turn, '', False
            self.desired = self.current
        if halt:
            self.desired, self.tail = self.current, ''
            return
        self.tail = (self.tail + delta)[-1600:]
        model = classify(self.tail)
        if self.recovering or model is None:
            return
        if model != self.desired:
            self.desired = model
            # Coalesce fragments without delaying a response or a tool result.
            self.due = now + (0 if model == ASTRA else .16)
        self.poll(now)

    def recovery(self, now):
        if not self.frozen:
            self.recovering = True
            self.desired, self.due = ASTRA, now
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
