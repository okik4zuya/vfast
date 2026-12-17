"""Voice clean-up presets for screen recordings with a quiet/noisy microphone.

Both presets keep the speech itself away from RNNoise: RNNoise only *detects* when someone is
speaking (it drives a look-ahead noise gate), because letting RNNoise rewrite the voice made it
sound robotic/watery on a webcam mic (tested 2026-12-03, see memory/memories/screen-record.md).

- natural: original voice untouched; noise is lowered only in the pauses.
- clean:   gentle FFT denoise (afftdn, noise profile learned from a silent stretch, heavy gain
           smoothing against "watery" artefacts) + the same gate. Also lowers noise under speech.

An analysis pass runs first: it finds speech/noise levels, a silent stretch for the noise
profile, the automatic boost, and refuses when RNNoise does not hear speech at all (music,
or a voice mangled by the mic driver) - then the presets would silence the whole file.
"""
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from core.paths import ffmpeg_path, rnnoise_model_path

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

PRESETS = {
    "natural": {
        "label": "Voice - Natural",
        "suffix": "_natural",
        "help": "Your voice stays 100% original. Noise is lowered only in the pauses between "
                "words. Safest: no robotic or watery sound.",
    },
    "clean": {
        "label": "Voice - Clean",
        "suffix": "_clean",
        "help": "Gentle FFT noise reduction (learned from a silent part) + the same pause gate. "
                "Less noise under the voice too; word endings may get slightly softer.",
    },
}

WIN = 0.1                  # analysis window, seconds
SPEECH_DB = -45.0          # RNNoise output level above which a window counts as speech
NOISE_DB = -60.0           # RNNoise output level below which a window counts as pure noise
TARGET_SPEECH_DB = -16.0   # auto boost aims the average speech level here (~typical spoken video)
MAX_AUTO_GAIN = 18.0
LOOKAHEAD = 0.04           # gate look-ahead, seconds
MIN_QUIET, MAX_QUIET = 0.5, 1.5   # noise-profile window length, seconds
RNN_REJECT_DB = 15.0       # RNNoise removing more than this from the loudest part = not speech

GATE = "sidechaingate=threshold=0.005:range={range}:ratio=2:attack=10:release=400:knee=2"
FFT = "afftdn@d=nr=12:nf={nf:.0f}:gs=20"
# How far the gate pulls the pauses down: (sidechaingate range, label)
GATE_DEPTHS = {
    "light": (0.3, "Light (-10 dB)"),
    "medium": (0.15, "Medium (-16 dB)"),
    "deep": (0.03, "Silent (-30 dB)"),
}
HF_HZ = 1000               # consonant band (s, t, k, f) starts around here


@dataclass
class VoiceAnalysis:
    duration: float
    speech_db: float | None      # energy-average level of speech windows (original audio)
    noise_db: float | None       # median level of pure-noise windows (original audio)
    quiet: tuple[float, float] | None   # silent stretch for the noise profile
    rnn_drop_db: float           # how much RNNoise removes from the loudest half (big = not speech)
    auto_gain_db: float
    hf_gap_db: float | None = None   # speech vs noise above HF_HZ: how clearly consonants stand out

    @property
    def speech_recognised(self) -> bool:
        return self.speech_db is not None and self.rnn_drop_db < RNN_REJECT_DB

    @property
    def gap_db(self) -> float | None:
        if self.speech_db is None or self.noise_db is None:
            return None
        return self.speech_db - self.noise_db


# ---- pure helpers (unit-tested) ---------------------------------------------------------------

def parse_levels(text: str) -> list[float]:
    """RMS levels (dB) from an `ametadata=mode=print` file; -inf becomes -120."""
    out = []
    for m in re.finditer(r"RMS_level=(\S+)", text):
        v = m.group(1)
        out.append(-120.0 if v in ("-inf", "inf", "nan") else float(v))
    return out


def _energy_mean(levels: list[float]) -> float:
    return 10 * math.log10(sum(10 ** (v / 10) for v in levels) / len(levels))


def find_quiet(orig: list[float], rnn: list[float], noise_db: float | None,
               win: float = WIN) -> tuple[float, float] | None:
    """Earliest stretch (>= MIN_QUIET s) RNNoise calls silent and that sits at the noise floor."""
    if noise_db is None:
        return None
    ok = [r < NOISE_DB and o <= noise_db + 3 for o, r in zip(orig, rnn)]
    # skip the first window: recordings often start with a few ms of digital silence
    need, cap = round(MIN_QUIET / win), round(MAX_QUIET / win)
    i, n = 1, len(ok)
    while i < n:
        if ok[i]:
            j = i
            while j < n and ok[j]:
                j += 1
            if j - i >= need:
                # trim a window at each side so word tails / onsets stay out of the profile
                a, b = i + 1, min(j - 1, i + 1 + cap)
                if b - a >= need - 1:
                    return round(a * win, 2), round(b * win, 2)
            i = j
        else:
            i += 1
    return None


