"""Speech settings shared by the API and the standalone AWS tools."""

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[4] / ".env"


class VoiceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        frozen=True,
        extra="ignore",
    )
    aws_profile: str | None = None
    voice_enabled: bool = False
    voice_aws_region: str = Field(default="us-east-1", pattern=r"^[a-z0-9-]+$")
    voice_transcribe_language: Literal["es-US", "es-ES", "es-MX"] = "es-US"
    voice_polly_voice_id: Literal["Lupe", "Pedro", "Carlos", "Mia", "Andres", "Lucia", "Sergio"] = "Lupe"
    voice_polly_engine: Literal["neural", "generative"] = "neural"
    voice_custom_vocabulary: str = Field(default="", max_length=200, pattern=r"^[A-Za-z0-9._-]*$")
    voice_max_recording_seconds: int = Field(default=20, ge=1, le=30)
    voice_max_speech_chars: int = Field(default=12000, ge=3000, le=24000)

    @model_validator(mode="after")
    def validate_voice(self) -> "VoiceSettings":
        if self.voice_polly_voice_id == "Carlos" and self.voice_polly_engine != "generative":
            raise ValueError("Polly voice Carlos requires the generative engine")
        return self
