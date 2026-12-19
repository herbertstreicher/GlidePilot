"""Official APIs and an opt-in, locally installed Claude CLI route."""
from __future__ import annotations
import base64, json, os, shutil, signal, subprocess, tempfile, threading, time
import urllib.request, urllib.error, urllib.parse
from dataclasses import dataclass
from pathlib import Path
from core import SYSTEM

@dataclass(frozen=True)
class ProviderConfig:
    route: str
    model: str = ""
    endpoint: str = ""
    api_key: str = ""

COMPAT_ROUTE = "LM Studio / Ollama / OpenAI-compatible"
OLLAMA_ROUTE = "Ollama (local)"
STUDIO_ROUTE = "LM Studio (local)"
LOCAL_ROUTES = {OLLAMA_ROUTE, STUDIO_ROUTE}
CHATGPT_ROUTE = "ChatGPT via Codex"
ROUTES = {
    CHATGPT_ROUTE: ("", "", ""),
    STUDIO_ROUTE: ("", "http://127.0.0.1:1234/v1", ""),
    OLLAMA_ROUTE: ("", "http://127.0.0.1:11434/api", ""),
    "Claude subscription (CLI)": ("sonnet", "", ""),
    COMPAT_ROUTE: ("", "http://127.0.0.1:1234/v1", ""),
    "Anthropic API": ("", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "Google Gemini API": ("", "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY"),
    "OpenAI API": ("", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "Demo (no desktop actions)": ("", "", ""),
}
CLI_ROUTE = "Claude subscription (CLI)"
DEMO_ROUTE = "Demo (no desktop actions)"

class Cancelled(Exception): pass

def checked_base(url: str) -> str:
    p = urllib.parse.urlparse(url)
    if (p.username is not None or p.query or p.fragment or not p.hostname
            or any(ord(c) < 33 for c in url) or chr(92) in url or p.port == 0):
        raise ValueError("Use a base URL without userinfo, query or fragment.")
    if p.scheme=="https": return url.rstrip("/")
    if p.scheme=="http" and p.hostname in {"127.0.0.1","localhost","::1"}: return url.rstrip("/")
    raise ValueError("Remote providers require HTTPS; plain HTTP is permitted only on loopback.")

def is_loopback(url):
    return urllib.parse.urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}


def validate_config(cfg):
    if cfg.route not in ROUTES:
        raise ValueError("Unknown provider.")
    if cfg.route == DEMO_ROUTE:
        return
    if cfg.route == CHATGPT_ROUTE:
        from chatgpt_cli import executable
        if cfg.api_key or cfg.endpoint:
            raise ValueError("ChatGPT via Codex requires the saved login and accepts no API key or endpoint.")
        executable()
        return
    if cfg.route == CLI_ROUTE:
        resolve_cli()
        return
    if not cfg.model.strip():
        raise ValueError("Choose a vision model first.")
    base = checked_base(cfg.endpoint)
    if cfg.route in LOCAL_ROUTES:
        local_url(cfg.route, base)
    _, default, env = ROUTES[cfg.route]
    if env:
        if base != default:
            raise ValueError("Use the official endpoint or configure a separate compatible route.")
        if not (cfg.api_key or os.environ.get(env)):
            raise ValueError(f"Enter an API key or set {env}.")


def post_json(url: str, payload: dict, headers: dict, stop: threading.Event, timeout=75) -> dict:
    if stop.is_set():
        raise Cancelled()
    result = exchange(url, payload, headers, timeout)
    if stop.is_set():
        raise Cancelled()
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def exchange(url, payload=None, headers=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data, {"Content-Type": "application/json", **(headers or {})})
    handlers = [NoRedirect()]
    if is_loopback(url):
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as res:
            raw = res.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("Model server returned an oversized response.")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError(f"HTTP {exc.code} from model server. Check the endpoint, access and model.") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise ValueError("Cannot reach the model server. Check that it is running and the port is correct.") from exc
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("Expected a JSON response. Check the server address.") from None


def local_url(provider, address=""):
    base = checked_base(address.strip() or ROUTES[provider][1])
    u = urllib.parse.urlsplit(base)
    if (u.scheme not in ("http", "https") or u.hostname not in ("127.0.0.1", "localhost", "::1")
            or u.username is not None or u.query or u.fragment or not u.port
            or u.path not in ("", "/v1", "/api") or "\\" in base):
        raise ValueError("Use a loopback address with a port for a local model.")
    host = "[::1]" if u.hostname == "::1" else "127.0.0.1"
    return f"{u.scheme}://{host}:{u.port}" + ("/api" if provider == OLLAMA_ROUTE else "/v1")


def discover(provider, address="", key=""):
    if provider not in LOCAL_ROUTES:
        raise ValueError("Choose a local route to list models.")
    headers = {"Authorization": "Bearer " + key} if key else {}
    ollama = provider == OLLAMA_ROUTE
    result = exchange(local_url(provider, address) + ("/tags" if ollama else "/models"), headers=headers, timeout=4)
    try:
        names = [row["name" if ollama else "id"] for row in result["models" if ollama else "data"]]
        if not all(isinstance(name, str) and name.strip() and name.isprintable() and len(name) <= 512 for name in names):
            raise TypeError
        return sorted(set(names))
    except (KeyError, TypeError):
        raise ValueError("Unexpected model list. Check the selected provider.") from None


def resolve_cli() -> str:
    found=shutil.which("claude")
    candidates=[found, str(Path.home()/".local/bin/claude"),"/opt/homebrew/bin/claude","/usr/local/bin/claude"]
    for p in candidates:
        if p and os.path.isfile(p) and os.access(p,os.X_OK): return p
    raise RuntimeError("Claude Code not found. Install the official CLI, open Terminal, run claude, and sign in.")

def terminate_process(proc: subprocess.Popen) -> None:
    if os.name=="nt":
        proc.kill()
        proc.wait()
        return
    try: os.killpg(proc.pid,signal.SIGTERM)
    except ProcessLookupError: pass
    try: proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        proc.wait()

def claude_subscription(prompt: str, image64: str, model: str, stop: threading.Event) -> str:
    exe=resolve_cli()
    env=os.environ.copy()
    # Prefer user's existing, official subscription sign-in. No token extraction or browser automation.
    for k in ("ANTHROPIC_API_KEY","ANTHROPIC_AUTH_TOKEN","ANTHROPIC_BASE_URL",
              "CLAUDE_CODE_OAUTH_TOKEN","CLAUDE_CODE_USE_BEDROCK","CLAUDE_CODE_USE_VERTEX",
              "CLAUDE_CODE_USE_FOUNDRY","CLAUDE_CODE_USE_PLATFORM","ANTHROPIC_CUSTOM_HEADERS"):
        env.pop(k,None)
    env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"]="1"
    args=[exe,"-p","--input-format","stream-json","--output-format","stream-json","--verbose",
          "--restricted","--tools","","--strict-mcp-config","--mcp-config",'{"mcpServers":{}}',
          "--disallowedTools","mcp__*","--no-chrome","--no-session-persistence","--max-turns","1",
          "--setting-sources","","--settings",'{"disableAllHooks":true}',
          "--system-prompt",SYSTEM]
    if model.strip(): args += ["--model",model.strip()]
    message={"type":"user","message":{"role":"user","content":[
        {"type":"text","text":prompt},
        {"type":"image","source":{"type":"base64","media_type":"image/jpeg","data":image64}}
    ]},"parent_tool_use_id":None,"session_id":""}
    with tempfile.TemporaryDirectory(prefix="glidepilot-claude-") as cwd:
        if stop.is_set(): raise Cancelled()
        proc=subprocess.Popen(args,cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,start_new_session=True)
        start=time.monotonic()
        try:
            initial=(json.dumps(message)+"\n").encode()
            while True:
                if stop.is_set(): raise Cancelled()
                if time.monotonic()-start>95: raise RuntimeError("Claude CLI timed out.")
                try: out,err=proc.communicate(input=initial,timeout=0.25); break
                except subprocess.TimeoutExpired: initial=None
            if proc.returncode != 0: raise RuntimeError("Claude CLI failed. Verify login, supported CLI flags, model and subscription quota (run claude --version and claude in Terminal).")
            final=None; assistant=[]
            for line in out.splitlines():
                try: event=json.loads(line)
                except ValueError: continue
                if event.get("type")=="assistant":
                    for block in event.get("message",{}).get("content",[]):
                        if block.get("type")=="text": assistant.append(block.get("text",""))
                        if block.get("type")=="tool_use": raise RuntimeError("Unexpected Claude tool use; stopped.")
                if event.get("type")=="result":
                    if event.get("is_error"): raise RuntimeError("Claude CLI reported an error or reached a limit.")
                    final=event.get("result")
            return final if isinstance(final,str) and final.strip() else "\n".join(assistant)
        finally:
            if proc.poll() is None: terminate_process(proc)
            for stream in (proc.stdin,proc.stdout,proc.stderr):
                if stream is not None and not stream.closed: stream.close()

def generate(cfg: ProviderConfig, prompt: str, photo: bytes, stop: threading.Event, step: int=0) -> str:
    if stop.is_set(): raise Cancelled()
    validate_config(cfg)
    if cfg.route == DEMO_ROUTE:
        if stop.wait(0.5): raise Cancelled()
        actions=[
            {"kind":"point","reason":"Show where the sample document is.","risk":"routine","x":490,"y":391},
            {"kind":"click","reason":"Select the sample document.","risk":"routine","x":490,"y":391},
            {"kind":"done","reason":"Demo sequence completed without controlling the desktop.","risk":"routine","text":"You have tested the observe → propose → approve → act loop. Choose a real provider to control your desktop."},
        ]
        return json.dumps(actions[min(step,2)])
    if cfg.route == CHATGPT_ROUTE:
        from chatgpt_cli import request
        return request(prompt, photo, cfg.model, stop)
    image64=base64.b64encode(photo).decode()
    if cfg.route==CLI_ROUTE: return claude_subscription(prompt,image64,cfg.model,stop)
    base=checked_base(cfg.endpoint)
    key=cfg.api_key or os.environ.get(ROUTES[cfg.route][2],"")
    model=cfg.model.strip()
    if cfg.route in LOCAL_ROUTES:
        base = local_url(cfg.route, base)
    if cfg.route == OLLAMA_ROUTE:
        payload = {"model": model, "stream": False, "format": "json",
                   "messages": [{"role": "system", "content": SYSTEM},
                                {"role": "user", "content": prompt, "images": [image64]}],
                   "options": {"temperature": 0}}
        result = post_json(base + "/chat", payload, {"Authorization": "Bearer " + key} if key else {}, stop)
        return result["message"]["content"]
    if cfg.route=="Anthropic API":
        payload={"model":model,"max_tokens":600,"system":SYSTEM,"messages":[{"role":"user","content":[
            {"type":"image","source":{"type":"base64","media_type":"image/jpeg","data":image64}},{"type":"text","text":prompt}
        ]}]}
        result=post_json(base+"/messages",payload,{"x-api-key":key,"anthropic-version":"2023-06-01"},stop)
        return "\n".join(x["text"] for x in result["content"] if x.get("type")=="text")
    if cfg.route=="Google Gemini API":
        model=model.removeprefix("models/")
        payload={"systemInstruction":{"parts":[{"text":SYSTEM}]},"contents":[{"role":"user","parts":[
          {"text":prompt},{"inlineData":{"mimeType":"image/jpeg","data":image64}}
        ]}],"generationConfig":{"responseMimeType":"application/json","maxOutputTokens":1024}}
        result=post_json(base+"/models/"+urllib.parse.quote(model,safe="")+":generateContent",payload,{"x-goog-api-key":key},stop)
        return "\n".join(x.get("text","") for x in result["candidates"][0]["content"]["parts"])
    payload={"model":model,"messages":[{"role":"system","content":SYSTEM},{"role":"user","content":[
        {"type":"text","text":prompt},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+image64}}
    ]}],"max_tokens":600}
    if cfg.route=="OpenAI API":
        payload["max_completion_tokens"]=payload.pop("max_tokens")
    headers={"Authorization":"Bearer "+key} if key else {}
    result=post_json(base+"/chat/completions",payload,headers,stop)
    message=result["choices"][0]["message"]["content"]
    if not isinstance(message,str): raise RuntimeError("Endpoint returned an unsupported response shape.")
    return message
