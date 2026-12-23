"""FastAPI backend server for KhmerDub Studio desktop application."""

from collections import OrderedDict
import asyncio
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import uuid
from typing import Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from backend.models import (
    AudioMixConfig,
    Character,
    DialogueLine,
    ExportRequest,
    LogoConfig,
    ProjectState,
    SynthesizeAllRequest,
    SynthesizeLineRequest,
    TranscribeRequest,
    TranslateRequest,
    VideoEffectsConfig,
    VoicePreviewRequest,
)
from backend.presets import (
    AUDIO_EFFECTS,
    BASE_VOICES,
    VIDEO_COLOR_PRESETS,
    VOICE_PRESETS,
)
from backend.tts_engine import process_voice_audio, synthesize_khmer_clip
from backend.video_engine import export_dubbed_video, probe_video
from backend.whisper_translate import (
    auto_assign_speakers,
    export_lines_to_srt,
    parse_subtitle_file,
    transcribe_video_to_lines,
    translate_texts_to_khmer,
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = Path(os.environ.get("KHMERDUB_DATA_DIR", Path.home() / ".khmerdub_studio")).resolve()
PROJECTS_DIR = DATA_DIR / "projects"
PREVIEW_DIR = DATA_DIR / "previews"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

ENV_API_TOKEN = os.environ.get("KHMERDUB_API_TOKEN", "")
IS_DESKTOP_MODE = bool(ENV_API_TOKEN)
API_TOKEN = ENV_API_TOKEN or secrets.token_hex(32)

PROJECT_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
LANG_CODE_RE = re.compile(r"^[a-zA-Z_-]{2,16}$")

ALLOWED_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
ALLOWED_LOGO_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac"}
ALLOWED_SUB_EXTS = {".srt", ".vtt"}

MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
MAX_ASSET_BYTES = 25 * 1024 * 1024        # 25 MB
MAX_SUB_BYTES = 5 * 1024 * 1024           # 5 MB
MAX_JOBS = 200

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

app = FastAPI(title="KhmerDub Studio API", version="1.1.0")

# Strict localhost-only CORS (no wildcard origin)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-KhmerDub-Token"],
)

# Bounded job status store and heavy-worker concurrency limiter
JOBS: "OrderedDict[str, Dict]" = OrderedDict()
HEAVY_JOB_SEM = asyncio.Semaphore(2)


def _sec_headers(include_csp: bool = False) -> Dict[str, str]:
    hdrs = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    }
    if include_csp:
        hdrs["Content-Security-Policy"] = CSP_POLICY
    return hdrs


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked"}, headers=_sec_headers())

    if path.startswith("/api/") and path != "/api/health":
        header_tok = request.headers.get("X-KhmerDub-Token", "")
        query_tok = request.query_params.get("token", "")
        cookie_tok = request.cookies.get("khmerdub_token", "") if not IS_DESKTOP_MODE else ""
        candidate = header_tok or (
            (query_tok or cookie_tok) if (path.startswith("/api/files/") or path.startswith("/api/previews/")) else ""
        )
        if not candidate or not hmac.compare_digest(candidate, API_TOKEN):
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"}, headers=_sec_headers())

    response = await call_next(request)
    is_html = "text/html" in (response.headers.get("content-type") or "")
    for k, v in _sec_headers(include_csp=is_html).items():
        response.headers[k] = v
    return response


def _project_dir(project_id: str) -> Path:
    if not PROJECT_ID_RE.match(project_id):
        raise HTTPException(status_code=400, detail="Invalid project ID")
    pdir = (PROJECTS_DIR / project_id).resolve()
    if not pdir.is_relative_to(PROJECTS_DIR):
        raise HTTPException(status_code=400, detail="Invalid project path")
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "audio").mkdir(exist_ok=True)
    (pdir / "audio" / "cache").mkdir(exist_ok=True)
    (pdir / "exports").mkdir(exist_ok=True)
    (pdir / "work").mkdir(exist_ok=True)
    return pdir


def _assert_inside_dir(raw_path: Optional[str], base_dir: Path) -> Optional[str]:
    """Ensure any client-supplied file path resides strictly inside the project directory."""
    if not raw_path:
        return None
    resolved = Path(raw_path).resolve()
    if not resolved.is_relative_to(base_dir.resolve()):
        raise HTTPException(status_code=400, detail="Path outside project sandbox")
    return str(resolved)


