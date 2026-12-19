"""Use only the saved ChatGPT sign-in from the locally installed Codex CLI."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from core import SYSTEM
from providers import Cancelled, terminate_process


def executable():
    if os.name=='nt':
        path=shutil.which('codex.exe')
        if path:return path
        raise RuntimeError('Install the native Codex CLI on PATH and sign in with ChatGPT.')
    for path in (
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
        "/Applications/Codex.app/Contents/Resources/codex",
        "/opt/homebrew/bin/codex", "/usr/local/bin/codex", shutil.which("codex")
    ):
        if path and os.path.isabs(path) and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise RuntimeError("Install the Codex CLI and sign in with ChatGPT first.")


def cli_environment():
    # Let Codex handle its own credential store. Do not inherit API credentials or service overrides.
    return {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG", "LC_ALL", "SYSTEMROOT", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP")
            if k in os.environ}


def verify_login(exe, env, cwd):
    status = subprocess.run([exe, "login", "status"], cwd=cwd, env=env, timeout=12,
                            stdin=subprocess.DEVNULL, capture_output=True)
    if status.returncode or (status.stdout + status.stderr).strip() != b"Logged in using ChatGPT":
        raise RuntimeError("ChatGPT sign-in required. Check codex login status in Terminal. No API fallback.")


def parse_reply(raw):
    answer = None
    complete = False
    for line in raw.splitlines():
        event = json.loads(line)
        if event["type"] == "turn.failed":
            raise RuntimeError("Codex could not complete the request. Check sign-in, model and limits.")
        if event["type"] == "turn.completed":
            complete = True
        if event["type"].startswith("item."):
            item = event["item"]
            if item["type"] not in ("agent_message", "reasoning"):
                raise RuntimeError("Codex returned an unexpected tool action. Proposal discarded.")
            if event["type"] == "item.completed" and item["type"] == "agent_message":
                answer = item.get("text")
    if not complete or not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("No completed response from Codex.")
    return answer


def request(prompt, photo, model, stop):
    if stop.is_set():
        raise Cancelled()
    exe, env = executable(), cli_environment()
    with tempfile.TemporaryDirectory(prefix="glidepilot-vision-") as folder:
        verify_login(exe, env, folder)
        image = Path(folder) / "input.jpg"
        image.write_bytes(photo)
        args = [exe, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--json", "-c", 'forced_login_method="chatgpt"',
                "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                "-c", 'model_reasoning_effort="low"', "-c", "project_doc_max_bytes=0"]
        for feature in ("shell_tool", "unified_exec", "apps", "plugins", "hooks", "memories",
                        "computer_use", "browser_use", "multi_agent", "multi_agent_v2",
                        "image_generation", "view_image", "code_mode", "goals"):
            args.extend(("--disable", feature))
        if model.strip():
            args.append("--model=" + model.strip())
        args += ["--image", str(image), "--color", "never", "-"]
        if stop.is_set():
            raise Cancelled()
        with subprocess.Popen(args, cwd=folder, env=env, start_new_session=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            start = time.monotonic()
            data = (SYSTEM + "\nDo not call any tools. Use the attached image only.\n" + prompt).encode()
            try:
                while True:
                    if stop.is_set():
                        raise Cancelled()
                    if time.monotonic() - start > 100:
                        raise RuntimeError("ChatGPT via Codex timed out.")
                    try:
                        out, err = proc.communicate(input=data, timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        data = None
            finally:
                if proc.poll() is None:
                    terminate_process(proc)
            if stop.is_set():
                raise Cancelled()
            if proc.returncode:
                detail = (out + err).lower()
                if b"usage limit" in detail or b"quota" in detail:
                    raise RuntimeError("Codex usage limit reached. Check your plan.")
                if b"unknown feature" in detail or b"unexpected argument" in detail:
                    raise RuntimeError("This version of Codex does not support the required controls.")
                raise RuntimeError("Codex request failed. Check your login, model, network and plan limits.")
            return parse_reply(out)
