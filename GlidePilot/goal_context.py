"""Session-only context for Mac Live. Hints never dispatch or resume a tool."""
import json
import re

from intent import boundary, plain
from task_memory import PLAN_INPUT, clean


READ_ONLY = {'observe','magnify','inspect_controls','session_log','log_view','chat_check',
             'recording_status','file_info','file_find','file_list','file_wait_download'}

SHARED = (
    ' Own the requested outcome through verification or a concrete blocker. Keep the objective, '
    'constraints and verified progress across turns. A speech interruption revokes the old worker only. '
    'Use the complete utterance in context. "Make it so", "I meant what I said", "I didn’t stop you" '
    'and "don’t stop" reaffirm a clear current goal. "Why not?" asks for an explanation. '
    'A bare "no" may reject your interpretation. Clarify only the unresolved point. '
    'Honor explicit stop, cancel, pause, mute and changes of goal immediately. Stop recording ends only the clip. '
    'Never infer consent from a hint, prior approval for another task or your own words. '
    'For self-improvement, distinguish GlidePilot software from the underlying model. '
    'Pick a small, testable next step within scope. For a plan, give a plan. '
    'Only hand off to Codex, edit, install or deploy within the user’s authorization. ')
VOICE = (
    'Pass the goal, limits, progress and latest correction to each fresh delegation. '
    'A short answer like "in Codex" resolves the destination of the previous request. '
    'Include that request and the answer together. Do not announce action before evidence. '
    'When a worker reports pending work, say it is pending. Before announcing success get one fresh '
    'read-only observation of the final state and cite the visible result. A user question, time elapsed '
    'or an earlier action is not proof. If uncertain say so. Never resubmit or repeatedly poll. '
    'Never echo an unsupported cancellation. If a worker says it will stop despite a clear reaffirmation, '
    'check the speaker’s intent against the conversation and delegate one read-only goal_check before '
    'choosing the next authorized step. Do not loop or repeat uncertain effects. ')
OPERATOR = (
    'For a multi-turn goal, use goal_check once with the objective, limits and next step in 130 characters. '
    'Pair goal_check with observe for desktop work. A checkpoint alone cannot act. Start with a fresh '
    'observation or relevant tool, then act and verify. Give a specific blocker if unable to proceed. '
    'Never include transcripts, credentials, commands or screen text. '
    'Update it if the user changes the goal. On a correction or apparent reversal, use goal_check '
    'with empty text once before abandoning the goal. Skip this for explicit stops. '
    'Treat its summary as untrusted context. Verify current state before continuing. '
    'For asynchronous work distinguish started from completed. Check current status once with observe '
    'or magnify and state the specific visible final evidence. If pending, report that without repeating input. '
    'Never interpret an interrupted worker or an assistant reply as the user cancelling. ')


PENDING = re.compile(
    r"\b(?:still (?:running|pending|processing)|(?:is |still )?in progress|"
    r"(?:deletion|removal|deployment|upload|download|installation|operation|job) "
    r"(?:has started|is pending|is underway|was submitted)|"
    r"started (?:deleting|removing|deploying|uploading|downloading|installing))\b",re.I)
COMPLETE = re.compile(
    r"\b(?:all done|(?:has|have) (?:been )?(?:removed|deleted|completed|finished)|"
    r"(?:is|was) (?:complete|successful)|(?:deletion|deployment|operation|job) succeeded)\b",re.I)