def _sanitize_project_paths(state: ProjectState, pdir: Path) -> ProjectState:
    state.video_path = _assert_inside_dir(state.video_path, pdir)
    if state.logo and state.logo.path:
        state.logo.path = _assert_inside_dir(state.logo.path, pdir)
    for line in state.lines:
        if line.audio_path:
            line.audio_path = _assert_inside_dir(line.audio_path, pdir)
    return state


async def _stream_upload_bounded(upload: UploadFile, dest: Path, max_bytes: int) -> int:
    total = 0
    with open(dest, "wb") as out:
        while chunk := await upload.read(1024 * 1024):
            total += len(chunk)
            if total > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Uploaded file exceeds size limit")
            out.write(chunk)
    return total


def _default_characters() -> List[Character]:
    return [
        Character(
            id="char_1",
            name="តួឯកប្រុស (Hero)",
            preset_id="hero_male",
            base_voice="km-KH-PisethNeural",
            pitch=0.0,
            speed=1.0,
            volume=1.0,
            effect="none",
            color="#E5A93B",
        ),
        Character(
            id="char_2",
            name="តួឯកស្រី (Heroine)",
            preset_id="heroine_female",
            base_voice="km-KH-SreymomNeural",
            pitch=0.0,
            speed=1.0,
            volume=1.0,
            effect="none",
            color="#EC4899",
        ),
        Character(
            id="char_3",
            name="អ្នកនិទានរឿង (Narrator)",
            preset_id="narrator_male",
            base_voice="km-KH-PisethNeural",
            pitch=-2.0,
            speed=0.95,
            volume=1.05,
            effect="broadcast",
            color="#38BDF8",
        ),
        Character(
            id="char_4",
            name="តួអង្គអាក្រក់ (Villain)",
            preset_id="villain_bass",
            base_voice="km-KH-PisethNeural",
            pitch=-4.5,
            speed=0.92,
            volume=1.1,
            effect="deep_bass",
            color="#EF4444",
        ),
    ]


def _set_job(job_id: str, status: str, progress: int, message: str, result: Optional[Dict] = None):
    JOBS[job_id] = {
        "job_id": job_id,
        "status": status,
        "progress": progress,
        "message": message,
        "result": result,
    }
    JOBS.move_to_end(job_id)
    while len(JOBS) > MAX_JOBS:
        oldest_id, oldest_val = next(iter(JOBS.items()))
        if oldest_val.get("status") == "running" and len(JOBS) > 1:
            JOBS.move_to_end(oldest_id)
            break
        JOBS.popitem(last=False)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "KhmerDub Studio"}


@app.get("/api/presets")
def get_presets():
    return {
        "voice_presets": VOICE_PRESETS,
        "base_voices": BASE_VOICES,
        "audio_effects": AUDIO_EFFECTS,
        "video_color_presets": VIDEO_COLOR_PRESETS,
    }


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail="Job not found")
    return JOBS[job_id]


@app.post("/api/projects/new")
def create_project(name: str = "Untitled Khmer Dub"):
    pid = f"proj_{uuid.uuid4().hex[:10]}"
    pdir = _project_dir(pid)
    safe_name = (name or "Untitled Khmer Dub").strip()[:160]
    state = ProjectState(
        project_id=pid,
        name=safe_name,
        characters=_default_characters(),
        lines=[],
        logo=LogoConfig(),
        effects=VideoEffectsConfig(),
        audio_mix=AudioMixConfig(),
    )
    (pdir / "project.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")
    return state


@app.post("/api/projects/{project_id}/save")
def save_project(project_id: str, state: ProjectState):
    if state.project_id != project_id:
        raise HTTPException(status_code=400, detail="Project ID mismatch")
    pdir = _project_dir(project_id)
    _sanitize_project_paths(state, pdir)
    (pdir / "project.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")
    return {"saved": True, "path": str(pdir / "project.json")}


