"""Styles of vfast Editor: one choice for the look of the whole video, "Brighter" beside it, a clip may have a Style of its own
(memory `vfast-editor-music.md`, phase D). Pure: data -> filter texts. The preview (mpv) and the render (ffmpeg) use the same ones.

    spec["style"] = {"name": "vlog", "strength": "normal", "brighter": 1}      for the whole video
    clip["style"] = "warm"                                                     only there when the clip has its own; "none" = plain

Order in the picture: fit, less noise, Brighter, Style, overlays, fade. So text and images keep their colours.

Everything works on YUV: a table for each plane (`lutyuv`: Brighter, contrast and saturation in one step) and a tint that differs
between dark and light parts (`colorcorrect`). Both use several cores and need no RGB. `curves` or `colorbalance` would, and cost
far more; measured in the memory.
"""
import math
from dataclasses import dataclass

NONE = "none"
FADE = 0.5                # s, at the start and the end of the whole video
STRENGTH = {"light": 0.5, "normal": 1.0, "strong": 1.6}
BRIGHTER = {0: (1.0, 1.0), 1: (1.15, 1.05), 2: (1.3, 1.1), 3: (1.5, 1.16)}      # gamma, colour (else brighter looks pale)
DENOISE = "hqdn3d=2:1.5:4:3"


@dataclass(frozen=True)
class Style:
    label: str
    says: str                    # one line for the user
    gamma: float = 0.0           # more than 1
    contrast: float = 0.0        # of an S curve that leaves black and white where they are
    color: float = 0.0           # saturation more than 1; -1 = black and white
    tint: tuple = ()             # V in the dark, U in the dark, V in the light, U in the light (V up = red, U up = blue)
    denoise: bool = False
    fade: bool = False
    ready: bool = True           # False: shown, cannot be chosen yet


STYLES = {
    NONE: Style("None", "No style."),
    "tutorial": Style("Tutorial", "Tutorial is about the voice only. It comes in the next version.", ready=False),
    "vlog": Style("Vlog", "Livelier colours, fade in and out.", 0.05, 0.15, 0.30, fade=True),
    "cinematic": Style("Cinematic", "Soft teal and orange, fade in and out.", 0.0, 0.14, 0.03, (-0.022, 0.014, 0.036, -0.044), fade=True),
    "warm": Style("Warm", "Warm light, fade in and out.", 0.03, 0.04, 0.06, (0.004, -0.004, 0.032, -0.050), fade=True),
    "fix_dark": Style("Fix dark", "Brighter, less picture noise.", 0.5, 0.05, 0.12, denoise=True),
    "bw": Style("B&W", "Black and white with contrast, fade in and out.", 0.0, 0.30, -1.0, fade=True),
}


# ---- spec ------------------------------------------------------------------------------------------------------
def default_style() -> dict:
    return {"name": NONE, "strength": "normal", "brighter": 0}


def sanitize(raw) -> dict:
    out = default_style()
    if isinstance(raw, dict):
        if is_style(raw.get("name")):
            out["name"] = raw["name"]
        if isinstance(raw.get("strength"), str) and raw["strength"] in STRENGTH:
            out["strength"] = raw["strength"]
        if type(raw.get("brighter")) in (int, float) and raw["brighter"] in BRIGHTER:
            out["brighter"] = int(raw["brighter"])
    return out


def is_style(name) -> bool:
    return isinstance(name, str) and name in STYLES


def title(style: dict) -> str:
    """"Vlog, Brighter 2"; "" = the video as it is"""
    return ", ".join([STYLES[style["name"]].label] * (style["name"] != NONE) + [f"Brighter {style['brighter']}"] * (style["brighter"] > 0))


# ---- filters -----------------------------------------------------------------------------------------------------
def denoise(name: str) -> str:
    return DENOISE if STYLES[name].denoise else ""


def colors(name: str, strength: str = "normal", brighter: int = 0, full: bool = False) -> list[str]:
    """The filters of a look, for a picture in yuv420p. full: its values go from 0 to 255, not from 16 to 235."""
    s, k = STYLES[name], STRENGTH[strength]
    (gamma, more), out = BRIGHTER[brighter], []
    low, span, top = (0, 255, 255) if full else (16, 219, 240)
    if gamma != 1 or s.gamma or s.contrast or s.color:
        y = f"clip((val-{low})/{span},0,1)"
        power = 1 / (gamma * (1 + s.gamma * k))
        if power != 1:
            y = f"pow({y},{power:.6f})"
        if s.contrast:
            y = f"st(0,{y})-{s.contrast * k / math.tau:.6f}*sin({math.tau:.6f}*ld(0))"
        color = 0.0 if s.color == -1 else more * (1 + s.color * k)
        c = f"clip(128+(val-128)*{color:.6f},{low},{top})+0.5" if color else "128"
        out.append(f"lutyuv=y='{low}+{span}*({y})+0.5':u='{c}':v='{c}'")
    if s.tint:
        rl, bl, rh, bh = (x * k for x in s.tint)
        out.append(f"colorcorrect=rl={rl:.6f}:bl={bl:.6f}:rh={rh:.6f}:bh={bh:.6f}")
    return out


