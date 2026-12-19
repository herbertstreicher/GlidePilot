"""Settings are per Windows user. Only the explicit Save key action writes a credential."""
import winreg
import win32cred
import pywintypes

TARGET = 'GlidePilot/OpenAI'


def timer(minutes, choices, default):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\GlidePilot') as key:
        if minutes is not None:
            if type(minutes) is not int or minutes not in choices:
                raise ValueError('Unsupported session length')
            winreg.SetValueEx(key, 'SessionMinutes', 0, winreg.REG_DWORD, minutes)
            return minutes
        try:
            value, _ = winreg.QueryValueEx(key, 'SessionMinutes')
        except FileNotFoundError:
            return default
        return value if value in choices else default


def read_key():
    try:
        item = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC)
        blob=item['CredentialBlob']
        return blob if isinstance(blob,str) else blob.decode('utf-16-le')
    except (pywintypes.error, UnicodeError):
        return ''


def write_key(value):
    if not value:
        try:
            win32cred.CredDelete(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error as exc:
            if exc.winerror != 1168:
                raise
        return
    win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC,TargetName=TARGET,
                            UserName='OpenAI',CredentialBlob=value,
                            Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)