@app.get("/api/projects/list")
def list_projects():
    items = []
    if PROJECTS_DIR.exists():
        for p in sorted(PROJECTS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            pj = p / "project.json"
            if pj.exists():
                try:
                    data = json.loads(pj.read_text(encoding="utf-8"))
                    items.append({
                        "project_id": data.get("project_id", p.name),
                        "name": data.get("name", p.name),
                        "line_count": len(data.get("lines", [])),
                        "has_video": bool(data.get("video_path")),
                    })
                except Exception:
                    pass
    return {"projects": items[:30]}


@app.get("/api/projects/{project_id}")
def load_project(project_id: str):
    pdir = _project_dir(project_id)
    pj = pdir / "project.json"
    if not pj.exists():
        raise HTTPException(status_code=404, detail="Project not found")
    return json.loads(pj.read_text(encoding="utf-8"))


@app.post("/api/projects/{project_id}/cleanup")
def cleanup_project_cache(project_id: str):
    """Prune unreferenced temporary work files and stale audio clips for long-term disk hygiene."""
    pdir = _project_dir(project_id)
    pj = pdir / "project.json"
    referenced = set()
    if pj.exists():
        data = json.loads(pj.read_text(encoding="utf-8"))
        for l in data.get("lines", []):
            if l.get("audio_path"):
                referenced.add(Path(l["audio_path"]).resolve())

    removed = 0
    for f in (pdir / "work").iterdir():
        if f.is_file():
            f.unlink(missing_ok=True)
            removed += 1
    for f in (pdir / "audio").iterdir():
        if f.is_file() and f.resolve() not in referenced:
            f.unlink(missing_ok=True)
            removed += 1
    return {"cleaned_files": removed}


def _is_valid_image_file(path: Path) -> bool:
    """Verify magic bytes for PNG, JPEG, or WebP images."""
    try:
        header = path.read_bytes()[:12]
    except OSError:
        return False
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if header.startswith(b"\xff\xd8\xff"):
        return True
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return True
    return False


@app.post("/api/projects/{project_id}/upload-video")
async def upload_video(project_id: str, file: UploadFile = File(...)):
    pdir = _project_dir(project_id)
    ext = Path(file.filename or "video.mp4").suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported video file type")
    dest = pdir / f"source_video{ext}"
    await _stream_upload_bounded(file, dest, MAX_VIDEO_BYTES)

    try:
        meta = probe_video(str(dest))
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Invalid or corrupted video file")

    return {
        "video_path": str(dest),
        "video_url": f"/api/files/{project_id}/video/{dest.name}",
        "filename": Path(file.filename or dest.name).name,
        **meta,
    }


@app.post("/api/projects/{project_id}/load-local-video")
def load_local_video(project_id: str, local_path: str = Form(...)):
    pdir = _project_dir(project_id)
    src = Path(local_path).resolve()
    if not src.exists() or not src.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")
    ext = src.suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported video file type")
    if src.stat().st_size > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=413, detail="Video file exceeds 2 GB limit")

    dest = pdir / f"source_video{ext}"
    if src != dest.resolve():
        shutil.copy2(src, dest)
    try:
        meta = probe_video(str(dest))
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Invalid or corrupted video file")

    return {
        "video_path": str(dest),
        "video_url": f"/api/files/{project_id}/video/{dest.name}",
        "filename": src.name,
        **meta,
    }


@app.post("/api/projects/{project_id}/upload-logo")
async def upload_logo(project_id: str, file: UploadFile = File(...)):
    pdir = _project_dir(project_id)
    ext = Path(file.filename or "logo.png").suffix.lower()
    if ext not in ALLOWED_LOGO_EXTS:
        raise HTTPException(status_code=400, detail="Logo must be PNG, JPG, or WebP")
    dest = pdir / f"logo_{uuid.uuid4().hex[:6]}{ext}"
    await _stream_upload_bounded(file, dest, MAX_ASSET_BYTES)
    if not _is_valid_image_file(dest):
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Invalid image file contents")
    return {
        "logo_path": str(dest),
        "logo_url": f"/api/files/{project_id}/asset/{dest.name}",
        "filename": Path(file.filename or dest.name).name,
    }


