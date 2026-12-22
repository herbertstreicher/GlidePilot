"""Device-local action model choice. Live audio/video is configured separately."""
import os
from pathlib import Path
import re
import tempfile

import host

ASTRA='gpt-6.3-astra'
SOL='gpt-6.2-sol'
TERRA='gpt-6.1-terra'
LUNA='gpt-6-luna'
DEFAULT=LUNA if host.WINDOWS else ASTRA
INTELLIGENCE=(TERRA,SOL,ASTRA)
AUTO='auto'
LABELS={AUTO:'Auto',TERRA:'GPT-6.1 Terra',SOL:'GPT-6.2 Sol',ASTRA:'GPT-6.3 Astra',LUNA:'GPT-6 Luna'}
CHOICES=(ASTRA,TERRA,LUNA) if host.WINDOWS else INTELLIGENCE
MENU_CHOICES=CHOICES if host.WINDOWS else (AUTO,*CHOICES)
PREFERENCE=host.DATA/'action-model.txt'


def short_name(model):
    return LABELS[model].split()[-1] if model in LABELS else 'Custom'


def selected():
    override=os.getenv('GLIDEPILOT_ACTION_MODEL','')
    if re.fullmatch(r'gpt-[A-Za-z0-9._-]{1,64}',override):
        return override
    try:
        if not PREFERENCE.is_file() or PREFERENCE.is_symlink():return DEFAULT
        with PREFERENCE.open('r',encoding='ascii') as src:
            model=src.read(80).strip()
            return model if model in MENU_CHOICES else DEFAULT
    except (OSError,UnicodeError):
        return DEFAULT


def save(model):
    # Overrides can select experimental models but must never seed a preference.
    if model not in MENU_CHOICES:raise ValueError('Unsupported menu model')
    folder=PREFERENCE.parent
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=folder,encoding='ascii',delete=False) as tmp:
        try:
            tmp.write(model+'\n')
            tmp.close()
            os.replace(tmp.name,PREFERENCE)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
