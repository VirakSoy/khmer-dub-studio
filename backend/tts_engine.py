"""Khmer Edge-TTS synthesis, content-hash caching, and FFmpeg character voice DSP engine."""

import asyncio
import hashlib
import math
import os
import shutil
import subprocess
import uuid
from typing import Optional, Tuple

import edge_tts

from backend.providers import BaseTTSProvider, registry

SAMPLE_RATE = 44100
ALLOWED_BASE_VOICES = {"km-KH-PisethNeural", "km-KH-SreymomNeural"}


def get_audio_duration(file_path: str) -> float:
    """Return audio duration in seconds via ffprobe."""
    if not file_path or not os.path.exists(file_path):
        return 0.0
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        file_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return 0.0
    try:
        return float(res.stdout.strip())
    except ValueError:
        return 0.0


def _build_atempo_chain(tempo: float) -> str:
    """Chain FFmpeg atempo filters for arbitrary positive speed multipliers."""
    filters = []
    t = max(0.25, min(4.0, tempo))
    while t > 2.0:
        filters.append("atempo=2.0")
        t /= 2.0
    while t < 0.5:
        filters.append("atempo=0.5")
        t /= 0.5
    filters.append(f"atempo={t:.5f}")
    return ",".join(filters)


def _effect_filter_chain(effect: str) -> str:
    """Return FFmpeg audio filter chain for a character voice effect."""
    if effect == "broadcast":
        return (
            "highpass=f=85,"
            "equalizer=f=180:t=q:w=1.2:g=3,"
            "equalizer=f=3200:t=q:w=1.4:g=2.5,"
            "acompressor=threshold=-18dB:ratio=3:attack=10:release=120"
        )
    if effect == "warm":
        return "highpass=f=90,lowpass=f=6500,equalizer=f=240:t=q:w=1.2:g=3.5"
    if effect == "bright":
        return "highpass=f=120,equalizer=f=4500:t=q:w=1.4:g=3.5"
    if effect == "deep_bass":
        return (
            "highpass=f=55,"
            "equalizer=f=110:t=q:w=1.1:g=6,"
            "equalizer=f=2400:t=q:w=1.2:g=2,"
            "acompressor=threshold=-16dB:ratio=3.5:attack=10:release=100"
        )
    if effect == "reverb":
        return "aecho=0.8:0.75:55|110:0.38|0.22"
    if effect == "radio":
        return (
            "highpass=f=380,"
            "lowpass=f=3100,"
            "acrusher=level_in=1:level_out=1:bits=10:mode=log:aa=1,"
            "acompressor=threshold=-20dB:ratio=4:attack=5:release=60"
        )
    return ""


def process_voice_audio(
    input_path: str,
    output_path: str,
    pitch_semitones: float = 0.0,
    speed: float = 1.0,
    volume: float = 1.0,
    effect: str = "none",
    trim_silence: bool = True,
) -> float:
    """Apply pitch shift, tempo, volume, and character audio FX via FFmpeg."""
    filters = [f"aresample={SAMPLE_RATE}"]

    if trim_silence:
        filters.append(
            "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:"
            "stop_periods=-1:stop_duration=0.12:stop_threshold=-45dB"
        )

    pitch = max(-10.0, min(10.0, float(pitch_semitones)))
    spd = max(0.5, min(2.2, float(speed)))

    if abs(pitch) > 0.05:
        factor = math.pow(2.0, pitch / 12.0)
        new_rate = int(round(SAMPLE_RATE * factor))
        filters.append(f"asetrate={new_rate}")
        filters.append(f"aresample={SAMPLE_RATE}")
        combined_tempo = spd / factor
        filters.append(_build_atempo_chain(combined_tempo))
    elif abs(spd - 1.0) > 0.01:
        filters.append(_build_atempo_chain(spd))

    fx = _effect_filter_chain(effect)
    if fx:
        filters.append(fx)

    vol = max(0.0, min(3.0, float(volume)))
    if abs(vol - 1.0) > 0.01:
        filters.append(f"volume={vol:.3f}")

    filters.append("alimiter=limit=0.95")
    filter_str = ",".join(filters)

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_path,
        "-af",
        filter_str,
        "-ac",
        "2",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        output_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio processing failed: {res.stderr[-500:]}")
    return get_audio_duration(output_path)


