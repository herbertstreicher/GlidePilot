"""One local client per bridge. Approval mode is set by the Mac panel only."""
import fcntl
import os
import re
import secrets
import select
import socket
import threading
import time
from mcp_tools import check, result
from mcp_wire import MAX_REQUEST, MAX_RESPONSE, check_peer, endpoint, frame, receive

PAIR_SECONDS = 90
IDLE_SECONDS = 600


class Bridge:
    def __init__(self, factory, *, auto_approve=False):
        self.factory = factory
        self.auto_approve = auto_approve is True
        self.stop = threading.Event()
        self.approved = threading.Event()
        self.peer = self.controller = None
        self.label = self.code = self.last_tool = ''
        self.note = 'MCP server stopped.'
        self.thread = threading.Thread(target=self.serve, name='GlidePilot MCP', daemon=True)

    def start(self):
        self.path = endpoint(create=True)
        self.lock = open(self.path+'.lock', 'a')
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.path.lexists(self.path):
                os.unlink(self.path)
            with_socket = socket.socket(socket.AF_UNIX)
            self.listener = with_socket
            with_socket.bind(self.path)
            os.chmod(self.path, 0o600)
            with_socket.listen(1)
            with_socket.settimeout(.2)
            self.thread.start()
        except Exception:
            if hasattr(self, 'listener'):
                self.listener.close()
            self.lock.close()
            raise

    def approve(self, code):
        if self.code and code == self.code and not self.stop.is_set():
            self.approved.set()

    def cancel(self):
        self.stop.set()
        if self.peer:
            try:
                self.peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def monitor(self, conn):
        # EOF, process exit or MCP cancellation interrupt even a pending
        # permission dialog. Never consume the worker's next request here.
        while not self.stop.wait(.08):
            try:
                if select.select([conn], [], [], 0)[0] and not conn.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT):
                    break
            except (BlockingIOError, TimeoutError):
                continue
            except (OSError, ValueError):
                break
        self.stop.set()

    def serve(self):
        try:
            while not self.stop.is_set():
                try:
                    conn, _ = self.listener.accept()
                except TimeoutError:
                    continue
                with conn:
                    self.peer = conn
                    check_peer(conn)
                    self.listener.close()
                    conn.settimeout(5)
                    with conn.makefile('rb') as reader:
                        self.session(conn, reader)
                break
        except (OSError, ValueError, RecursionError, TypeError):
            self.note = 'MCP client disconnected.'
        except Exception:
            self.note = 'MCP session stopped. Check permissions and reconnect.'
        finally:
            self.cancel()
            try:
                if self.controller:
                    self.controller.close()
            finally:
                self.listener.close()
                try:
                    os.unlink(self.path)
                except FileNotFoundError:
                    pass
                self.lock.close()

    def session(self, conn, reader):
        req = receive(reader, MAX_REQUEST)
        if (not isinstance(req, dict) or req.get('name') != 'desktop_connect'
                or req.get('arguments') != {} or not isinstance(req.get('client'), str)
                or self.stop.is_set()):
            return
        self.label = re.sub('[^a-zA-Z0-9 ._-]', '', req['client'][:36]) or 'MCP client'
        # The listener already verified the peer UID. Never trust a client
        # name or request argument to select the approval mode.
        if self.auto_approve:
            self.approved.set()
        else:
            self.code = f'{secrets.randbelow(1000000):06d}'
        conn.sendall(frame(self.status()))
        conn.settimeout(3)
        threading.Thread(target=self.monitor, args=(conn,), daemon=True).start()
        last = time.monotonic()
        while not self.stop.is_set():
            if time.monotonic()-last > (IDLE_SECONDS if self.approved.is_set() else PAIR_SECONDS):
                self.note = 'MCP access expired.'
                return
            if not select.select([conn], [], [], .15)[0]:
                continue
            req = receive(reader, MAX_REQUEST)
            name, args = req['name'], req['arguments']
            check(name, args)
            if name == 'desktop_disconnect':
                conn.sendall(frame(result('Disconnected.')))
                return
            if name in ('desktop_status','desktop_connect'):
                out = self.status()
            elif not self.approved.is_set():
                out = result('Approval pending in GlidePilot. No desktop access.', True)
            else:
                if not self.controller:
                    self.controller = self.factory(self.stop)
                self.last_tool = name
                try:
                    out = self.controller.call(name, args)
                except Exception:
                    out = result('Action failed or uncertain. Inspect the current state before continuing.', True)
                last = time.monotonic()
            if self.stop.is_set():
                return
            data = frame(out)
            if len(data) > MAX_RESPONSE:
                data = frame(result('Result too large. Request a smaller view.', True))
            conn.sendall(data)

    def status(self):
        if self.approved.is_set():
            return result('Connected. Exclusive desktop access enabled. Disconnect when finished.')
        return result(f'Pending. Ask the user to compare {self.code} in GlidePilot and click Allow. '
                      'Do not approve through automation. Check desktop_status after approval.')
