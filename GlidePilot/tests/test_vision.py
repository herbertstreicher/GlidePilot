import base64
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from PIL import Image

from providers import (OLLAMA_ROUTE, STUDIO_ROUTE, COMPAT_ROUTE, ProviderConfig,
                       Cancelled, discover, exchange, local_url, validate_config)
from vision_check import challenge


class MockServer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, obj):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/api/tags")
            self.end_headers()
        elif self.path == "/api/tags":
            self.respond({"models": [{"name": "vision"}, {"name": "test"}, {"name": "test"}]})
        elif self.path == "/v1/models":
            self.respond({"data": [{"id": "image-model"}]})
        else:
            self.send_error(404)

    def do_POST(self):
        self.server.paths.append(self.path)
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.request_body = data
        msg = data["messages"][-1]
        if self.path == "/api/chat":
            raw = msg["images"][0]
        elif self.path == "/v1/chat/completions":
            raw = msg["content"][1]["image_url"]["url"].split(",")[1]
        else:
            self.send_error(404)
            return
        # Read the JPEG pixels, so this exercises randomized prompts end to end.
        im = Image.open(io.BytesIO(base64.b64decode(raw)))
        def name(rgb):
            r, g, b = rgb
            if r > 150 and g > 150:
                return "yellow"
            return ["red", "green", "blue"][rgb.index(max(rgb))]
        text = " ".join(name(im.getpixel((x, 100))) for x in (100, 300, 500))
        reply = {"content": json.dumps(dict(kind="done", reason="visual", risk="routine", text=text))}
        self.respond({"message": reply} if self.path == "/api/chat" else {"choices": [{"message": reply}]})


class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockServer)
        cls.server.paths = []
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.worker.join()

    def test_model_discovery(self):
        self.assertEqual(discover(OLLAMA_ROUTE, self.url), ["test", "vision"])
        self.assertEqual(discover(STUDIO_ROUTE, self.url + "/v1"), ["image-model"])

    def test_live_adapter_ollama(self):
        cfg = ProviderConfig(OLLAMA_ROUTE, "vision", self.url)
        self.assertIn("passed", challenge(cfg, threading.Event()))
        self.assertEqual(self.server.paths[-1], "/api/chat")
        self.assertFalse(self.server.request_body["stream"])

    def test_live_adapter_studio(self):
        cfg = ProviderConfig(STUDIO_ROUTE, "image-model", self.url)
        self.assertIn("passed", challenge(cfg, threading.Event()))
        self.assertEqual(self.server.paths[-1], "/v1/chat/completions")

    def test_cannot_return_a_click(self):
        with patch("vision_check.generate", return_value=json.dumps(
                dict(kind="click", x=30, y=30, risk="routine", reason="test"))):
            with self.assertRaisesRegex(ValueError, "Vision check failed"):
                challenge(ProviderConfig(STUDIO_ROUTE), threading.Event())

    def test_wrong_colors(self):
        with patch("vision_check.generate", return_value=json.dumps(
                dict(kind="done", text="red red red", risk="routine", reason="test"))):
            with self.assertRaisesRegex(ValueError, "Vision check failed"):
                challenge(ProviderConfig(STUDIO_ROUTE), threading.Event())

    def test_stop_before_probe(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Cancelled):
            challenge(ProviderConfig(OLLAMA_ROUTE, "model", self.url), stop)

    def test_local_only(self):
        for address in ["https://example.com:1234", "http://localhost.evil:11434",
                        "http://user@127.0.0.1:1234", "http://localhost:1234/v1?test",
                        "http://127.0.0.1:8080/other", "http://localhost"]:
            with self.subTest(address=address), self.assertRaises(ValueError):
                local_url(STUDIO_ROUTE, address)
        with self.assertRaises(ValueError):
            discover(COMPAT_ROUTE, self.url)

    def test_no_redirect(self):
        with self.assertRaisesRegex(ValueError, "302"):
            exchange(self.url + "/redirect", headers={"Authorization": "Bearer test"})
        self.assertEqual(self.server.paths[-1], "/redirect")

    def test_no_env_credentials_to_custom_hosts(self):
        for route in ("OpenAI API", "Google Gemini API", "Anthropic API"):
            with self.subTest(route=route), self.assertRaises(ValueError):
                validate_config(ProviderConfig(route, "vision", "https://example.org", "dummy"))

    def test_missing_model(self):
        with self.assertRaisesRegex(ValueError, "Choose a vision model"):
            validate_config(ProviderConfig(STUDIO_ROUTE, "", self.url))
