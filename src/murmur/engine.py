import bisect
import collections
import http.client
import json
import queue
import re
import ssl
import threading
import time
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import assets, shaping

RATE = 24000
SENTENCE_END = re.compile(r"(?<=[.!?:;])\s+|\n+")

# Ordered roughly by Kokoro's own quality grades, best first within each accent and gender
VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_aoede", "af_kore", "af_nova", "af_sky",
          "am_fenrir", "am_michael", "am_puck", "am_echo", "am_eric", "am_liam", "am_onyx", "am_adam",
          "bf_emma", "bf_isabella", "bf_alice", "bf_lily", "bm_george", "bm_fable", "bm_lewis", "bm_daniel"]
ENVELOPE_STEP = 0.08
MODEL_MAX_SPEED = 1.3
LATENCY = 0.25
# seconds of audio synthesized ahead of the speaker; a long article would otherwise queue an hour of it
AHEAD = 30
NO_NETWORK = "Can't download the voice. Check your connection."
UNTRUSTED = "Can't download the voice. A proxy or VPN may be using an untrusted certificate."
NO_AUDIO = "No audio output. Check your sound settings."
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError)


def network_error(error: Exception) -> str:
    reason = getattr(error, "reason", error)
    return UNTRUSTED if isinstance(reason, ssl.SSLCertVerificationError) else NO_NETWORK


@dataclass
class Word:
    t0: float
    t1: float
    c0: int
    c1: int


@dataclass
class Job:
    id: int
    text: str
    start: int
    voice: str
    speed: float
    pauses: str = "short"
    words: list[Word] = field(default_factory=list)
    duration: float = 0.0
    envelope: list[float] = field(default_factory=list)
    synth_done: bool = False
    error: str | None = None


def sentences(text: str, start: int):
    """(offset, sentence) pairs from `start` on, so short pieces reach the speaker quickly."""
    pos = start
    for m in SENTENCE_END.finditer(text, start):
        if m.start() > pos:
            yield pos, text[pos:m.start()]
        pos = m.end()
    if pos < len(text):
        yield pos, text[pos:]


class Player:
    def __init__(self):
        self._chunks: collections.deque[np.ndarray] = collections.deque()
        self._head: np.ndarray | None = None
        self._played = 0
        self._empty_since: float | None = None
        self._gen = 0
        self.paused = False
        self.volume = 0.5
        self._stream = None
        self._lock = threading.Lock()

    def _open(self):
        if self._stream is None:
            import sounddevice as sd
            # PipeWire's ALSA bridge underruns and crackles at its default 8 ms while synthesis holds the GIL
            self._stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32",
                                           callback=self._fill, latency=LATENCY, blocksize=2048)
        if not self._stream.active:
            # a stream the callback aborted is neither active nor stopped, and start() alone ignores it
            self._stream.abort()
            self._stream.start()

    @property
    def latency(self) -> float:
        return self._stream.latency if self._stream is not None else LATENCY

    def _fill(self, out, frames, _time, _status):
        out.fill(0)
        if self.paused:
            return
        with self._lock:
            n = 0
            while n < frames:
                if self._head is None or not len(self._head):
                    if not self._chunks:
                        break
                    self._head = self._chunks.popleft()
                take = min(frames - n, len(self._head))
                out[n:n + take, 0] = self._head[:take] * self.volume
                self._head = self._head[take:]
                n += take
            self._played += n
            if n < frames and self._empty_since is None:
                self._empty_since = time.monotonic()
            elif n == frames:
                self._empty_since = None

    def reset(self, gen: int = 0, paused: bool = False):
        """gen 0 means idle: the stream closes so nothing holds the sound card awake."""
        with self._lock:
            self._gen = gen
            self._chunks.clear()
            self._head = None
            self._played = 0
            self._empty_since = None
            self.paused = paused
        if gen:
            self._open()
        elif self._stream is not None and self._stream.active:
            self._stream.abort()

    def push(self, audio: np.ndarray, gen: int):
        with self._lock:
            if gen == self._gen:
                self._chunks.append(audio)

    def ahead(self) -> float:
        """Seconds queued but not yet played."""
        with self._lock:
            return (sum(map(len, self._chunks)) + (len(self._head) if self._head is not None else 0)) / RATE

    def drained(self) -> bool:
        """True once the last queued sample has left the speaker, latency included."""
        since = self._empty_since
        return since is not None and not self._chunks and time.monotonic() - since >= self.latency

    def position(self) -> float:
        return max(0.0, self._played / RATE - self.latency)


