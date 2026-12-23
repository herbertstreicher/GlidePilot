"""Private, single-user Unix socket for the stdio adapter and the running app."""
import json
import os
from pathlib import Path
import socket
import stat

MAX_REQUEST = 128 * 1024
MAX_RESPONSE = 8 * 1024 * 1024
RESPONSE_TIMEOUT = 50  # seconds, including desktop setup and the reply


def endpoint(create=False):
    folder = Path.home()/'.glidepilot-mcp'
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError
    return str(folder/'control.sock')


def check_peer(sock):
    # macOS has getpeereid(3), even on Python builds without socket.getpeereid.
    if hasattr(socket, 'SO_PEERCRED'):
        import struct
        _, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    else:
        import ctypes as c
        uid_out, gid_out = c.c_uint(), c.c_uint()
        if c.CDLL(None).getpeereid(sock.fileno(), c.byref(uid_out), c.byref(gid_out)):
            raise PermissionError
        uid = uid_out.value
    if uid != os.getuid():
        raise PermissionError


def frame(obj):
    return json.dumps(obj, separators=(',', ':'), allow_nan=False).encode() + b'\n'


def receive(reader, limit):
    line = reader.readline(limit + 1)
    if len(line) > limit or not line.endswith(b'\n'):
        raise ConnectionError
    return json.loads(line)
