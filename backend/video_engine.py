"""FFmpeg video inspection, audio mixing/ducking, logo overlay, effects, and MP4 export."""

import json
import os
import subprocess
import uuid
from typing import Callable, Dict, List, Optional

from backend.models import (
    AudioMixConfig,
    Character,
    DialogueLine,
    LogoConfig,
    VideoEffectsConfig,
)
from backend.tts_engine import SAMPLE_RATE


def probe_video(video_path: str) -> Dict:
    """Probe video metadata (duration, resolution, audio stream presence)."""
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        video_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr}")

    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = 0.0
    if fmt.get("duration"):
        duration = float(fmt["duration"])
    elif v_stream and v_stream.get("duration"):
        duration = float(v_stream["duration"])

    width = int(v_stream.get("width", 1280)) if v_stream else 1280
    height = int(v_stream.get("height", 720)) if v_stream else 720

    return {
        "duration": round(duration, 3),
        "width": width,
        "height": height,
        "has_audio": a_stream is not None,
    }


def _create_silent_wav(out_wav: str, duration: float) -> None:
    """Generate silent stereo WAV matching SAMPLE_RATE."""
    dur = max(0.5, duration)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate={SAMPLE_RATE}",
        "-t",
        f"{dur:.3f}",
        "-c:a",
        "pcm_s16le",
        out_wav,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Failed creating silent track: {res.stderr[-300:]}")


def _mix_clip_group(
    clips: List[tuple],
    duration: float,
    out_wav: str,
) -> None:
    """Mix a small batch of (wav_path, delay_ms) tuples onto a stereo track."""
    cmd = ["ffmpeg", "-y"]
    filter_parts = []
    mix_labels = []

    for idx, (wav_path, delay_ms) in enumerate(clips):
        cmd.extend(["-i", wav_path])
        if delay_ms > 0:
            filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}[a{idx}]")
        else:
            filter_parts.append(f"[{idx}:a]anull[a{idx}]")
        mix_labels.append(f"[a{idx}]")

    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:"
        f"duration=longest:dropout_transition=0:normalize=0[outa]"
    )
    cmd.extend([
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[outa]",
        "-t",
        f"{max(0.5, duration):.3f}",
        "-ac",
        "2",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        out_wav,
    ])
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio mix failed: {res.stderr[-500:]}")


def mix_dub_track(
    lines: List[DialogueLine],
    total_duration: float,
    work_dir: str,
    out_wav: str,
) -> str:
    """Hierarchically mix all dialogue clips in O(log N) passes for long-movie scalability."""
    valid_lines = [
        l for l in sorted(lines, key=lambda x: x.start)
        if l.audio_path and os.path.exists(l.audio_path)
    ]

    _create_silent_wav(out_wav, total_duration)
    if not valid_lines:
        return out_wav

    batch_size = 20
    temp_files: List[str] = []

    try:
        # Level 1: mix raw clips in groups of 20 into intermediate stems
        stems: List[tuple] = []
        for b_idx in range(0, len(valid_lines), batch_size):
            batch = valid_lines[b_idx : b_idx + batch_size]
            stem_wav = os.path.join(work_dir, f"stem_l1_{uuid.uuid4().hex[:8]}.wav")
            temp_files.append(stem_wav)
            clips = [(l.audio_path, max(0, int(round(l.start * 1000)))) for l in batch]
            _mix_clip_group(clips, total_duration, stem_wav)
            stems.append((stem_wav, 0))

        # Level 2+: tree-reduce stems until 1 track remains (plus base silent pad)
        level = 2
        while len(stems) > 1:
            next_stems: List[tuple] = []
            for b_idx in range(0, len(stems), batch_size):
                group = stems[b_idx : b_idx + batch_size]
                if len(group) == 1:
                    next_stems.append(group[0])
                    continue
                stem_wav = os.path.join(work_dir, f"stem_l{level}_{uuid.uuid4().hex[:8]}.wav")
                temp_files.append(stem_wav)
                _mix_clip_group(group, total_duration, stem_wav)
                next_stems.append((stem_wav, 0))
            stems = next_stems
            level += 1

        # Pad/align final stem with base silent track to exact video duration
        _mix_clip_group([(out_wav, 0), stems[0]], total_duration, out_wav + ".tmp.wav")
        os.replace(out_wav + ".tmp.wav", out_wav)
        return out_wav
    finally:
        for tf in temp_files:
            if tf != out_wav and os.path.exists(tf):
                try:
                    os.remove(tf)
                except OSError:
                    pass


