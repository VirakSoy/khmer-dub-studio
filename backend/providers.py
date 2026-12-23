"""Pluggable provider abstractions for scalable TTS, ASR, and Translation backends."""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple


class BaseTTSProvider(ABC):
    """Interface for Text-to-Speech providers (Edge-TTS, ElevenLabs, Google Cloud TTS, etc.)."""

    provider_id: str = "base"

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        output_wav: str,
        base_voice: str,
        pitch: float = 0.0,
        speed: float = 1.0,
        volume: float = 1.0,
        effect: str = "none",
        target_max_duration: Optional[float] = None,
        auto_fit_timing: bool = False,
        cache_dir: Optional[str] = None,
    ) -> Tuple[str, float]:
        """Synthesize text into a processed WAV file and return (path, duration_seconds)."""


class BaseASRProvider(ABC):
    """Interface for Speech-to-Text providers (faster-whisper, WhisperX, Cloud ASR)."""

    provider_id: str = "base"

    @abstractmethod
    def transcribe(
        self,
        audio_wav_path: str,
        model_size: str = "base",
        source_lang: str = "auto",
    ) -> Tuple[List[Dict], str]:
        """Return (list of {start, end, text}, detected_lang)."""


class BaseTranslatorProvider(ABC):
    """Interface for Translation providers (Google, MyMemory, Gemini, OpenAI)."""

    provider_id: str = "base"

    @abstractmethod
    def translate_batch(self, texts: List[str], source_lang: str = "auto", target_lang: str = "km") -> List[str]:
        """Translate a list of strings into target_lang."""


class ProviderRegistry:
    """Central registry enabling zero-friction addition of new AI voice/ASR/translation engines."""

    def __init__(self) -> None:
        self.tts: Dict[str, BaseTTSProvider] = {}
        self.asr: Dict[str, BaseASRProvider] = {}
        self.translators: Dict[str, BaseTranslatorProvider] = {}

    def register_tts(self, provider: BaseTTSProvider) -> None:
        self.tts[provider.provider_id] = provider

    def register_asr(self, provider: BaseASRProvider) -> None:
        self.asr[provider.provider_id] = provider

    def register_translator(self, provider: BaseTranslatorProvider) -> None:
        self.translators[provider.provider_id] = provider

    def get_tts(self, provider_id: str = "edge_tts") -> BaseTTSProvider:
        if provider_id in self.tts:
            return self.tts[provider_id]
        return next(iter(self.tts.values()))

    def get_asr(self, provider_id: str = "faster_whisper") -> BaseASRProvider:
        if provider_id in self.asr:
            return self.asr[provider_id]
        return next(iter(self.asr.values()))

    def get_translator(self, provider_id: str = "resilient_khmer") -> BaseTranslatorProvider:
        if provider_id in self.translators:
            return self.translators[provider_id]
        return next(iter(self.translators.values()))


registry = ProviderRegistry()