@app.post("/api/projects/{project_id}/import-srt")
async def import_srt(
    project_id: str,
    file: UploadFile = File(...),
    default_character_id: str = Form("char_1"),
):
    _project_dir(project_id)
    ext = Path(file.filename or "subs.srt").suffix.lower()
    if ext not in ALLOWED_SUB_EXTS:
        raise HTTPException(status_code=400, detail="Subtitle file must be .srt or .vtt")
    data = await file.read(MAX_SUB_BYTES + 1)
    if len(data) > MAX_SUB_BYTES:
        raise HTTPException(status_code=413, detail="Subtitle file too large")
    raw = data.decode("utf-8-sig", errors="replace")
    lines = parse_subtitle_file(raw, default_character_id=default_character_id)
    return {"lines": [l.model_dump() for l in lines]}


@app.post("/api/projects/{project_id}/export-srt")
def export_srt(project_id: str, lines: List[DialogueLine], use_khmer: bool = True):
    _project_dir(project_id)
    if len(lines) > 5000:
        raise HTTPException(status_code=400, detail="Too many dialogue lines")
    srt_text = export_lines_to_srt(lines, use_khmer=use_khmer)
    return PlainTextResponse(
        content=srt_text,
        headers={"Content-Disposition": 'attachment; filename="khmer_subtitles.srt"'},
    )


@app.post("/api/voice/preview")
async def preview_voice(req: VoicePreviewRequest):
    out_wav = PREVIEW_DIR / f"preview_{uuid.uuid4().hex[:8]}.wav"
    text = (req.text or "").strip() or "សួស្តី! នេះគឺជាសំឡេងសាកល្បង។"
    _, dur = await synthesize_khmer_clip(
        text=text,
        output_wav=str(out_wav),
        base_voice=req.base_voice,
        pitch=req.pitch,
        speed=req.speed,
        volume=1.0,
        effect=req.effect,
        auto_fit_timing=False,
    )
    return {
        "audio_url": f"/api/previews/{out_wav.name}",
        "duration": round(dur, 2),
    }


@app.post("/api/transcribe")
async def start_transcribe(req: TranscribeRequest):
    pdir = _project_dir(req.project_id)
    pj = pdir / "project.json"
    video_path = None
    characters = _default_characters()
    auto_fit_timing = True
    if pj.exists():
        data = json.loads(pj.read_text(encoding="utf-8"))
        video_path = _assert_inside_dir(data.get("video_path"), pdir)
        if data.get("characters"):
            characters = [Character(**c) for c in data["characters"]]
        auto_fit_timing = bool(data.get("audio_mix", {}).get("auto_fit_timing", True))

    if not video_path or not os.path.exists(video_path):
        matches = list(pdir.glob("source_video.*"))
        if matches:
            video_path = str(matches[0])
        else:
            raise HTTPException(status_code=400, detail="Please load a video first")

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    _set_job(job_id, "running", 4, "Queued for processing...")

    async def _worker():
        async with HEAVY_JOB_SEM:
            try:
                def _cb(pct: int, msg: str):
                    _set_job(job_id, "running", pct, msg)

                lines, detected_lang = await asyncio.to_thread(
                    transcribe_video_to_lines,
                    video_path,
                    str(pdir / "work"),
                    req.model_size,
                    req.source_lang,
                    characters[0].id if characters else "char_1",
                    _cb,
                )

                if req.auto_translate and lines:
                    _set_job(job_id, "running", 73, "Translating dialogue into Khmer...")
                    orig_texts = [l.original_text for l in lines]

                    def _tr_cb(done_n: int, total_n: int):
                        base_pct = 73
                        span = 12 if req.auto_synthesize else 24
                        pct = base_pct + int((done_n / max(1, total_n)) * span)
                        _set_job(job_id, "running", pct, f"Translating to Khmer ({done_n}/{total_n})...")

                    km_texts = await asyncio.to_thread(
                        translate_texts_to_khmer,
                        orig_texts,
                        detected_lang if req.source_lang == "auto" else req.source_lang,
                        "resilient_khmer",
                        _tr_cb,
                    )
                    for l, km in zip(lines, km_texts):
                        l.khmer_text = km

                if len(characters) > 1 and lines:
                    lines = auto_assign_speakers(lines, characters)

                if req.auto_synthesize and lines:
                    _set_job(job_id, "running", 86, "Generating Khmer character voices...")
                    char_map = {c.id: c for c in characters}
                    default_char = characters[0] if characters else _default_characters()[0]
                    cache_dir = str(pdir / "audio" / "cache")
                    sem = asyncio.Semaphore(2)
                    total_l = max(1, len(lines))
                    done_l = 0

                    async def _synth_line(line: DialogueLine):
                        nonlocal done_l
                        txt = (line.khmer_text or line.original_text or "").strip()
                        if not txt:
                            done_l += 1
                            return
                        ch = char_map.get(line.character_id, default_char)
                        out_wav = pdir / "audio" / f"{line.id}_{uuid.uuid4().hex[:6]}.wav"
                        slot_dur = max(0.4, line.end - line.start)
                        async with sem:
                            try:
                                _, dur = await synthesize_khmer_clip(
                                    text=txt,
                                    output_wav=str(out_wav),
                                    base_voice=ch.base_voice,
                                    pitch=ch.pitch,
                                    speed=ch.speed,
                                    volume=ch.volume,
                                    effect=ch.effect,
                                    target_max_duration=slot_dur,
                                    auto_fit_timing=auto_fit_timing,
                                    provider_id=ch.tts_provider,
                                    cache_dir=cache_dir,
                                )
                                line.audio_path = str(out_wav)
                                line.audio_duration = round(dur, 2)
                                line.status = "ready"
                            except Exception:
                                line.status = "error"
                            finally:
                                done_l += 1
                                pct = 86 + int((done_l / total_l) * 13)
                                _set_job(job_id, "running", pct, f"Generating Khmer voices ({done_l}/{total_l})...")

                    await asyncio.gather(*[_synth_line(l) for l in lines])

                _set_job(
                    job_id,
                    "done",
                    100,
                    f"Ready! {len(lines)} lines ({detected_lang})",
                    {"lines": [l.model_dump() for l in lines], "detected_lang": detected_lang},
                )
            except Exception as exc:
                _set_job(job_id, "error", 0, str(exc))

    asyncio.create_task(_worker())
    return {"job_id": job_id}


