"""Whisper auto-transcription, resilient Khmer translation, and SRT/VTT helpers."""

from collections import OrderedDict
import os
import re
import subprocess
import time
import uuid
from typing import Callable, Dict, List, Optional, Tuple

from deep_translator import GoogleTranslator, MyMemoryTranslator

from backend.models import Character, DialogueLine
from backend.providers import BaseASRProvider, BaseTranslatorProvider, registry

# Bounded LRU cache (at most 2 Whisper models in RAM at a time)
_WHISPER_MODEL_CACHE: "OrderedDict[str, object]" = OrderedDict()
MAX_CACHED_MODELS = 2


def _get_whisper_model(model_size: str):
    """Lazily load and cache up to MAX_CACHED_MODELS faster-whisper models on CPU."""
    from faster_whisper import WhisperModel

    size = model_size if model_size in {"tiny", "base", "small", "medium"} else "base"
    if size in _WHISPER_MODEL_CACHE:
        _WHISPER_MODEL_CACHE.move_to_end(size)
        return _WHISPER_MODEL_CACHE[size]

    if len(_WHISPER_MODEL_CACHE) >= MAX_CACHED_MODELS:
        _WHISPER_MODEL_CACHE.popitem(last=False)

    model = WhisperModel(
        size,
        device="cpu",
        compute_type="int8",
        cpu_threads=min(4, os.cpu_count() or 2),
    )
    _WHISPER_MODEL_CACHE[size] = model
    return model


class FasterWhisperProvider(BaseASRProvider):
    """Local faster-whisper speech-to-text provider."""

    provider_id = "faster_whisper"

    def transcribe(
        self,
        audio_wav_path: str,
        model_size: str = "base",
        source_lang: str = "auto",
    ) -> Tuple[List[Dict], str]:
        import wave
        import numpy as np

        with wave.open(audio_wav_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            audio_np = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        model = _get_whisper_model(model_size)
        lang_arg = None if source_lang in ("auto", "", None) else source_lang
        segments, info = model.transcribe(
            audio_np,
            language=lang_arg,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 350},
        )
        items: List[Dict] = []
        for seg in segments:
            txt = (seg.text or "").strip()
            if not txt:
                continue
            start = max(0.0, round(float(seg.start), 2))
            end = max(start + 0.4, round(float(seg.end), 2))
            items.append({"start": start, "end": end, "text": txt})
        detected = getattr(info, "language", None) or (lang_arg or "en")
        return items, detected


class ResilientKhmerTranslator(BaseTranslatorProvider):
    """Batch translator with GTX primary endpoint, retry/backoff, and multi-provider fallback."""

    provider_id = "resilient_khmer"

    def _translate_gtx(self, text: str, src: str, tgt: str) -> Optional[str]:
        import json
        import urllib.parse
        import urllib.request

        sl = "auto" if not src or src == "auto" else src
        url = (
            "https://translate.googleapis.com/translate_a/single"
            f"?client=gtx&sl={urllib.parse.quote(sl)}&tl={urllib.parse.quote(tgt)}"
            f"&dt=t&q={urllib.parse.quote(text)}"
        )
        for attempt in range(2):
            try:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                if isinstance(payload, list) and payload and isinstance(payload[0], list):
                    translated = "".join(seg[0] for seg in payload[0] if seg and seg[0])
                    if translated:
                        return translated
            except Exception:
                time.sleep(0.5 * (attempt + 1))
        return None

    def _translate_google_with_retry(self, text: str, src: str, tgt: str) -> Optional[str]:
        gtx = self._translate_gtx(text, src, tgt)
        if gtx:
            return gtx
        for attempt in range(2):
            try:
                res = GoogleTranslator(source=src, target=tgt).translate(text)
                if res:
                    return res
            except Exception:
                time.sleep(0.8 * (attempt + 1))
        return None

    def _translate_mymemory(self, text: str, src: str, tgt: str) -> Optional[str]:
        try:
            mm_src = "en-US" if src in ("auto", "en") else src
            res = MyMemoryTranslator(source=mm_src, target="km-KH" if tgt == "km" else tgt).translate(text)
            if res:
                return res
        except Exception:
            pass
        return None

    def translate_batch(
        self,
        texts: List[str],
        source_lang: str = "auto",
        target_lang: str = "km",
    ) -> List[str]:
        if not texts:
            return []

        src = "auto" if not source_lang or source_lang == "auto" else source_lang
        results: List[str] = [""] * len(texts)
        sep = "\n###SPLIT_LINE###\n"
        batch_size = 15

        for start_idx in range(0, len(texts), batch_size):
            chunk = [t.strip() if t else "" for t in texts[start_idx : start_idx + batch_size]]
            non_empty_indices = [i for i, t in enumerate(chunk) if t]
            if not non_empty_indices:
                continue

            joined = sep.join(chunk[i] for i in non_empty_indices)
            translated_parts: Optional[List[str]] = None

            res = self._translate_google_with_retry(joined, src, target_lang)
            if res:
                parts = [p.strip() for p in re.split(r"\s*###\s*SPLIT_LINE\s*###\s*", res)]
                if len(parts) == len(non_empty_indices):
                    translated_parts = parts

            if translated_parts is not None:
                for idx_pos, translated in zip(non_empty_indices, translated_parts):
                    results[start_idx + idx_pos] = translated
            else:
                for idx_pos in non_empty_indices:
                    single = chunk[idx_pos]
                    out = (
                        self._translate_google_with_retry(single, src, target_lang)
                        or self._translate_mymemory(single, src, target_lang)
                        or single
                    )
                    results[start_idx + idx_pos] = out

        return results


