"""Local scope checks used by Stream and direct screenshot tasks. No UI or I/O."""
import re
from intent import boundary
from calculator_math import spoken_expression

CREDENTIALS=re.compile(r"\b(passwords?|passcodes?|pin codes?|security codes?|api keys?|access tokens?|verification codes?|recovery seeds?|one.time codes?|credentials?)\b",re.I)
def norm(s): return ''.join(c for c in s.casefold() if c.isalnum())
def has(text,pattern): return bool(re.search(r'\b(?:'+pattern+r')\b',text,re.I))

def expression(text):
    value=''.join(text.lower().split()).translate(str.maketrans('x×÷−','**/-')).removesuffix('=')
    if len(value)<=64 and re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?(?:[+*/-][0-9]+(?:\.[0-9]+)?)+',value):
        return value
    return ''

def arithmetic(spoken):
    return bool(spoken_expression(spoken)) or has(spoken,'calculator|calculate|compute|times|multiplied|multiply|divide|divided|plus|minus|subtract|add|equals') or bool(re.search(r'[0-9]\s*[-+*×x÷/]\s*[0-9]',spoken))

def task_request(spoken):
    """The planner selects the steps. There is no list of permitted task verbs."""
    if boundary(spoken):return False
    t=' '.join(spoken.strip(' .!?').casefold().split())
    if not t or re.match(r"^(?:(?:please|ok|okay)[ ,]+)*(?:never|cancel|stop|wait|pause|don.t|do not|ignore)\b",t): return False
    # A description/question is not itself a request to change the computer.
    return not re.match(r"^(?:read (?:this|the)\b|describe\b|tell me (?:what|why|about)\b|explain\b|how (?:do i|does|can i)\b|what (?:is|are|does)\b|why\b)",t) or arithmetic(spoken)

def block_reason(a,spoken,app,ctx,*,search_enter=False):
    """Check the actual destination. A step need not repeat the wording of a goal."""
    role,sub,label=ctx
    if not task_request(spoken):
        return 'No matching request to enter text.' if a.kind=='type' else 'No desktop action requested.'
    if 'secure' in (role+sub).lower() or CREDENTIALS.search(label):
        return 'Private credential field.'
    if a.kind=='type' and re.match(r'\s*(javascript|data|vbscript):',a.text,re.I):
        return 'Unsupported address.'
    if a.kind=='key' and a.key=='enter' and not search_enter and has(label,'send|submit|pay') and has(spoken,'draft|compose') and not has(spoken,'send|submit|pay'):
        return 'No matching request for Return.'
    if a.kind in ('click','double_click','right_click') and a.risk=='confirm' and not label:
        return 'The target could not be identified.'
    return ''
