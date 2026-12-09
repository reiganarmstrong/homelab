"""Expose only Handy's transcription API, with a bearer key and bounded uploads."""

import hmac
import json
import os
import socket
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MAX_AUDIO_BYTES = 25 * 1024 * 1024


def make_handler(backend_url, api_key, model_id, timeout=120):
    backend = urlsplit(backend_url)
    if backend.scheme != "http" or backend.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("The backend must be an HTTP service on localhost")
    if len(api_key) < 32:
        raise ValueError("The API key must have at least 32 characters")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(timeout)

        def log_message(self, *_args):
            # Do not log request bodies, transcripts, keys, or user-controlled URLs.
            pass

        def reply(self, status, body, content_type="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            expected = ("Bearer " + api_key).encode()
            actual = self.headers.get("Authorization", "").encode()
            return hmac.compare_digest(actual, expected)

        def do_GET(self):
            if self.path == "/health":
                connection = HTTPConnection(backend.hostname, backend.port, timeout=3)
                try:
                    connection.request("GET", "/health")
                    response = connection.getresponse()
                    ready = response.status == 200
                except (OSError, HTTPException):
                    ready = False
                finally:
                    connection.close()
                self.reply(200 if ready else 503, {"ready": ready})
            elif self.path == "/v1/models":
                if not self.authorized():
                    self.reply(401, {"error": "Invalid API key"})
                    return
                self.reply(200, {"object": "list", "data": [
                    {"id": model_id, "object": "model", "owned_by": "local"}
                ]})
            else:
                self.reply(404, {"error": "Unknown endpoint"})

        def do_POST(self):
            if self.path != "/v1/audio/transcriptions":
                self.reply(404, {"error": "Unknown endpoint"})
                return
            if not self.authorized():
                self.reply(401, {"error": "Invalid API key"})
                return
            if self.headers.get("Transfer-Encoding"):
                self.reply(400, {"error": "Content-Length is required"})
                return
            lengths = self.headers.get_all("Content-Length", [])
            try:
                length = int(lengths[0]) if len(lengths) == 1 else -1
            except ValueError:
                length = -1
            if length <= 0:
                self.reply(411, {"error": "A positive Content-Length is required"})
                return
            if length > MAX_AUDIO_BYTES:
                self.reply(413, {"error": "Recording exceeds the 25 MiB upload limit"})
                return
            content_type = self.headers.get("Content-Type", "")
            if not content_type.lower().startswith("multipart/form-data;") or "boundary=" not in content_type:
                self.reply(415, {"error": "Upload a multipart audio recording"})
                return
            try:
                body = self.rfile.read(length)
            except (OSError, socket.timeout):
                self.reply(408, {"error": "Upload timed out"})
                return
            if len(body) != length:
                self.reply(400, {"error": "Incomplete upload"})
                return
            connection = HTTPConnection(backend.hostname, backend.port, timeout=timeout)
            try:
                connection.request("POST", "/v1/audio/transcriptions", body=body,
                                   headers={"Content-Type": content_type})
                response = connection.getresponse()
                result = response.read()
                self.reply(response.status, result,
                           response.getheader("Content-Type", "application/json"))
            except (OSError, HTTPException):
                self.reply(502, {"error": "Transcription server unavailable"})
            finally:
                connection.close()

    return Handler


if __name__ == "__main__":
    key = Path(os.environ["HANDY_API_KEY_FILE"]).read_text().strip()
    handler = make_handler(os.environ["HANDY_BACKEND_URL"], key,
                           os.environ["HANDY_MODEL_ID"],
                           timeout=int(os.environ.get("HANDY_REQUEST_TIMEOUT", "300")))
    host = os.environ.get("HANDY_API_HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, int(os.environ["HANDY_API_PORT"])), handler)
    server.serve_forever()
