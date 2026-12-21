"""Allowlisted text for optional local troubleshooting. No media or API envelopes."""
import json
import re
from host import DATA
import local_flags

PREFERENCE = DATA / 'detailed-logs.txt'


def enabled():
    return local_flags.enabled(PREFERENCE)


def save(on):
    local_flags.save(PREFERENCE, on)


# Only these fields can add free text to the event journal.
FIELDS = {
    'transcript.message': ('message',),
    'panel.message': ('message',),
    'backend.message': ('message',),
    'api.error': ('message',),
    'tool.received': ('arguments',),
    'action.result': ('message',),
    'tool.returned': ('output',),
}
PRIVATE = re.compile(r'(?i)^(?:authorization|cookie|set-cookie|password|passcode|api[_ -]?key|'
                     r'(?:access|refresh|identity|session|auth|id)[_ -]?token|token|secret|'
                     r'client[_ -]?secret|image_url|input_image|input_audio|audio|base64)$')
CREDENTIAL = re.compile(
    r'(?i)\b(?:sk-[\w-]+|basic\s+[A-Za-z0-9+/]{16,}={0,2}|bearer\s+[^\s"\',;]+|eyJ[\w-]+\.[\w-]+\.[\w-]+)'
    r'|\b(?:password|passcode|api[ _-]?key|access[ _-]?token|refresh[ _-]?token|'
    r'client[ _-]?secret|authorization|cookie|token|secret)["\']?\s*(?:[:=]|\bis\b)\s*[^\n]+'
    r'|data:(?:image|audio)/[^\s"\']+', re.ASCII)


def clean(value, secret):
    if isinstance(value, dict):
        return {clean(k, secret): '[redacted]' if PRIVATE.fullmatch(k) else clean(v, secret)
                for k,v in value.items()}
    if isinstance(value, list):
        return [clean(v, secret) for v in value]
    if isinstance(value, str):
        if secret:
            value = value.replace(secret, '[redacted]')
        return CREDENTIAL.sub('[redacted]', value)
    return value if type(value) in (int,float,bool) else None


def fields(event, values, secret):
    result = {}
    for key in FIELDS.get(event, ()):
        value = values.get(key)
        if not isinstance(value, str) or not value:
            continue
        if key in ('arguments','output'):
            try:
                value = json.loads(value)
            except (ValueError, RecursionError):
                pass  # Preserve malformed arguments for diagnosis.
        result[key] = clean(value, secret)
    return result


def tool_text(event):
    """Extract only text produced for the function output, never an image part."""
    output = event.get('item',{}).get('output')
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        return next((part.get('text') for part in output
                     if isinstance(part,dict) and part.get('type')=='input_text'),None)