async def _synthesize_edge_tts(text: str, voice: str, out_mp3: str) -> None:
    """Call Microsoft Edge TTS for Khmer neural speech with retries and gTTS fallback."""
    safe_voice = voice if voice in ALLOWED_BASE_VOICES else "km-KH-PisethNeural"
    last_err: Optional[Exception] = None

    for attempt in range(3):
        try:
            communicate = edge_tts.Communicate(text=text.strip(), voice=safe_voice)
            await communicate.save(out_mp3)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0:
                return
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(0.8 * (attempt + 1))

    try:
        from gtts import gTTS

        def _run_gtts():
            tts = gTTS(text=text.strip(), lang="km")
            tts.save(out_mp3)

        await asyncio.to_thread(_run_gtts)
        if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0:
            return
    except Exception:
        pass

    if last_err:
        raise last_err
    raise RuntimeError("TTS synthesis failed")


def _build_cache_key(
    text: str,
    base_voice: str,
    pitch: float,
    speed: float,
    volume: float,
    effect: str,
    target_max_duration: Optional[float],
    auto_fit_timing: bool,
) -> str:
    payload = (
        f"{text}|{base_voice}|{pitch:.2f}|{speed:.3f}|{volume:.2f}|"
        f"{effect}|{round(target_max_duration or 0.0, 2)}|{int(auto_fit_timing)}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


class EdgeKhmerTTSProvider(BaseTTSProvider):
    """Default free Khmer neural TTS provider with content-hash caching."""

    provider_id = "edge_tts"

    async def synthesize(
        self,
        text: str,
        output_wav: str,
        base_voice: str = "km-KH-PisethNeural",
        pitch: float = 0.0,
        speed: float = 1.0,
        volume: float = 1.0,
        effect: str = "none",
        target_max_duration: Optional[float] = None,
        auto_fit_timing: bool = False,
        cache_dir: Optional[str] = None,
    ) -> Tuple[str, float]:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Cannot synthesize empty Khmer text")

        safe_voice = base_voice if base_voice in ALLOWED_BASE_VOICES else "km-KH-PisethNeural"
        os.makedirs(os.path.dirname(output_wav), exist_ok=True)

        cache_path: Optional[str] = None
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            key = _build_cache_key(
                clean_text, safe_voice, pitch, speed, volume, effect, target_max_duration, auto_fit_timing
            )
            cache_path = os.path.join(cache_dir, f"tts_{key}.wav")
            if os.path.exists(cache_path) and os.path.getsize(cache_path) > 100:
                if os.path.abspath(cache_path) != os.path.abspath(output_wav):
                    shutil.copy2(cache_path, output_wav)
                return output_wav, get_audio_duration(output_wav)

        raw_mp3 = f"{output_wav}.{uuid.uuid4().hex[:8]}.raw.mp3"
        try:
            await _synthesize_edge_tts(clean_text, safe_voice, raw_mp3)
            dur = await asyncio.to_thread(
                process_voice_audio,
                raw_mp3,
                output_wav,
                pitch,
                speed,
                volume,
                effect,
                True,
            )

            if (
                auto_fit_timing
                and target_max_duration is not None
                and target_max_duration > 0.35
                and dur > target_max_duration * 1.02
            ):
                fit_ratio = dur / target_max_duration
                extra_speed = min(1.48, fit_ratio)
                new_speed = min(2.1, speed * extra_speed)
                dur = await asyncio.to_thread(
                    process_voice_audio,
                    raw_mp3,
                    output_wav,
                    pitch,
                    new_speed,
                    volume,
                    effect,
                    True,
                )

            if cache_path and os.path.exists(output_wav):
                shutil.copy2(output_wav, cache_path)

            return output_wav, dur
        finally:
            if os.path.exists(raw_mp3):
                try:
                    os.remove(raw_mp3)
                except OSError:
                    pass


_default_tts = EdgeKhmerTTSProvider()
registry.register_tts(_default_tts)


async def synthesize_khmer_clip(
    text: str,
    output_wav: str,
    base_voice: str = "km-KH-PisethNeural",
    pitch: float = 0.0,
    speed: float = 1.0,
    volume: float = 1.0,
    effect: str = "none",
    target_max_duration: Optional[float] = None,
    auto_fit_timing: bool = False,
    provider_id: str = "edge_tts",
    cache_dir: Optional[str] = None,
) -> Tuple[str, float]:
    """Synthesize Khmer text via the registered TTS provider."""
    provider = registry.get_tts(provider_id)
    return await provider.synthesize(
        text=text,
        output_wav=output_wav,
        base_voice=base_voice,
        pitch=pitch,
        speed=speed,
        volume=volume,
        effect=effect,
        target_max_duration=target_max_duration,
        auto_fit_timing=auto_fit_timing,
        cache_dir=cache_dir,
    )
