"""Pydantic models with strict validation bounds for KhmerDub Studio."""

from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class Character(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(..., min_length=1, max_length=120)
    preset_id: str = Field("hero_male", max_length=64)
    base_voice: str = Field("km-KH-PisethNeural", max_length=64)
    tts_provider: str = Field("edge_tts", max_length=40)
    pitch: float = Field(0.0, ge=-10.0, le=10.0)
    speed: float = Field(1.0, ge=0.5, le=2.2)
    volume: float = Field(1.0, ge=0.0, le=3.0)
    effect: str = Field("none", max_length=40)
    color: str = Field("#E5A93B", max_length=24)


class DialogueLine(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    start: float = Field(..., ge=0.0, le=86400.0)
    end: float = Field(..., ge=0.1, le=86400.0)
    original_text: str = Field("", max_length=4000)
    khmer_text: str = Field("", max_length=4000)
    character_id: str = Field("char_1", min_length=1, max_length=64)
    audio_path: Optional[str] = Field(None, max_length=1024)
    audio_duration: Optional[float] = Field(None, ge=0.0, le=3600.0)
    custom_audio: bool = False
    speed_override: Optional[float] = Field(None, ge=0.5, le=2.2)
    pitch_override: Optional[float] = Field(None, ge=-10.0, le=10.0)
    status: str = Field("pending", max_length=24)


class LogoConfig(BaseModel):
    enabled: bool = False
    path: Optional[str] = Field(None, max_length=1024)
    position: Literal["top-left", "top-right", "bottom-left", "bottom-right", "center"] = "top-right"
    scale_percent: float = Field(14.0, ge=3.0, le=60.0)
    opacity: float = Field(0.85, ge=0.05, le=1.0)
    margin_px: int = Field(24, ge=0, le=400)


class VideoEffectsConfig(BaseModel):
    preset: str = Field("none", max_length=40)
    aspect_ratio: Literal["original", "9:16", "16:9", "1:1"] = "original"
    brightness: float = Field(0.0, ge=-0.4, le=0.4)
    contrast: float = Field(1.0, ge=0.5, le=1.8)
    saturation: float = Field(1.0, ge=0.0, le=2.0)
    warmth: float = Field(0.0, ge=-0.4, le=0.4)
    vignette: bool = False
    flip_horizontal: bool = False
    fade_in: float = Field(0.0, ge=0.0, le=15.0)
    fade_out: float = Field(0.0, ge=0.0, le=15.0)
    burn_subtitles: bool = False
    subtitle_font_size: int = Field(22, ge=10, le=72)
    subtitle_margin_v: int = Field(28, ge=0, le=300)


class AudioMixConfig(BaseModel):
    original_volume: float = Field(0.22, ge=0.0, le=1.5)
    dub_volume: float = Field(1.15, ge=0.0, le=2.5)
    auto_duck: bool = True
    auto_fit_timing: bool = True


class ProjectState(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field("Untitled Khmer Dub", max_length=160)
    video_path: Optional[str] = Field(None, max_length=1024)
    video_duration: float = Field(0.0, ge=0.0, le=86400.0)
    video_width: int = Field(1280, ge=64, le=7680)
    video_height: int = Field(720, ge=64, le=4320)
    video_has_audio: bool = True
    characters: List[Character] = Field(default_factory=list, max_length=100)
    lines: List[DialogueLine] = Field(default_factory=list, max_length=5000)
    logo: LogoConfig = Field(default_factory=LogoConfig)
    effects: VideoEffectsConfig = Field(default_factory=VideoEffectsConfig)
    audio_mix: AudioMixConfig = Field(default_factory=AudioMixConfig)


class TranscribeRequest(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    model_size: Literal["tiny", "base", "small", "medium"] = "base"
    source_lang: str = Field("auto", max_length=16)
    auto_translate: bool = True
    auto_synthesize: bool = False


class TranslateRequest(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    source_lang: str = Field("auto", max_length=16)
    line_ids: Optional[List[str]] = Field(None, max_length=5000)


class SynthesizeLineRequest(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    line: DialogueLine
    character: Character
    auto_fit_timing: bool = True


class SynthesizeAllRequest(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    characters: List[Character] = Field(..., max_length=100)
    lines: List[DialogueLine] = Field(..., max_length=5000)
    auto_fit_timing: bool = True


class VoicePreviewRequest(BaseModel):
    text: str = Field("សួស្តី! នេះគឺជាសំឡេងសាកល្បងសម្រាប់បញ្ចូលសំឡេងភាពយន្ត។", max_length=600)
    base_voice: str = Field("km-KH-PisethNeural", max_length=64)
    pitch: float = Field(0.0, ge=-10.0, le=10.0)
    speed: float = Field(1.0, ge=0.5, le=2.2)
    effect: str = Field("none", max_length=40)


class ExportRequest(BaseModel):
    project_id: str = Field(..., min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    output_filename: Optional[str] = Field(None, max_length=120)
    characters: List[Character] = Field(..., max_length=100)
    lines: List[DialogueLine] = Field(..., max_length=5000)
    logo: LogoConfig
    effects: VideoEffectsConfig
    audio_mix: AudioMixConfig
