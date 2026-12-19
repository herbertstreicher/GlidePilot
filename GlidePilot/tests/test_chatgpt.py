"""Tests for subscription routing. No connection or real sign-in is required."""
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import patch

import chatgpt_cli as cli
from core import parse_action
from providers import Cancelled, CHATGPT_ROUTE, ProviderConfig, generate, validate_config


def encoded(*events):
    return b"\n".join(json.dumps(event).encode() for event in events)


class ChatGPTTests(unittest.TestCase):
    def setUp(self):
        self.cfg = ProviderConfig(CHATGPT_ROUTE)
        self.stop = threading.Event()

    def test_no_endpoint_or_key(self):
        for cfg in [ProviderConfig(CHATGPT_ROUTE, api_key="test"),
                    ProviderConfig(CHATGPT_ROUTE, endpoint="https://example.org")]:
            with self.assertRaises(ValueError):
                validate_config(cfg)

    def test_no_environment_credentials(self):
        keys = {"CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL",
                "CODEX_ACCESS_TOKEN", "ANTHROPIC_API_KEY", "CODEX_HOME"}
        with patch.dict(os.environ, {k: "test" for k in keys}):
            self.assertFalse(keys.intersection(cli.cli_environment()))

    def test_reject_api_login(self):
        status = subprocess.CompletedProcess([], 0, b"", b"Logged in using an API key")
        with patch.object(cli, "executable", return_value="/fake/codex"), \
                patch.object(cli.subprocess, "run", return_value=status), \
                patch.object(cli.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "ChatGPT sign-in"):
                generate(self.cfg, "task", b"abc", self.stop)
            launch.assert_not_called()

    def test_valid_result(self):
        result = {"kind":"done","risk":"routine","reason":"observed","text":"blue green red"}
        body = encoded({"type":"item.completed","item":{"type":"agent_message","text":json.dumps(result)}},
                       {"type":"turn.completed"})
        self.assertEqual(parse_action(cli.parse_reply(body)).text, result["text"])

    def test_discard_tools_and_incomplete_replies(self):
        for kind in ("command_execution","mcp_tool_call","file_change","web_search","agent_message"):
            with self.subTest(kind=kind), self.assertRaises(RuntimeError):
                cli.parse_reply(encoded({"type":"item.completed","item":{"type":kind,"text":"test"}}))

    def test_cancel_before_start(self):
        self.stop.set()
        with patch.object(cli, "executable") as exe, self.assertRaises(Cancelled):
            generate(self.cfg, "test", b"abc", self.stop)
        exe.assert_not_called()

    def test_restricted_run_and_image_cleanup(self):
        paths = []
        def reply(input, timeout):
            args = launch.call_args.args[0]
            image = Path(args[args.index("--image")+1])
            paths.append(image)
            self.assertEqual(image.read_bytes(), b"jpeg")
            self.assertIn(b"test prompt", input)
            self.assertNotIn("test prompt", args)
            self.assertIn('forced_login_method="chatgpt"', args)
            self.assertEqual(args[args.index("--sandbox")+1], "read-only")
            for flag in ("--ephemeral","--ignore-user-config","shell_tool","computer_use","apps"):
                self.assertIn(flag, args)
            return encoded({"type":"item.completed","item":{"type":"agent_message","text":"ok"}},
                           {"type":"turn.completed"}), b""
        with patch.object(cli, "executable", return_value="/fake/codex"), \
                patch.object(cli, "verify_login"), patch.object(cli.subprocess, "Popen") as launch:
            proc = launch.return_value.__enter__.return_value
            proc.returncode = 0
            proc.communicate.side_effect = reply
            self.assertEqual(generate(self.cfg, "test prompt", b"jpeg", self.stop),"ok")
        self.assertFalse(paths[0].parent.exists())
