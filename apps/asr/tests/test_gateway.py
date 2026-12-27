import importlib.util
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gateway", ROOT / "src/gateway.py")
gateway = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)
KEY = "test-only-key-" * 4


class Backend(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.requests.append((self.path, self.headers.get("Content-Type"), body,
                              self.headers.get("Authorization")))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"text":"A private transcript."}')


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        cls.backend_thread = threading.Thread(target=cls.backend.serve_forever, daemon=True)
        cls.backend_thread.start()
        url = f"http://127.0.0.1:{cls.backend.server_port}"
        handler = gateway.make_handler(url, KEY, "cohere-transcribe-2.0")
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.api_thread = threading.Thread(target=cls.api.serve_forever, daemon=True)
        cls.api_thread.start()

    @classmethod
    def tearDownClass(cls):
        for server, thread in [(cls.api, cls.api_thread), (cls.backend, cls.backend_thread)]:
            server.shutdown()
            server.server_close()
            thread.join()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.api.server_port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_transcription_forwarding_preserves_multipart_and_does_not_forward_key(self):
        content_type = "multipart/form-data; boundary=test-boundary"
        body = (b'--test-boundary\r\nContent-Disposition: form-data; name="file"; '
                b'filename="clip.wav"\r\nContent-Type: audio/wav\r\n\r\nRIFF-wave-data'
                b'\r\n--test-boundary--\r\n')
        status, result = self.request("POST", "/v1/audio/transcriptions", body,
                                      {"Content-Type": content_type, "Authorization": f"Bearer {KEY}"})
        self.assertEqual((status, result["text"]), (200, "A private transcript."))
        self.assertEqual(Backend.requests[-1], ("/v1/audio/transcriptions", content_type, body, None))

    def test_unauthorized_upload_never_reaches_backend(self):
        count = len(Backend.requests)
        status, _ = self.request("POST", "/v1/audio/transcriptions", b"audio")
        self.assertEqual(status, 401)
        self.assertEqual(len(Backend.requests), count)

    def test_model_management_is_not_exposed(self):
        status, _ = self.request("POST", "/load", b"model=/etc/passwd",
                                 {"Authorization": f"Bearer {KEY}"})
        self.assertEqual(status, 404)

    def test_model_list_requires_key(self):
        self.assertEqual(self.request("GET", "/v1/models")[0], 401)
        status, result = self.request("GET", "/v1/models", headers={"Authorization": f"Bearer {KEY}"})
        self.assertEqual(status, 200)
        self.assertEqual(result["data"][0]["id"], "cohere-transcribe-2.0")

    def test_oversized_upload_is_rejected_before_reading(self):
        status, _ = self.request("POST", "/v1/audio/transcriptions", b"",
                                 {"Authorization": f"Bearer {KEY}",
                                  "Content-Length": str(gateway.MAX_AUDIO_BYTES + 1)})
        self.assertEqual(status, 413)

    def test_wrong_content_type_is_rejected(self):
        status, _ = self.request("POST", "/v1/audio/transcriptions", b"{}",
                                 {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
        self.assertEqual(status, 415)

    def test_health_checks_model_backend(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"ready": True}))

    def test_health_reports_unavailable_backend(self):
        handler = gateway.make_handler("http://127.0.0.1:1", KEY, "test", timeout=1)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            connection.request("GET", "/health")
            self.assertEqual(connection.getresponse().status, 503)
        finally:
            connection.close()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
