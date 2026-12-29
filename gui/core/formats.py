"""What a render can be written as. Pure.

MP4 is written by core/clip_render.py itself; the others are sound only. MP3 and M4A are encoded again, and everything goes through
16 bit, so a WAV or FLAC of 24 bit comes out in 16."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Format:
    ext: str
    muxer: str
    encode: tuple = ()           # ffmpeg's arguments for the sound
    top_rate: int = 0            # Hz, the most it can hold; 0 = no limit
    picture: bool = False


FORMATS = {
    "mp4": Format(".mp4", "mp4", picture=True),
    "mp3": Format(".mp3", "mp3", ("-c:a", "libmp3lame", "-b:a", "192k"), 48000),
    "m4a": Format(".m4a", "ipod", ("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"), 96000),
    "wav": Format(".wav", "wav", ("-c:a", "pcm_s16le", "-rf64", "auto")),           # auto: more than 4 GB is fine too
    "flac": Format(".flac", "flac", ("-c:a", "flac", "-sample_fmt", "s16")),        # else it takes 24 bit for the same 16
}
EXTS = tuple(f.ext for f in FORMATS.values())


def rate_for(fmt: str, rate: int) -> int:
    top = FORMATS[fmt].top_rate
    return min(rate, top) if top else rate