registry.register_asr(FasterWhisperProvider())
registry.register_translator(ResilientKhmerTranslator())


def extract_audio_16k(video_path: str, out_wav: str) -> str:
    """Extract 16kHz mono PCM WAV from video for Whisper transcription."""
    os.makedirs(os.path.dirname(out_wav), exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        video_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        out_wav,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to extract audio from video: {res.stderr[-400:]}")
    return out_wav


def transcribe_video_to_lines(
    video_path: str,
    work_dir: str,
    model_size: str = "base",
    source_lang: str = "auto",
    default_character_id: str = "char_1",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    asr_provider_id: str = "faster_whisper",
) -> Tuple[List[DialogueLine], str]:
    """Transcribe original video dialogue with timestamps via registered ASR provider."""
    if progress_cb:
        progress_cb(10, "Extracting audio from video...")

    tmp_wav = os.path.join(work_dir, f"whisper_{uuid.uuid4().hex[:8]}.wav")
    try:
        extract_audio_16k(video_path, tmp_wav)
        if progress_cb:
            progress_cb(30, f"Transcribing dialogue ({model_size})...")

        asr = registry.get_asr(asr_provider_id)
        raw_items, detected_lang = asr.transcribe(tmp_wav, model_size=model_size, source_lang=source_lang)

        lines = [
            DialogueLine(
                id=f"line_{uuid.uuid4().hex[:8]}",
                start=item["start"],
                end=item["end"],
                original_text=item["text"],
                khmer_text="",
                character_id=default_character_id,
                status="pending",
            )
            for item in raw_items
        ]
        if progress_cb:
            progress_cb(70, f"Transcribed {len(lines)} lines...")
        return lines, detected_lang
    finally:
        if os.path.exists(tmp_wav):
            try:
                os.remove(tmp_wav)
            except OSError:
                pass


def translate_texts_to_khmer(
    texts: List[str],
    source_lang: str = "auto",
    translator_provider_id: str = "resilient_khmer",
) -> List[str]:
    """Translate dialogue lines into Khmer using registered translator provider."""
    translator = registry.get_translator(translator_provider_id)
    return translator.translate_batch(texts, source_lang=source_lang, target_lang="km")


def auto_assign_speakers(
    lines: List[DialogueLine],
    characters: List[Character],
) -> List[DialogueLine]:
    """Heuristically alternate speakers across conversation turn pauses."""
    if not lines or len(characters) <= 1:
        return lines

    speakers = characters[: min(3, len(characters))]
    speaker_idx = 0
    prev_end = 0.0

    for i, line in enumerate(lines):
        gap = line.start - prev_end
        if i > 0 and (gap >= 0.9 or lines[i - 1].original_text.strip().endswith(("?", "!"))):
            speaker_idx = (speaker_idx + 1) % len(speakers)
        line.character_id = speakers[speaker_idx].id
        prev_end = line.end

    return lines


def _parse_timestamp(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(parts[0])


def parse_subtitle_file(content: str, default_character_id: str = "char_1") -> List[DialogueLine]:
    """Parse SRT or WebVTT subtitle content into DialogueLines."""
    text = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if text.startswith("WEBVTT"):
        text = re.sub(r"^WEBVTT[^\n]*\n+", "", text)

    blocks = re.split(r"\n\s*\n", text)
    lines: List[DialogueLine] = []
    ts_pattern = re.compile(
        r"(\d{1,2}:?\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:?\d{2}:\d{2}[.,]\d{1,3})"
    )

    for block in blocks:
        block_lines = [bl.strip() for bl in block.split("\n") if bl.strip()]
        if not block_lines:
            continue

        ts_line_idx = -1
        match = None
        for idx, bl in enumerate(block_lines[:2]):
            m = ts_pattern.search(bl)
            if m:
                ts_line_idx = idx
                match = m
                break
        if not match:
            continue

        start = round(_parse_timestamp(match.group(1)), 2)
        end = max(start + 0.4, round(_parse_timestamp(match.group(2)), 2))
        body = " ".join(block_lines[ts_line_idx + 1 :]).strip()
        body = re.sub(r"<[^>]+>", "", body).strip()
        if not body:
            continue

        has_khmer = any("\u1780" <= ch <= "\u17FF" for ch in body)
        lines.append(
            DialogueLine(
                id=f"line_{uuid.uuid4().hex[:8]}",
                start=start,
                end=end,
                original_text="" if has_khmer else body[:4000],
                khmer_text=body[:4000] if has_khmer else "",
                character_id=default_character_id,
                status="pending",
            )
        )

    return lines


def format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def export_lines_to_srt(lines: List[DialogueLine], use_khmer: bool = True) -> str:
    out = []
    idx = 1
    for line in sorted(lines, key=lambda x: x.start):
        txt = (line.khmer_text if use_khmer else line.original_text).strip()
        if not txt:
            txt = line.original_text.strip() or line.khmer_text.strip()
        if not txt:
            continue
        out.append(
            f"{idx}\n{format_srt_timestamp(line.start)} --> {format_srt_timestamp(line.end)}\n{txt}\n"
        )
        idx += 1
    return "\n".join(out)