def _format_ass_time(seconds: float) -> str:
    """Format seconds to H:MM:SS.cc for ASS subtitles."""
    cs_total = max(0, int(round(seconds * 100)))
    h = cs_total // 360000
    m = (cs_total % 360000) // 6000
    s = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _sanitize_ass_text(text: str) -> str:
    """Escape ASS override tags and strip unsafe control characters."""
    cleaned = text.replace("{", "(").replace("}", ")").replace("\r", "")
    return cleaned.replace("\n", "\\N")


def write_ass_subtitles(
    lines: List[DialogueLine],
    characters: List[Character],
    width: int,
    height: int,
    font_size: int,
    margin_v: int,
    out_ass: str,
) -> str:
    """Write ASS subtitle file with Khmer font styling and sanitized fields."""
    char_map = {c.id: c for c in characters}
    scaled_font = max(14, int(round(font_size * (height / 720.0))))
    scaled_margin = max(10, int(round(margin_v * (height / 720.0))))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Khmer OS,{scaled_font},&H00FFFFFF,&H000000FF,&H00101216,&H96000000,0,0,0,0,100,100,0,0,1,2.2,1.2,2,28,28,{scaled_margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for line in sorted(lines, key=lambda x: x.start):
        raw_txt = (line.khmer_text or line.original_text or "").strip()
        if not raw_txt:
            continue
        txt = _sanitize_ass_text(raw_txt)
        speaker = char_map.get(line.character_id)
        raw_speaker = speaker.name if speaker else ""
        speaker_name = "".join(ch for ch in raw_speaker if ch not in ",{}\r\n")[:60]
        events.append(
            f"Dialogue: 0,{_format_ass_time(line.start)},{_format_ass_time(line.end)},Default,{speaker_name},0,0,0,,{txt}"
        )

    with open(out_ass, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return out_ass


def _overlay_coordinates(position: str, margin: int) -> str:
    """Return FFmpeg overlay x:y expression for logo placement."""
    m = max(0, int(margin))
    if position == "top-left":
        return f"{m}:{m}"
    if position == "top-right":
        return f"main_w-overlay_w-{m}:{m}"
    if position == "bottom-left":
        return f"{m}:main_h-overlay_h-{m}"
    if position == "bottom-right":
        return f"main_w-overlay_w-{m}:main_h-overlay_h-{m}"
    return "(main_w-overlay_w)/2:(main_h-overlay_h)/2"


def export_dubbed_video(
    video_path: str,
    output_mp4: str,
    work_dir: str,
    characters: List[Character],
    lines: List[DialogueLine],
    logo: LogoConfig,
    effects: VideoEffectsConfig,
    audio_mix: AudioMixConfig,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    """Render final dubbed MP4 with audio ducking, logo watermark, and video effects."""
    meta = probe_video(video_path)
    duration = max(0.5, meta["duration"])
    width = meta["width"]
    height = meta["height"]
    has_audio = meta["has_audio"]

    if progress_cb:
        progress_cb(10, "Mixing character dialogue audio track...")

    dub_wav = os.path.join(work_dir, f"dub_track_{uuid.uuid4().hex[:8]}.wav")
    ass_path = os.path.join(work_dir, f"subs_{uuid.uuid4().hex[:8]}.ass")
    temp_artifacts = [dub_wav]

    try:
        mix_dub_track(lines, duration, work_dir, dub_wav)

        if progress_cb:
            progress_cb(25, "Preparing video effects and watermark...")

        cmd = ["ffmpeg", "-y", "-i", video_path, "-i", dub_wav]
        has_logo = bool(logo.enabled and logo.path and os.path.exists(logo.path))
        if has_logo:
            cmd.extend(["-i", logo.path])

        filter_chains: List[str] = []

        # --- Video Filter Pipeline ---
        v_filters: List[str] = ["format=yuv420p"]
        if effects.flip_horizontal:
            v_filters.append("hflip")

        eq_parts = []
        if abs(effects.brightness) > 0.005:
            eq_parts.append(f"brightness={effects.brightness:.3f}")
        if abs(effects.contrast - 1.0) > 0.005:
            eq_parts.append(f"contrast={effects.contrast:.3f}")
        if abs(effects.saturation - 1.0) > 0.005:
            eq_parts.append(f"saturation={effects.saturation:.3f}")
        if eq_parts:
            v_filters.append("eq=" + ":".join(eq_parts))

        if abs(effects.warmth) > 0.01:
            w = max(-0.4, min(0.4, effects.warmth))
            v_filters.append(f"colorbalance=rs={w:.3f}:bs={-w:.3f}:rm={w*0.5:.3f}:bm={-w*0.5:.3f}")

        if effects.vignette:
            v_filters.append("vignette=PI/4")

        if effects.fade_in > 0.05:
            v_filters.append(f"fade=t=in:st=0:d={effects.fade_in:.2f}")
        if effects.fade_out > 0.05 and duration > effects.fade_out:
            st_out = max(0.0, duration - effects.fade_out)
            v_filters.append(f"fade=t=out:st={st_out:.2f}:d={effects.fade_out:.2f}")

        if effects.burn_subtitles and any((l.khmer_text or l.original_text).strip() for l in lines):
            write_ass_subtitles(
                lines,
                characters,
                width,
                height,
                effects.subtitle_font_size,
                effects.subtitle_margin_v,
                ass_path,
            )
            temp_artifacts.append(ass_path)
            escaped_ass = ass_path.replace("\\", "/").replace(":", "\\:")
            v_filters.append(f"ass='{escaped_ass}'")

        filter_chains.append(f"[0:v]{','.join(v_filters)}[vbase]")
        last_v = "[vbase]"

        if has_logo:
            logo_w = max(24, int(round(width * (max(3.0, min(60.0, logo.scale_percent)) / 100.0))))
            op = max(0.05, min(1.0, logo.opacity))
            xy = _overlay_coordinates(logo.position, logo.margin_px)
            filter_chains.append(
                f"[2:v]scale={logo_w}:-1,format=rgba,colorchannelmixer=aa={op:.3f}[logo]"
            )
            filter_chains.append(f"{last_v}[logo]overlay={xy}:shortest=1[vout]")
            last_v = "[vout]"

        # --- Audio Filter Pipeline ---
        dub_vol = max(0.0, min(2.5, audio_mix.dub_volume))
        orig_vol = max(0.0, min(2.0, audio_mix.original_volume))

        if has_audio and orig_vol > 0.005:
            if audio_mix.auto_duck:
                filter_chains.append(f"[1:a]volume={dub_vol:.3f},asplit=2[dubmain][dubsc]")
                filter_chains.append(f"[0:a]volume={orig_vol:.3f}[origvol]")
                filter_chains.append(
                    "[origvol][dubsc]sidechaincompress=threshold=0.025:ratio=6:attack=40:release=320[origduck]"
                )
                filter_chains.append(
                    "[origduck][dubmain]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                    "alimiter=limit=0.96[aout]"
                )
            else:
                filter_chains.append(f"[0:a]volume={orig_vol:.3f}[origvol]")
                filter_chains.append(f"[1:a]volume={dub_vol:.3f}[dubmain]")
                filter_chains.append(
                    "[origvol][dubmain]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                    "alimiter=limit=0.96[aout]"
                )
        else:
            filter_chains.append(f"[1:a]volume={dub_vol:.3f},alimiter=limit=0.96[aout]")

        filter_complex = ";".join(filter_chains)
        os.makedirs(os.path.dirname(output_mp4), exist_ok=True)

        cmd.extend([
            "-filter_complex",
            filter_complex,
            "-map",
            last_v,
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            output_mp4,
        ])

        if progress_cb:
            progress_cb(30, "Rendering video with FFmpeg...")

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        if proc.stdout:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if line.startswith("out_time_us="):
                    try:
                        us = int(line.split("=", 1)[1])
                        sec = us / 1_000_000.0
                        pct = 30 + int(min(68, (sec / duration) * 68))
                        if progress_cb:
                            progress_cb(pct, f"Rendering video ({int(min(99, (sec/duration)*100))}%)...")
                    except ValueError:
                        pass

        stderr_text = proc.stderr.read() if proc.stderr else ""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg export failed: {stderr_text[-600:]}")

        if progress_cb:
            progress_cb(100, "Export complete!")
        return output_mp4
    finally:
        for tf in temp_artifacts:
            if os.path.exists(tf):
                try:
                    os.remove(tf)
                except OSError:
                    pass