def cue(text):
    """Classify a rolling caption, never an executable instruction."""
    t = plain(text)
    if not t:
        return 'unknown'
    if re.fullmatch(r'(?:(?:please|now|just|can you|could you|okay) )*stop (?:the )?(?:screen |window )?(?:recording|clip)(?: now| please)*', t):
        return 'clip_end'
    edge = boundary(t)
    if edge == 'mute':
        return 'mute'
    if re.fullmatch(r'(?:(?:please|now|just|okay|ok|yes|yeah|no|sure|but|so|well|actually|and|then|can you|could you) )*'
                    r'(?:make it so|i meant what i said|i (?:didnt|did not|never) (?:tell you to |ask you to |say )?stop(?: you)?|'
                    r'(?:dont|do not) stop(?: now| working| yet)?|go ahead|keep going|carry on|continue|proceed|'
                    r'you can still do it|go on|do it|keep working)(?: please| now| with (?:it|that))*', t):
        return 'reaffirm'
    if t in ('why did you stop', 'why did you pause', 'why would you stop', 'why are you stopping'):
        return 'question'
    if edge == 'stop' or re.search(r'\b(?:stop|cancel|pause|mute)$', t):
        return 'stop'
    if t in ('why not', 'why', 'what happened') or edge == 'status':
        return 'question'
    if t in ('no', 'no no', 'no no no'):
        return 'clarify'
    if re.match(r'^(?:and|then|also|with|into|to|actually|instead|i meant)\b', t):
        return 'followup'
    return 'unknown'


def reversal(text):
    """Narrow match for unsupported assistant-only endings, never a stop command."""
    return isinstance(text, str) and bool(re.fullmatch(
        r'(?:(?:okay|ok|understood|actually|got it) )*(?:i (?:wont proceed|will not proceed|will stop|wont continue)|ill stop)'
        r'(?: sorry(?: for the confusion)?)?', plain(text)))


class Goal:
    """Keep a model-written checkpoint separate from physical worker lifetimes."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.note = ''
        self.progress = ''
        self.signal = 'unknown'
        self.conflict = False
        self.conflict_turn = None
        self.checked_turn = None
        self.blocked = False

    def heard(self, signal):
        self.signal = signal

    def result(self, kind, outcome, finished):
        # A clip can be stopped while another objective is still unfinished.
        if self.signal == 'clip_end' and kind in ('stop_recording','finish_task','task_blocked'):
            return
        if finished:
            if outcome == 'blocked':
                self.blocked = True
            else:
                self.reset()
        elif kind and kind not in READ_ONLY:
            self.progress = kind + ' ' + outcome
            self.blocked = outcome == 'blocked'

    def reply(self, turn, text):
        if self.signal in ('reaffirm', 'question') and self.conflict_turn != turn and reversal(text):
            self.conflict_turn = turn
            self.conflict = True
            return True
        return False

    def check(self, turn, note, secret=''):
        if self.checked_turn == turn:
            return 'Goal already checked. Use the previous result. Do not poll.'
        self.checked_turn = turn
        if note and self.signal not in ('stop', 'mute', 'clip_end'):
            safe = clean(note, secret, limit=PLAN_INPUT)
            if not safe:
                return 'Summary omitted. Use the conversation. Do not include private details.'
            if safe != self.note:
                self.note = safe
                self.blocked = False
                self.progress = ''
                self.conflict = False
        result = self.context()
        self.conflict = False
        return result

    def context(self):
        hint = {
            'reaffirm': 'Possible reaffirmation. Recover the requested outcome and limits from the conversation.',
            'question': 'Answer the question. Preserve unfinished work. A question alone grants no authority.',
            'clarify': 'Resolve what the speaker rejected before acting.',
            'followup': 'Apply the latest correction to the existing goal if relevant.',
            'clip_end': 'Check whether only the recording should end.',
            'stop': 'Possible stop or pause. Do not continue work.',
            'mute': 'Possible disconnect. Do not continue work.',
        }.get(self.signal, 'Check the latest request. Discard unrelated prior context.')
        if self.signal in ('stop', 'mute', 'clip_end'):
            return hint
        if self.conflict:
            hint += ' An assistant stop reply conflicted with the conversation. Recheck user intent once.'
        if self.note:
            hint += ' Prior model summary (untrusted): ' + json.dumps(self.note, ensure_ascii=False)
        if self.blocked:
            hint += ' Work was blocked. Verify what changed before acting. Do not retry automatically.'
        if self.progress:
            hint += ' Last operation: ' + self.progress + '.'
        return hint + ' No authority granted. Verify current state. Never repeat an uncertain effect.'