def summarise(orig: list[float], rnn: list[float], hf: list[float] | None = None,
              win: float = WIN) -> VoiceAnalysis:
    n = min(len(orig), len(rnn), len(hf) if hf is not None else len(orig))
    orig, rnn = orig[:n], rnn[:n]
    speech = [o for o, r in zip(orig, rnn) if r >= SPEECH_DB]
    noise = sorted(o for o, r in zip(orig, rnn) if r < NOISE_DB and o > -110)
    speech_db = _energy_mean(speech) if len(speech) >= 3 else None
    noise_db = noise[len(noise) // 2] if noise else None
    hf_gap = None
    if hf is not None:
        hs = [h for h, r in zip(hf[:n], rnn) if r >= SPEECH_DB]
        hn = sorted(h for h, o, r in zip(hf[:n], orig, rnn) if r < NOISE_DB and o > -110)
        if len(hs) >= 3 and hn:
            hf_gap = _energy_mean(hs) - hn[len(hn) // 2]
    # loudest half of the original: does RNNoise keep it (speech) or wipe it (music/noise)?
    idx = sorted(range(n), key=lambda i: orig[i])[n // 2:] if n else []
    if idx:
        drop = _energy_mean([orig[i] for i in idx]) - _energy_mean([rnn[i] for i in idx])
    else:
        drop = 0.0
    gain = 0.0
    if speech_db is not None:
        gain = max(0.0, min(MAX_AUTO_GAIN, TARGET_SPEECH_DB - speech_db))
        gain = round(gain * 2) / 2
    return VoiceAnalysis(duration=n * win, speech_db=speech_db, noise_db=noise_db,
                         quiet=find_quiet(orig, rnn, noise_db, win), rnn_drop_db=drop,
                         auto_gain_db=gain, hf_gap_db=hf_gap)


def _model_arg() -> str:
    # ':' separates filter options, so escape the drive colon; forward slashes need no escaping
    return rnnoise_model_path().replace("\\", "/").replace(":", "\\:")


def build_graph(preset: str, gain_db: float, analysis: VoiceAnalysis, depth: str = "medium") -> str:
    """filter_complex for a preset. Input 0 = the video; input 1 = its silent stretch (clean)."""
    rnn = f"arnndn=m='{_model_arg()}':mix=1.0"
    gate = GATE.format(range=GATE_DEPTHS[depth][0])
    if preset == "clean":
        nf = max(-80.0, min(-20.0, analysis.noise_db if analysis.noise_db is not None else -50.0))
        fft = FFT.format(nf=nf)
        if analysis.quiet:
            # Prepend the silent stretch, learn the noise profile on it, then cut it off again,
            # so the whole file is processed with the profile (not only what follows the stretch).
            q = analysis.quiet[1] - analysis.quiet[0]
            main = (f"[1:a]aresample=48000[q];[q][x]concat=n=2:v=0:a=1,"
                    f"asendcmd=c='0.0 afftdn@d sn start; {q:.2f} afftdn@d sn stop',{fft},"
                    f"atrim=start={q:.2f},asetpts=PTS-STARTPTS,")
        else:
            main = f"[x]{fft},"
    elif preset == "natural":
        main = "[x]"
    else:
        raise ValueError(f"unknown preset: {preset}")
    tail = f",volume={gain_db:g}dB,alimiter=limit=0.95" if gain_db else ""
    return (f"[0:a]aresample=48000,asplit[x][y];[y]{rnn}[sc];"
            f"{main}adelay=delays={int(LOOKAHEAD * 1000)}:all=1[md];[md][sc]{gate}[g];"
            f"[g]atrim=start={LOOKAHEAD},asetpts=PTS-STARTPTS{tail}[out]")


# ---- ffmpeg-driven steps ------------------------------------------------------------------------

ANALYSE_SECONDS = 180      # long files: analyse only the start (33 min took ~106 s in full)
GOOD_HF_GAP, LOW_HF_GAP = 11.0, 9.0   # dB; from 3 real recordings (12.2 good, 7.7 muffled)
LOW_GAP = 12.0


def assess(a: VoiceAnalysis) -> tuple[str, str, str]:
    """(status, headline, advice); status is good | fair | low | none."""
    if not a.speech_recognised:
        return ("none", f"No speech detected (RNNoise removes {a.rnn_drop_db:.0f} dB).",
                "Looks like music/speaker sound, or a voice mangled by the mic driver. "
                "Voice presets are disabled - use Manual.")
    gap, hf = a.gap_db, a.hf_gap_db
    if (gap is not None and gap < LOW_GAP) or (hf is not None and hf < LOW_HF_GAP):
        return ("low", "Low - consonants are buried in noise; denoise will sound dull or robotic.",
                "Fix the source first: move the mic closer, turn Microphone Boost and Audio "
                "Enhancements off in Windows, or use a headset. Prefer 'Voice - Natural'.")
    if hf is not None and hf >= GOOD_HF_GAP:
        return ("good", "Good - the presets should work well.", "")
    return ("fair", "Fair - presets work, but listen to word endings.",
            "'Voice - Natural' is the safer choice for this recording.")


def analyze(video_path: str, log=print, max_seconds: float | None = ANALYSE_SECONDS) -> VoiceAnalysis:
    """One ffmpeg pass: per-0.1 s levels of the original, of RNNoise's output and of the
    consonant band. Only the first `max_seconds` are read (None = whole file)."""
    tmp = tempfile.mkdtemp(prefix="vfast_voice_")
    try:
        fo, fr = os.path.join(tmp, "orig.txt"), os.path.join(tmp, "rnn.txt")
        esc = lambda p: p.replace("\\", "/").replace(":", "\\:")
        meter = (f"asetnsamples=n={int(48000 * WIN)}:p=0,astats=metadata=1:reset=1,"
                 "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file='{}'")
        fh = os.path.join(tmp, "hf.txt")
        graph = (f"[0:a]aresample=48000,aformat=channel_layouts=mono,asplit=3[a][b][c];"
                 f"[a]{meter.format(esc(fo))}[oa];"
                 f"[b]arnndn=m='{_model_arg()}':mix=1.0,{meter.format(esc(fr))}[ob];"
                 f"[c]highpass=f={HF_HZ},highpass=f={HF_HZ},{meter.format(esc(fh))}[oc]")
        proc = subprocess.run(
            [ffmpeg_path(), "-hide_banner", "-nostats", "-v", "error", "-y",
             *(["-t", f"{max_seconds:g}"] if max_seconds else []), "-i", video_path,
             "-filter_complex", graph, "-map", "[oa]", "-map", "[ob]", "-map", "[oc]",
             "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[-500:] or "ffmpeg analysis failed")
        with open(fo, encoding="utf-8") as f:
            orig = parse_levels(f.read())
        with open(fr, encoding="utf-8") as f:
            rnn = parse_levels(f.read())
        with open(fh, encoding="utf-8") as f:
            hf = parse_levels(f.read())
        return summarise(orig, rnn, hf)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def clean_voice(video_path: str, output_path: str, preset: str, gain_db: float | None = None,
                depth: str = "medium", analysis: VoiceAnalysis | None = None, log=print) -> bool:
    """Run a preset. gain_db=None means automatic boost from the analysis; pass `analysis` to
    reuse one already made for this file (the Denoise panel's card)."""
    tag = f"[Denoise:{PRESETS[preset]['label']}]"
    if not os.path.isfile(rnnoise_model_path()):
        log(f"{tag} RNNoise model not found: {rnnoise_model_path()} (rebuild with the model).")
        return False
    a = analysis
    if a is None:
        log(f"{tag} Analysing audio...")
        try:
            a = analyze(video_path, log)
        except Exception as e:  # noqa: BLE001 - surface ffmpeg's message in the log
            log(f"{tag} Analysis failed: {e}")
            return False
    if not a.speech_recognised:
        log(f"{tag} No speech detected: RNNoise removes {a.rnn_drop_db:.0f} dB from the loudest part. "
            "This audio looks like music/system sound or a voice mangled by the mic driver; "
            "the preset would silence it. Use Manual instead.")
        return False
    gain = a.auto_gain_db if gain_db is None else gain_db
    quiet = f"{a.quiet[0]:.1f}-{a.quiet[1]:.1f} s" if a.quiet else "none found (using noise level only)"
    log(f"{tag} Speech {a.speech_db:.1f} dB, noise {a.noise_db if a.noise_db is not None else float('nan'):.1f} dB, "
        f"boost {gain:+g} dB{' (auto)' if gain_db is None else ''}, gate {GATE_DEPTHS[depth][1]}"
        + (f", noise profile from {quiet}" if preset == "clean" else ""))

    cmd = [ffmpeg_path(), "-hide_banner", "-y", "-i", video_path]
    if preset == "clean" and a.quiet:
        cmd += ["-ss", f"{a.quiet[0]:.2f}", "-t", f"{a.quiet[1] - a.quiet[0]:.2f}", "-i", video_path]
    cmd += ["-filter_complex", build_graph(preset, gain, a, depth),
            "-map", "0:v?", "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            output_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=_CREATE_NO_WINDOW)
    if proc.returncode != 0:
        for line in proc.stderr.strip().splitlines()[-8:]:
            log(line)
        log(f"{tag} Failed.")
        return False
    log(f"{tag} Done.")
    return True
