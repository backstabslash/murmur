"""Audio shaping after synthesis: shorter silences and pitch-preserving speed-up."""
import bisect

import numpy as np

RATE = 24000
FRAME = 240  # 10 ms
# seconds of silence kept, in the final audio: (between words, after a comma, after a sentence)
PAUSES = {"natural": (0.12, 0.3, 0.5), "short": (0.08, 0.16, 0.3), "tight": (0.05, 0.09, 0.16)}
SENTENCE_MARKS = set(".!?;:…")


def tighten(audio: np.ndarray, words: list[tuple[float, float]], marks: list[tuple[float, str]],
            caps: tuple[float, float, float]):
    """Shortens silent runs between words to the caps; returns the audio and a time remapper."""
    if not words:
        return audio, lambda t: t
    n = len(audio) // FRAME
    rms = np.sqrt(np.mean(audio[: n * FRAME].reshape(n, FRAME) ** 2, axis=1)) if n else np.zeros(0)
    quiet = rms < max(0.004, float(np.abs(audio).max()) * 0.03)

    def silent_run(a: float, b: float) -> tuple[int, int] | None:
        """The longest quiet stretch of frames inside [a, b] seconds, as sample bounds."""
        fa, fb = max(0, int(a * RATE / FRAME)), min(n, int(b * RATE / FRAME) + 1)
        best, start = None, None
        for f in range(fa, fb + 1):
            if f < fb and quiet[f]:
                start = f if start is None else start
            elif start is not None:
                if best is None or f - start > best[1] - best[0]:
                    best = (start, f)
                start = None
        return (best[0] * FRAME, best[1] * FRAME) if best else None

    cuts: list[tuple[int, int]] = []

    def cut_to(run, keep: float, where: str = "middle"):
        if run is None:
            return
        a, b = run
        extra = (b - a) - int(keep * RATE)
        if extra <= FRAME:
            return
        if where == "start":
            cuts.append((a, a + extra))
        elif where == "end":
            cuts.append((b - extra, b))
        else:
            mid = (a + b) // 2
            cuts.append((mid - extra // 2, mid - extra // 2 + extra))

    word_cap, comma_cap, sentence_cap = caps
    cut_to(silent_run(0, words[0][0]), 0.03, "start")
    for (_, end), (start, _) in zip(words, words[1:]):
        between = [m for t, m in marks if end - 0.02 <= t <= start + 0.02]
        cap = sentence_cap if any(m in SENTENCE_MARKS for m in between) else comma_cap if between else word_cap
        cut_to(silent_run(end - 0.02, start + 0.02), cap)
    cut_to(silent_run(words[-1][1], len(audio) / RATE), sentence_cap, "end")
    if not cuts:
        return audio, lambda t: t

    cuts.sort()
    kept, pos = [], 0
    for a, b in cuts:
        kept.append(audio[pos:a])
        pos = b
    kept.append(audio[pos:])
    starts = [a / RATE for a, _ in cuts]
    removed = np.cumsum([(b - a) / RATE for a, b in cuts]).tolist()

    def remap(t: float) -> float:
        i = bisect.bisect_right(starts, t)
        return t - (removed[i - 1] if i else 0.0)

    return np.concatenate(kept), remap


def stretch(x: np.ndarray, rate: float) -> np.ndarray:
    """WSOLA time-scale change: `rate` 2 halves the length and keeps the pitch."""
    if abs(rate - 1) < 0.01 or len(x) < 2048:
        return x
    n, hop, tol = 720, 360, 120
    win = np.hanning(n).astype(np.float32)
    xp = np.pad(x, (tol, n + tol + hop))
    out_len = int(len(x) / rate)
    y = np.zeros(out_len + 2 * n, dtype=np.float32)
    norm = np.zeros_like(y)
    prev, k = tol, 0
    while True:
        nominal = int(round(k * hop * rate)) + tol
        if nominal + n + tol > len(xp) or k * hop + n > len(y):
            break
        if k == 0:
            best = nominal
        else:
            natural = xp[prev + hop: prev + hop + n]
            region = xp[nominal - tol: nominal + tol + n]
            best = nominal - tol + int(np.argmax(np.correlate(region, natural, mode="valid")))
        y[k * hop: k * hop + n] += xp[best: best + n] * win
        norm[k * hop: k * hop + n] += win
        prev, k = best, k + 1
    return (y / np.maximum(norm, 1e-3))[:out_len]