class Engine:
    """Synthesizes on a worker thread and feeds the player; the UI polls `job` and `player`."""

    def __init__(self):
        self.player = Player()
        self.job: Job | None = None
        self.ready = False
        self.download: float | None = None
        self.load_error: str | None = None
        self._requests: queue.Queue[Job] = queue.Queue()
        self._g2p = {}
        self._voices: dict[str, np.ndarray] = {}
        self._session = None
        self._vocab = json.loads((Path(__file__).parent / "data" / "vocab.json").read_text())
        self._next_id = 0
        self._failed_upto = 0
        threading.Thread(target=self._run, daemon=True).start()

    def speak(self, text: str, voice: str, speed: float, start: int = 0, pauses: str = "short",
              paused: bool = False) -> Job:
        self._next_id += 1
        job = Job(self._next_id, text, start, voice, speed, pauses)
        self.job = job
        try:
            self.player.reset(job.id, paused)
        except Exception:
            job.error = NO_AUDIO
            job.synth_done = True
            return job
        if not self.ready:
            # a failed load is retried by this request
            self.load_error = None
        self._requests.put(job)
        return job

    def stop(self):
        self.job = None
        self.player.reset()

    def current_index(self, offset: float = 0) -> int:
        job = self.job
        if not job or not job.words:
            return -1
        return bisect.bisect_right(job.words, self.player.position() + offset, key=lambda w: w.t0) - 1

    def finished(self) -> bool:
        job = self.job
        return bool(job and job.synth_done and self.player.drained())

    def voice_style(self, name: str) -> np.ndarray:
        if name not in self._voices:
            self._voices[name] = np.fromfile(assets.voice(name), dtype=np.float32).reshape(-1, 1, 256)
        return self._voices[name]

    def _g2p_for(self, voice: str):
        british = voice.startswith("b")
        if british not in self._g2p:
            from misaki import en, espeak
            self._g2p[british] = en.G2P(trf=False, british=british,
                                        fallback=espeak.EspeakFallback(british=british), unk="")
        return self._g2p[british]

    def _run(self):
        self._load()
        while True:
            job = self._requests.get()
            if self.job is not job:
                continue
            if not self.ready:
                if job.id > self._failed_upto:
                    self._load()
                if not self.ready:
                    job.synth_done = True
                    continue
            try:
                self._synth(job)
            except NETWORK_ERRORS as e:
                job.error = network_error(e)
            except Exception as e:
                job.error = str(e)
            job.synth_done = True

    def _load(self):
        import onnxruntime as ort
        self.load_error = None
        try:
            def progress(f):
                self.download = f
            path = assets.model(progress)
            self.download = None
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            # the arena keeps the peak of every synthesis; without it idle memory drops back
            opts.enable_cpu_mem_arena = False
            self._session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
            self._g2p_for("af_heart")
            self.voice_style("af_heart")
            self.ready = True
        except NETWORK_ERRORS as e:
            self.load_error = network_error(e)
        except Exception as e:
            self.load_error = f"Couldn't load the voice: {e}"
        finally:
            self.download = None
        if not self.ready:
            # requests made before this failure already saw it; later ones retry
            self._failed_upto = self._next_id

    def _synth(self, job: Job):
        g2p = self._g2p_for(job.voice)
        style = self.voice_style(job.voice)
        # Kokoro drops short sounds above about 1.3x, so faster speeds come from stretching the audio
        model_speed = min(job.speed, MODEL_MAX_SPEED)
        rate = job.speed / model_speed
        caps = tuple(c * rate for c in shaping.PAUSES.get(job.pauses, shaping.PAUSES["short"]))
        for offset, sentence in sentences(job.text, job.start):
            _, tokens = g2p(sentence)
            for ps, toks in chunk_tokens(tokens):
                while self.job is job and self.player.ahead() > AHEAD:
                    time.sleep(0.1)
                if self.job is not job:
                    return
                ids = [self._vocab[p] for p in ps if p in self._vocab][:510]
                if not ids:
                    continue
                audio, durations = self._session.run(None, {
                    "input_ids": np.array([[0, *ids, 0]], dtype=np.int64),
                    "style": style[len(ids) - 1],
                    "speed": np.array([model_speed], dtype=np.float32),
                })
                spans, marks, cursor = [], [], 0
                for tok, t0, t1 in timestamps(toks, np.rint(durations[0]).astype(int)):
                    at = sentence.find(tok.text, cursor)
                    if at < 0 or not any(ch.isalnum() for ch in tok.text):
                        marks.append((t0, tok.text))
                        continue
                    cursor = at + len(tok.text)
                    spans.append((t0, t1, offset + at, offset + cursor))
                audio, remap = shaping.tighten(audio[0].astype(np.float32), [(a, b) for a, b, _, _ in spans], marks, caps)
                audio = shaping.stretch(audio, rate)
                for t0, t1, c0, c1 in spans:
                    job.words.append(Word(job.duration + remap(t0) / rate, job.duration + remap(t1) / rate, c0, c1))
                job.envelope += envelope(audio)
                job.duration += len(audio) / RATE
                self.player.push(audio, job.id)


def envelope(audio: np.ndarray) -> list[float]:
    step = int(RATE * ENVELOPE_STEP)
    n = len(audio) // step
    if not n:
        return []
    rms = np.sqrt(np.mean(audio[: n * step].reshape(n, step) ** 2, axis=1))
    return np.clip(rms * 4, 0, 1).round(3).tolist()


def chunk_tokens(tokens, limit: int = 510):
    """Kokoro's context is 510 phonemes; split long sentences at the last pause that fits."""
    def ps(toks):
        return "".join((t.phonemes or "") + (" " if t.whitespace else "") for t in toks).strip()
    batch = []
    for tok in tokens:
        if batch and len(ps(batch + [tok])) > limit:
            cut = next((i + 1 for i in range(len(batch) - 1, 0, -1)
                        if batch[i].phonemes in (".", "!", "?", ",", ";", ":", "—")), len(batch))
            yield ps(batch[:cut]), batch[:cut]
            batch = batch[cut:]
        batch.append(tok)
    if batch:
        yield ps(batch), batch


def timestamps(tokens, durations):
    """Word start and end seconds from per-phoneme durations; ported from kokoro's join_timestamps."""
    # durations count frames of 600 samples; half-frames let a space's time split evenly
    if len(durations) < 3:
        return
    left = right = 2 * max(0, durations[0] - 3)
    i = 1
    for t in tokens:
        if i >= len(durations) - 1:
            return
        if not t.phonemes:
            if t.whitespace:
                i += 1
                left = right + durations[i]
                right = left + durations[i]
                i += 1
            continue
        j = i + len(t.phonemes)
        if j >= len(durations):
            return
        start = left / 80
        space = durations[j] if t.whitespace else 0
        left = right + 2 * durations[i:j].sum() + space
        yield t, start, left / 80
        right = left + space
        i = j + (1 if t.whitespace else 0)