def name_of(style: dict, own: str) -> str:
    """`own`: the clip's own Style, "" = that of the video."""
    return own or style["name"]


def clip_colors(style: dict, own: str = "", full: bool = False) -> list[str]:
    return colors(name_of(style, own), style["strength"], style["brighter"], full)


def same_picture(a: dict, b: dict) -> bool:
    """Do two Styles of the video draw the same? (The strength of "none" means nothing.)"""
    return (clip_colors(a), denoise(a["name"]), STYLES[a["name"]].fade) == (clip_colors(b), denoise(b["name"]), STYLES[b["name"]].fade)


# ---- fade ----------------------------------------------------------------------------------------------------------
def fade_frames(style: dict, frames: int, fps) -> int:
    """How long the fade at each end is, in frames of the finished video; 0 = none."""
    return min(round(FADE * float(fps)), frames // 3) if STYLES[style["name"]].fade else 0


def fade_filters(n: int, first: int, count: int, frames: int, fps) -> str:
    """For the frames first .. first + count - 1 of a video of `frames` frames, their times starting at 0. The very first and the very
    last picture are black. "" = no fade touches them."""
    if not n:
        return ""
    one, out = 1 / float(fps), []
    if first < n:
        fade = f"fade=t=in:st=0:d={n * one:.6f}"
        out.append(f"setpts=PTS+{first * one:.6f}/TB,{fade},setpts=PTS-{first * one:.6f}/TB" if first else fade)
    start = frames - 1 - n - first
    if start + n >= 0 and start < count:
        late = max(-start, 0)                                   # the fade began before these frames
        fade = f"fade=t=out:st={(start + late) * one:.6f}:d={n * one:.6f}"
        out.append(f"setpts=PTS+{late * one:.6f}/TB,{fade},setpts=PTS-{late * one:.6f}/TB" if late else fade)
    return ",".join(out)


# ---- preview --------------------------------------------------------------------------------------------------------
def _when(items, wanted) -> str | None:
    """`enable` for the clips for which wanted(clip) holds, on player time. "" = all of them, None = none."""
    spans, all_of_them = [], True
    for p in items:
        if not wanted(p.clip):
            all_of_them = False
        elif spans and abs(spans[-1][1] - p.player) < 1e-6:
            spans[-1][1] = p.player + p.length
        else:
            spans.append([p.player, p.player + p.length])
    if all_of_them:
        return ""
    return ":enable='" + "+".join(f"gte(t,{a:.6f})*lt(t,{b:.6f})" for a, b in spans) + "'" if spans else None


def player_colors(style: dict, seq, full: bool = False) -> str:
    """What the player draws under the overlays: each filter only while the clips that want it are on. "" = nothing."""
    looks = {}
    for p in seq.items:
        looks.setdefault(tuple(clip_colors(style, p.clip.style, full)), set()).add(p.clip.id)
    out = []
    # sped up, the player cannot keep up with it, and nobody can see the noise there
    noisy = _when(seq.items, lambda c: denoise(name_of(style, c.style)) and c.speed <= 1)
    if noisy is not None and seq.items:
        out.append(DENOISE + noisy)
    for filters, ids in looks.items():
        when = _when(seq.items, lambda c: c.id in ids)
        out += [f + when for f in filters]
    return ",".join(["format=yuv420p", *out]) if out else ""


def player_fade(style: dict, seq) -> str:
    """The same fade for the player, which counts the clips at 1x."""
    n = fade_frames(style, seq.frames, seq.fps)
    if not n:
        return ""

    def shown(k: int) -> float:
        """The player's time of the picture that stands for frame k of the finished video. A clip starts a little before its first one."""
        p = next(p for p in reversed(seq.items) if p.out <= k)
        t, m = p.clip.start + (k - p.out) * p.clip.speed / float(seq.fps), seq.media.get(p.clip.file)
        return p.player + max((m.frame_at(t) if m else t) - seq.start_of(p), 0.0)
    first, into, start, end = (shown(k) for k in (0, n, seq.frames - 1 - n, seq.frames - 1))
    return f"fade=t=in:st={first:.6f}:d={into - first:.6f},fade=t=out:st={start:.6f}:d={end - start:.6f}"
