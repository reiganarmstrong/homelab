import array
import importlib.util
import io
import json
import subprocess
import tempfile
import threading
import unittest
import wave
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("qwen_backend", ROOT / "src/qwen_backend.py")
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
MODEL = "cohere-transcribe-2.0"


def wav_bytes(rate=16000):
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x40" * 1600)
    return data.getvalue()


def m4a_bytes():
    with tempfile.NamedTemporaryFile(suffix=".wav") as src, tempfile.NamedTemporaryFile(suffix=".m4a") as dst:
        src.write(wav_bytes(rate=44100))
        src.flush()
        subprocess.run(
            ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", src.name, "-c:a", "aac", dst.name],
            check=True,
        )
        return Path(dst.name).read_bytes()


def upload(audio=None, filename="speech.wav", content_type="audio/wav", **fields):
    fields = {"model": MODEL, "response_format": "json", **fields}
    parts = [f'--clip\r\nContent-Disposition: form-data; name="file"; '
             f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode() +
             (wav_bytes() if audio is None else audio) + b"\r\n"]
    for name, value in fields.items():
        parts.append(f'--clip\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    return b"".join(parts) + b"--clip--\r\n"


class AudioTests(unittest.TestCase):
    def test_wav_samples_are_normalized_without_truncation(self):
        pcm = backend.decode_audio(wav_bytes())
        self.assertEqual(len(pcm), 1600)
        self.assertEqual(pcm[0], 0.5)

    def test_non_16k_wav_and_m4a_are_transcoded_to_16k_mono(self):
        resampled = backend.decode_audio(wav_bytes(rate=48000))
        self.assertAlmostEqual(len(resampled), 533, delta=10)
        m4a_pcm = backend.decode_audio(m4a_bytes())
        self.assertGreater(len(m4a_pcm), 400)

    def test_truncated_wav_and_invalid_audio_are_rejected(self):
        for data in (wav_bytes()[:-2], b"invalid", b""):
            with self.subTest(data=data[:8]), self.assertRaises(backend.InvalidUpload):
                backend.decode_audio(data)

    def test_windows_keep_all_speech_and_bound_long_recordings(self):
        rate = backend.SAMPLE_RATE
        spans = [(0, 10), (12, 24), (27, 54), (55, 85)]
        segments = [SimpleNamespace(start_sample=a * rate, end_sample=b * rate) for a, b in spans]
        windows = list(backend.speech_windows(segments, 85 * rate))
        self.assertEqual(windows, [(0, 24 * rate), (27 * rate, 54 * rate), (55 * rate, 85 * rate)])
        self.assertTrue(all(end - start <= backend.MAX_CHUNK_SAMPLES for start, end in windows))

    def test_oversized_vad_span_is_not_silently_discarded(self):
        end = 65 * backend.SAMPLE_RATE
        windows = list(backend.speech_windows([SimpleNamespace(start_sample=0, end_sample=end)], end))
        self.assertEqual(sum(right - left for left, right in windows), end)
        self.assertEqual(windows[-1][1], end)

    def test_silence_produces_empty_text_without_asr_hallucination(self):
        recognizer = object.__new__(backend.Recognizer)
        recognizer.language = "en"
        recognizer.vad = SimpleNamespace(run=lambda *_args, **_kwargs: SimpleNamespace(segments=[]))
        recognizer.session = None  # ASR must never run when VAD found no speech.
        self.assertEqual(recognizer.transcribe(array.array("f", [0.0]) * 16000, "", ""), "")

    def test_failed_later_chunk_does_not_return_partial_success(self):
        recognizer = object.__new__(backend.Recognizer)
        recognizer.language = "en"
        spans = [SimpleNamespace(start_sample=0, end_sample=16000),
                 SimpleNamespace(start_sample=31 * 16000, end_sample=32 * 16000)]
        recognizer.vad = SimpleNamespace(run=lambda *_args, **_kwargs: SimpleNamespace(segments=spans))
        calls = []

        def run(*_args, **_kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("truncated output")
            return SimpleNamespace(text="first chunk")

        recognizer.session = SimpleNamespace(run=run)
        with self.assertRaises(RuntimeError):
            recognizer.transcribe(array.array("f", [0.0]) * (32 * 16000), "", "")


class BackendHTTPTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def transcribe(pcm, language, prompt):
            self.calls.append((len(pcm), language, prompt))
            return "Test transcription."

        self.recognizer = SimpleNamespace(
            device=SimpleNamespace(description="Intel Arc A750"),
            lock=threading.Lock(), transcribe=transcribe)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), backend.make_handler(self.recognizer, MODEL))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path, body=body,
                               headers={"Content-Type": "multipart/form-data; boundary=clip"})
            response = connection.getresponse()
            return response.status, response.read(), response.getheader("Content-Type")
        finally:
            connection.close()

    def test_multipart_wav_context_and_language_reach_recognizer(self):
        status, body, _ = self.request("POST", "/v1/audio/transcriptions",
                                       upload(language="en", prompt="Kubernetes"))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"text": "Test transcription."})
        self.assertEqual(self.calls, [(1600, "en", "Kubernetes")])

    def test_text_output_uses_openai_response_format(self):
        status, body, content_type = self.request("POST", "/v1/audio/transcriptions",
                                                  upload(response_format="text"))
        self.assertEqual((status, body), (200, b"Test transcription."))
        self.assertTrue(content_type.startswith("text/plain"))

    def test_ios_verbose_json_returns_text_duration_and_no_invented_timestamps(self):
        status, body, content_type = self.request("POST", "/v1/audio/transcriptions",
                                                  upload(response_format="verbose_json"))
        self.assertEqual(status, 200, body.decode())
        self.assertTrue(content_type.startswith("application/json"))
        result = json.loads(body)
        self.assertEqual(result["text"], "Test transcription.")
        self.assertEqual(result["task"], "transcribe")
        self.assertAlmostEqual(result["duration"], 0.1)
        self.assertEqual(result["segments"], [])
        self.assertEqual(result["words"], [])

    def test_m4a_upload_transcodes_and_returns_text(self):
        status, body, content_type = self.request(
            "POST", "/v1/audio/transcriptions",
            upload(audio=m4a_bytes(), filename="recording.m4a",
                   content_type="audio/mp4", response_format="text"))
        self.assertEqual((status, body), (200, b"Test transcription."))
        self.assertTrue(content_type.startswith("text/plain"))
        self.assertEqual(len(self.calls), 1)
        self.assertGreater(self.calls[0][0], 400)

    def test_wrong_model_invalid_audio_and_unsupported_formats_never_run_asr(self):
        for body in (upload(model="retired-model"), upload(response_format="srt"),
                     upload(audio=b"not a wave file")):
            self.assertEqual(self.request("POST", "/v1/audio/transcriptions", body)[0], 400)
        self.assertEqual(self.calls, [])

    def test_concurrent_request_is_rejected_without_second_inference(self):
        self.recognizer.lock.acquire()
        try:
            self.assertEqual(self.request("POST", "/v1/audio/transcriptions", upload())[0], 429)
            self.assertEqual(self.calls, [])
        finally:
            self.recognizer.lock.release()

    def test_health_identifies_real_backend_and_model_management_is_unavailable(self):
        status, body, _ = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["model"], MODEL)
        self.assertEqual(self.request("POST", "/load", b"model=other")[0], 404)


if __name__ == "__main__":
    unittest.main()
