"""Keep the ASR model warm on Vulkan behind the authenticated localhost gateway.

The pinned transcribe.cpp checkout supplies the matching Python binding and
native library. PCM16 mono 16 kHz WAV (as uploaded by TypeWhisper) is decoded
directly; other audio formats and sample rates (such as iOS Shortcuts M4A) are
transcoded via ffmpeg. Silero finds pauses and bounds recognition windows to 30 s.
"""

import array
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import wave
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_DECODED_BYTES = 4 * MAX_AUDIO_BYTES
SAMPLE_RATE = 16000
MAX_CHUNK_SAMPLES = 30 * SAMPLE_RATE
FFMPEG_TIMEOUT_SECONDS = 30


class InvalidUpload(ValueError):
    pass


def parse_upload(content_type, body, model_id):
    if not content_type.lower().startswith("multipart/form-data;"):
        raise InvalidUpload("Upload a multipart audio recording")
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + content_type.encode("ascii") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    if not message.is_multipart() or message.defects:
        raise InvalidUpload("Invalid multipart recording")
    fields = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name or name in fields or part.is_multipart():
            raise InvalidUpload("Duplicate or invalid upload field")
        fields[name] = part.get_payload(decode=True)
    if not fields.get("file"):
        raise InvalidUpload("An audio file is required")
    try:
        model = fields.get("model", model_id.encode()).decode("utf-8")
        output_format = fields.get("response_format", b"json").decode("utf-8")
        language = fields.get("language", b"").decode("utf-8")
        prompt = fields.get("prompt", b"").decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidUpload("Upload fields must be UTF-8") from exc
    if model != model_id:
        raise InvalidUpload(f"Select the server's {model_id} model in your client")
    if output_format not in {"json", "text", "verbose_json"}:
        raise InvalidUpload("Only json, verbose_json and text response formats are supported")
    if len(prompt) > 4096:
        raise InvalidUpload("The context prompt exceeds 4096 characters")
    return fields["file"], output_format, language, prompt


def _pcm16_to_float(raw):
    pcm16 = array.array("h")
    pcm16.frombytes(raw)
    if sys.byteorder != "little":
        pcm16.byteswap()
    return array.array("f", (sample / 32768.0 for sample in pcm16))


