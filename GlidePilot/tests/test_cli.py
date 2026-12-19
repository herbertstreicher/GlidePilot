import os, stat, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from providers import claude_subscription, Cancelled

SCRIPT='''#!/usr/bin/env python3
import json, os, sys, time
if "--tools" not in sys.argv or sys.argv[sys.argv.index("--tools")+1] != "":
    sys.exit(10)
if "--restricted" not in sys.argv or "--strict-mcp-config" not in sys.argv:
    sys.exit(11)
if "ANTHROPIC_API_KEY" in os.environ:
    sys.exit(12)
line=json.loads(sys.stdin.readline())
c=line["message"]["content"]
if c[0]["type"]!="text" or c[1]["source"]["data"]!="YWJj":
    sys.exit(13)
if c[0]["text"]=="block":
    time.sleep(15)
msg=json.dumps({"kind":"done","risk":"routine","reason":"fake","text":"Mock response"})
print(json.dumps({"type":"assistant","message":{"content":[{"type":"text","text":msg}]}}))
print(json.dumps({"type":"result","result":msg,"is_error":False}))
'''
class CLIAdapterTests(unittest.TestCase):
    def test_stream_and_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            command=Path(folder)/"claude"
            command.write_text(SCRIPT);command.chmod(stat.S_IXUSR|stat.S_IRUSR|stat.S_IWUSR)
            with patch("providers.resolve_cli",return_value=str(command)),patch.dict(os.environ,{"ANTHROPIC_API_KEY":"test-key"}):
                out=claude_subscription("task","YWJj","sonnet",threading.Event())
                self.assertIn("Mock response",out)
    def test_process_cancellation(self):
        with tempfile.TemporaryDirectory() as folder:
            command=Path(folder)/"claude"
            command.write_text(SCRIPT);command.chmod(0o700)
            stop=threading.Event()
            timer=threading.Timer(.3,stop.set);timer.start()
            t=time.monotonic()
            try:
                with patch("providers.resolve_cli",return_value=str(command)):
                    with self.assertRaises(Cancelled):claude_subscription("block","YWJj","sonnet",stop)
            finally:
                timer.cancel()
            self.assertLess(time.monotonic()-t,5)
if __name__=="__main__": unittest.main()