@app.post("/api/translate")
async def translate_lines(req: TranslateRequest):
    pdir = _project_dir(req.project_id)
    pj = pdir / "project.json"
    if not pj.exists():
        raise HTTPException(status_code=404, detail="Save project first")
    data = json.loads(pj.read_text(encoding="utf-8"))
    lines = [DialogueLine(**l) for l in data.get("lines", [])]

    target_ids = set(req.line_ids) if req.line_ids else None
    to_translate = [
        l for l in lines
        if (target_ids is None or l.id in target_ids) and (l.original_text or "").strip()
    ]
    if not to_translate:
        return {"lines": [l.model_dump() for l in lines]}

    translated = await asyncio.to_thread(
        translate_texts_to_khmer,
        [l.original_text for l in to_translate],
        req.source_lang,
    )
    for l, km in zip(to_translate, translated):
        l.khmer_text = km

    return {"lines": [l.model_dump() for l in lines]}


@app.post("/api/translate-batch")
async def translate_batch_inline(lines: List[DialogueLine], source_lang: str = "auto"):
    if len(lines) > 5000:
        raise HTTPException(status_code=400, detail="Too many dialogue lines")
    if not LANG_CODE_RE.match(source_lang):
        raise HTTPException(status_code=400, detail="Invalid language code")
    to_translate = [l for l in lines if (l.original_text or "").strip()]
    if not to_translate:
        return {"lines": [l.model_dump() for l in lines]}

    translated = await asyncio.to_thread(
        translate_texts_to_khmer,
        [l.original_text for l in to_translate],
        source_lang,
    )
    for l, km in zip(to_translate, translated):
        l.khmer_text = km
    return {"lines": [l.model_dump() for l in lines]}


