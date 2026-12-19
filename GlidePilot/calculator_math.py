"""Parse one spoken calculation without needing a command verb or a model-formatted string."""
from decimal import Decimal, DecimalException
import operator
import re

SMALL = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS = 'twenty thirty forty fifty sixty seventy eighty ninety'.split()
OPERATORS = {
    'multiplied by':'*','multiply by':'*','times':'*','by':'*','x':'*','×':'*','*':'*',
    'plus':'+','added to':'+','+':'+','minus':'-','subtract':'-','−':'-','-':'-',
    'divided by':'/','divide by':'/','over':'/','÷':'/','/':'/',
}
OP = re.compile(r'(?<![a-z])('+'|'.join(map(re.escape,OPERATORS))+r')(?![a-z])')
PREFIX = re.compile(
    r"^(?:(?:okay|ok|please|now|then|and|next|try|do|what is|what's|how much is|how about|"
    r"can you|could you|work out|calculate|compute|give me|the result of|"
    r"(?:open|use|using|in|on)(?: the)? calculator|calculator|multiply|divide) )+")

def number(text):
    text=text.strip()
    if re.fullmatch(r'-?[0-9]{1,15}(?:\.[0-9]{1,10})?',text): return text
    words=text.split()
    if not words: return ''
    total=0
    if len(words)>=2 and words[1]=='hundred' and words[0] in SMALL[1:10]:
        total=100*SMALL.index(words[0])
        words=words[2:]
        if not words: return str(total)
        if words[0]=='and': words=words[1:]
    if len(words)==1 and words[0] in SMALL: return str(total+SMALL.index(words[0]))
    if words and words[0] in TENS and (len(words)==1 or len(words)==2 and words[1] in SMALL[1:10]):
        return str(total+10*(TENS.index(words[0])+2)+(SMALL.index(words[1]) if len(words)==2 else 0))
    return ''

def spoken_expression(text):
    if not isinstance(text,str) or len(text)>800: return ''
    t=text.casefold().strip(' .?!,').replace('’',"'")
    t=re.sub(r'(?<=[a-z])-(?=[a-z])',' ',t)
    t=' '.join(t.replace(',',' ').split())
    t=re.sub(r' (?:in|on|using) (?:the )?calculator$| (?:please|equals|equal)$','',t)
    t=PREFIX.sub('',t).rstrip(' =')
    if t.startswith('negative '): t='-'+t[9:]
    for match in OP.finditer(t):
        left,right=number(t[:match.start()]),number(t[match.end():])
        if left and right:
            return left+OPERATORS[match[1]]+right
    return ''

def integer_answer(value):
    """A cross-check for the display only. The calculation still runs in the native app."""
    m=re.fullmatch(r'(-?[0-9]+(?:\.[0-9]+)?)([-+*/])([0-9]+(?:\.[0-9]+)?)',value)
    if not m: return None
    try:
        result={'+':operator.add,'-':operator.sub,'*':operator.mul,'/':operator.truediv}[m[2]](Decimal(m[1]),Decimal(m[3]))
        if result==result.to_integral_value() and 0<=result<10**15: return str(int(result))
    except DecimalException:
        pass
    return None