def _transcode_audio(data):
    with tempfile.NamedTemporaryFile(suffix=".audio") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            proc = subprocess.Popen(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-i", tmp.name,
                    "-vn", "-sn", "-dn",
                    "-ac", "1",
                    "-ar", str(SAMPLE_RATE),
                    "-f", "s16le",
                    "-acodec", "pcm_s16le",
                    "pipe:1",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise InvalidUpload("Audio transcoding is unavailable") from exc
        chunks = []
        total = 0
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DECODED_BYTES:
                    proc.kill()
                    proc.wait()
                    raise InvalidUpload("Decoded audio exceeds the maximum duration")
                chunks.append(chunk)
            returncode = proc.wait(timeout=FFMPEG_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            raise InvalidUpload("Audio decoding timed out") from exc
        finally:
            if proc.stdout:
                proc.stdout.close()
        if returncode != 0:
            raise InvalidUpload("Unsupported or invalid audio recording")
    raw = b"".join(chunks)
    if not raw or len(raw) % 2 != 0:
        raise InvalidUpload("Invalid or empty audio recording")
    return _pcm16_to_float(raw)


def decode_audio(data):
    try:
        with wave.open(io.BytesIO(data), "rb") as recording:
            if (recording.getnchannels(), recording.getsampwidth(), recording.getframerate(),
                    recording.getcomptype()) == (1, 2, SAMPLE_RATE, "NONE"):
                frames = recording.getnframes()
                if frames <= 0 or frames * 2 > MAX_AUDIO_BYTES:
                    raise InvalidUpload("Invalid WAV duration")
                raw = recording.readframes(frames)
                if len(raw) != frames * 2:
                    raise InvalidUpload("Incomplete WAV recording")
                return _pcm16_to_float(raw)
    except (wave.Error, EOFError):
        pass
    return _transcode_audio(data)


decode_wav = decode_audio


def speech_windows(segments, total_samples):
    """Combine nearby VAD spans without losing context or exceeding 30 s."""
    start = end = None
    for segment in segments:
        left = max(0, segment.start_sample)
        right = min(total_samples, segment.end_sample)
        if right <= left:
            continue
        if start is not None and right - start <= MAX_CHUNK_SAMPLES:
            end = max(end, right)
            continue
        if start is not None:
            yield start, end
        # A defensive bound even if the VAD ever returns an oversized segment.
        while right - left > MAX_CHUNK_SAMPLES:
            yield left, left + MAX_CHUNK_SAMPLES
            left += MAX_CHUNK_SAMPLES
        start, end = left, right
    if start is not None:
        yield start, end


class Recognizer:
    def __init__(self):
        import transcribe_cpp as runtime

        self.runtime = runtime
        # Native debug output can contain model internals. Keep transcript data
        # out of the journal; report only our explicit device/readiness metadata.
        runtime.set_log_callback(None)
        pattern = os.environ.get("HANDY_GPU_MATCH", "Intel.*Arc")
        devices = [device for device in runtime.backends()
                   if device.kind == "vulkan" and re.search(pattern, device.description, re.I)]
        if len(devices) != 1:
            raise RuntimeError("Require exactly one matching Intel Arc Vulkan device")
        self.device = devices[0]
        self.model = runtime.Model(os.environ["HANDY_MODEL_PATH"], device=self.device)
        self.vad_model = runtime.Model(os.environ["HANDY_VAD_PATH"], backend="cpu")
        self.session = self.model.session(n_threads=int(os.environ.get("HANDY_THREADS", "4")))
        self.vad = self.vad_model.vad_session(n_threads=1)
        self.language = os.environ.get("HANDY_LANGUAGE", "en")
        self.lock = threading.Lock()
        # Compile/allocate the inference path before advertising readiness.
        self.session.run(array.array("f", [0.0]) * SAMPLE_RATE,
                         language=self.language, timestamps="none")
        print(f"ASR ready: model={os.environ.get('HANDY_MODEL_ID', 'unknown')} backend=vulkan device={self.device.description}", flush=True)

    def transcribe(self, pcm, language, prompt):
        language = language or self.language
        if language == "auto":
            language = None
        result = self.vad.run(pcm, min_speech_ms=100, min_silence_ms=500,
                              speech_pad_ms=200, max_speech_ms=28000)
        texts = []
        for start, end in speech_windows(result.segments, len(pcm)):
            # Non-OK native statuses, including truncated output, are errors.
            # Never report an incomplete recording as a successful transcript.
            text = self.session.run(pcm[start:end], language=language,
                                    prompt=prompt or None, timestamps="none").text.strip()
            if text:
                texts.append(text)
        return " ".join(texts)


def make_handler(recognizer, model_id, timeout=300):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(timeout)

        def log_message(self, *_args):
            pass

        def reply(self, status, result, content_type="application/json"):
            body = result.encode() if isinstance(result, str) else json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"ready": True, "model": model_id, "backend": "vulkan",
                                 "device": recognizer.device.description})
            else:
                self.reply(404, {"error": "Unknown endpoint"})

        def do_POST(self):
            if self.path != "/v1/audio/transcriptions":
                self.reply(404, {"error": "Unknown endpoint"})
                return
            if not recognizer.lock.acquire(blocking=False):
                self.reply(429, {"error": "Transcription in progress; retry this recording"})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                try:
                    length = int(lengths[0]) if len(lengths) == 1 else -1
                except ValueError:
                    length = -1
                if self.headers.get("Transfer-Encoding") or length <= 0:
                    raise InvalidUpload("A positive Content-Length is required")
                if length > MAX_AUDIO_BYTES:
                    self.reply(413, {"error": "Recording exceeds the 25 MiB upload limit"})
                    return
                body = self.rfile.read(length)
                if len(body) != length:
                    raise InvalidUpload("Incomplete upload")
                audio, output_format, language, prompt = parse_upload(
                    self.headers.get("Content-Type", ""), body, model_id)
                pcm = decode_audio(audio)
                text = recognizer.transcribe(pcm, language, prompt)
                if output_format == "text":
                    self.reply(200, text, "text/plain; charset=utf-8")
                elif output_format == "verbose_json":
                    # iOS clients request the verbose envelope for dictation.
                    # Timestamps are disabled on the backend; empty arrays preserve
                    # the schema without inventing segment or word timings.
                    self.reply(200, {"task": "transcribe", "duration": len(pcm) / SAMPLE_RATE,
                                     "text": text, "segments": [], "words": []})
                else:
                    self.reply(200, {"text": text})
            except (InvalidUpload, UnicodeError) as exc:
                self.reply(400, {"error": str(exc)})
            except (OSError, socket.timeout):
                self.reply(408, {"error": "Recording upload failed or timed out"})
            except Exception:
                # Do not include native exceptions, context prompts or partial
                # transcripts in logs or client errors.
                self.reply(502, {"error": "Transcription backend could not complete this recording"})
            finally:
                recognizer.lock.release()

    return Handler


if __name__ == "__main__":
    recognizer = Recognizer()
    handler = make_handler(recognizer, os.environ["HANDY_MODEL_ID"])
    server = ThreadingHTTPServer(("127.0.0.1", int(os.environ["HANDY_BACKEND_PORT"])), handler)
    server.serve_forever()