@app.post("/api/synthesize-line")
async def synthesize_single_line(req: SynthesizeLineRequest):
    pdir = _project_dir(req.project_id)
    text = (req.line.khmer_text or req.line.original_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Line has no Khmer text to synthesize")

    out_wav = pdir / "audio" / f"{req.line.id}_{uuid.uuid4().hex[:6]}.wav"
    slot_dur = max(0.4, req.line.end - req.line.start)
    pitch = req.line.pitch_override if req.line.pitch_override is not None else req.character.pitch
    speed = req.line.speed_override if req.line.speed_override is not None else req.character.speed

    _, dur = await synthesize_khmer_clip(
        text=text,
        output_wav=str(out_wav),
        base_voice=req.character.base_voice,
        pitch=pitch,
        speed=speed,
        volume=req.character.volume,
        effect=req.character.effect,
        target_max_duration=slot_dur,
        auto_fit_timing=req.auto_fit_timing,
        provider_id=req.character.tts_provider,
        cache_dir=str(pdir / "audio" / "cache"),
    )
    return {
        "line_id": req.line.id,
        "audio_path": str(out_wav),
        "audio_url": f"/api/files/{req.project_id}/audio/{out_wav.name}",
        "audio_duration": round(dur, 2),
        "status": "ready",
    }


@app.post("/api/synthesize-all")
async def synthesize_all_lines(req: SynthesizeAllRequest):
    pdir = _project_dir(req.project_id)
    for l in req.lines:
        if l.audio_path:
            _assert_inside_dir(l.audio_path, pdir)

    char_map = {c.id: c for c in req.characters}
    default_char = req.characters[0] if req.characters else _default_characters()[0]

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    _set_job(job_id, "running", 2, "Preparing batch voice synthesis...")

    async def _worker():
        try:
            sem = asyncio.Semaphore(2)
            updated = [l.model_copy() for l in req.lines]
            total = max(1, len(updated))
            done_count = 0
            cache_dir = str(pdir / "audio" / "cache")

            async def _synth_one(line: DialogueLine):
                nonlocal done_count
                txt = (line.khmer_text or line.original_text or "").strip()
                if not txt or (line.custom_audio and line.audio_path and os.path.exists(line.audio_path)):
                    done_count += 1
                    return

                ch = char_map.get(line.character_id, default_char)
                out_wav = pdir / "audio" / f"{line.id}_{uuid.uuid4().hex[:6]}.wav"
                slot_dur = max(0.4, line.end - line.start)
                pitch = line.pitch_override if line.pitch_override is not None else ch.pitch
                speed = line.speed_override if line.speed_override is not None else ch.speed

                async with sem:
                    try:
                        _, dur = await synthesize_khmer_clip(
                            text=txt,
                            output_wav=str(out_wav),
                            base_voice=ch.base_voice,
                            pitch=pitch,
                            speed=speed,
                            volume=ch.volume,
                            effect=ch.effect,
                            target_max_duration=slot_dur,
                            auto_fit_timing=req.auto_fit_timing,
                            provider_id=ch.tts_provider,
                            cache_dir=cache_dir,
                        )
                        line.audio_path = str(out_wav)
                        line.audio_duration = round(dur, 2)
                        line.status = "ready"
                    except Exception:
                        line.status = "error"
                    finally:
                        done_count += 1
                        pct = int((done_count / total) * 100)
                        _set_job(
                            job_id,
                            "running",
                            pct,
                            f"Synthesizing voices ({done_count}/{total})...",
                        )

            await asyncio.gather(*[_synth_one(l) for l in updated])
            _set_job(
                job_id,
                "done",
                100,
                f"Generated {done_count} Khmer voice clips",
                {"lines": [l.model_dump() for l in updated]},
            )
        except Exception as exc:
            _set_job(job_id, "error", 0, str(exc))

    asyncio.create_task(_worker())
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/lines/{line_id}/upload-audio")
async def upload_custom_line_audio(
    project_id: str,
    line_id: str,
    file: UploadFile = File(...),
    pitch: float = Form(0.0),
    speed: float = Form(1.0),
    volume: float = Form(1.0),
    effect: str = Form("none"),
):
    pdir = _project_dir(project_id)
    if not re.match(r"^[a-zA-Z0-9_-]{1,64}$", line_id):
        raise HTTPException(status_code=400, detail="Invalid line ID")
    ext = Path(file.filename or "voice.wav").suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported audio format")

    raw_path = pdir / "work" / f"custom_{line_id}_{uuid.uuid4().hex[:6]}{ext}"
    out_wav = pdir / "audio" / f"{line_id}_custom_{uuid.uuid4().hex[:6]}.wav"
    await _stream_upload_bounded(file, raw_path, MAX_ASSET_BYTES)

    try:
        dur = await asyncio.to_thread(
            process_voice_audio,
            str(raw_path),
            str(out_wav),
            max(-10.0, min(10.0, pitch)),
            max(0.5, min(2.2, speed)),
            max(0.0, min(3.0, volume)),
            effect,
            False,
        )
    finally:
        raw_path.unlink(missing_ok=True)

    return {
        "line_id": line_id,
        "audio_path": str(out_wav),
        "audio_url": f"/api/files/{project_id}/audio/{out_wav.name}",
        "audio_duration": round(dur, 2),
        "custom_audio": True,
        "status": "ready",
    }


@app.post("/api/export")
async def start_export(req: ExportRequest):
    pdir = _project_dir(req.project_id)

    # Validate all paths belong strictly inside this project sandbox
    if req.logo and req.logo.path:
        req.logo.path = _assert_inside_dir(req.logo.path, pdir)
    for l in req.lines:
        if l.audio_path:
            l.audio_path = _assert_inside_dir(l.audio_path, pdir)

    pj = pdir / "project.json"
    video_path = None
    if pj.exists():
        data = json.loads(pj.read_text(encoding="utf-8"))
        video_path = _assert_inside_dir(data.get("video_path"), pdir)
    if not video_path or not os.path.exists(video_path):
        matches = list(pdir.glob("source_video.*"))
        if matches:
            video_path = str(matches[0])
        else:
            raise HTTPException(status_code=400, detail="No video loaded in project")

    raw_name = Path(req.output_filename or f"khmer_dubbed_{uuid.uuid4().hex[:6]}.mp4").name
    safe_name = "".join(c for c in raw_name if c.isalnum() or c in "._- ").strip() or "khmer_dubbed.mp4"
    if not safe_name.lower().endswith(".mp4"):
        safe_name += ".mp4"
    output_mp4 = (pdir / "exports" / safe_name).resolve()
    if not output_mp4.is_relative_to((pdir / "exports").resolve()):
        raise HTTPException(status_code=400, detail="Invalid output filename")

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    _set_job(job_id, "running", 2, "Queued for MP4 export...")

    async def _worker():
        async with HEAVY_JOB_SEM:
            try:
                def _cb(pct: int, msg: str):
                    _set_job(job_id, "running", pct, msg)

                await asyncio.to_thread(
                    export_dubbed_video,
                    video_path,
                    str(output_mp4),
                    str(pdir / "work"),
                    req.characters,
                    req.lines,
                    req.logo,
                    req.effects,
                    req.audio_mix,
                    _cb,
                )
                _set_job(
                    job_id,
                    "done",
                    100,
                    "Video export complete!",
                    {
                        "download_url": f"/api/files/{req.project_id}/export/{safe_name}",
                        "local_path": str(output_mp4),
                        "filename": safe_name,
                    },
                )
            except Exception as exc:
                _set_job(job_id, "error", 0, str(exc))

    asyncio.create_task(_worker())
    return {"job_id": job_id}


@app.get("/api/files/{project_id}/{kind}/{filename}")
def serve_project_file(project_id: str, kind: str, filename: str):
    pdir = _project_dir(project_id)
    safe_name = Path(filename).name
    if kind in ("video", "asset"):
        base = pdir
    elif kind == "audio":
        base = pdir / "audio"
    elif kind == "export":
        base = pdir / "exports"
    else:
        raise HTTPException(status_code=400, detail="Invalid file kind")

    target = (base / safe_name).resolve()
    if not target.is_relative_to(base.resolve()) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(str(target))


@app.get("/api/previews/{filename}")
def serve_preview_audio(filename: str):
    safe_name = Path(filename).name
    target = (PREVIEW_DIR / safe_name).resolve()
    if not target.is_relative_to(PREVIEW_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404, detail="Preview not found")
    return FileResponse(str(target), media_type="audio/wav")


@app.get("/")
def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    resp = HTMLResponse(index_path.read_text(encoding="utf-8"))
    if not IS_DESKTOP_MODE:
        resp.set_cookie(
            key="khmerdub_token",
            value=API_TOKEN,
            httponly=False,
            samesite="strict",
            path="/",
        )
    return resp


if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
