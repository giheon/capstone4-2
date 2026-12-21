"""Destination policy is independent of the pipeline profile. Only exported copies pass here."""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: Literal["off", "basic", "detail"] = "off"
    destinations: list[Literal["langsmith", "phoenix", "langfuse"]] = Field(default_factory=list)


class Target(BaseModel):
    url: str
    ui: str = ""
    basic_project: str
    detail_project: str = ""
    key: SecretStr | None = None
    detail_key: SecretStr | None = None
    public_key: str = ""
    detail_public_key: str = ""
    # Optional per-project Collector receiver; credentials for the final sink live on the collector.
    basic_project_ui: str = ""
    detail_project_ui: str = ""
    basic_receiver: str = ""
    detail_receiver: str = ""

    @model_validator(mode="after")
    def endpoints(self):
        for url in filter(
            None,
            [
                self.url,
                self.ui,
                self.basic_receiver,
                self.detail_receiver,
                self.basic_project_ui,
                self.detail_project_ui,
            ],
        ):
            parsed = urlparse(url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("invalid observability endpoint")
        if self.basic_project == self.detail_project:
            raise ValueError("the two retention periods require separate projects")
        return self


class Settings(BaseModel):
    targets: dict[Literal["langsmith", "phoenix", "langfuse"], Target] = Field(default_factory=dict)
    service: Recording = Field(default_factory=Recording)
    team_token: SecretStr | None = None
    basic_days: int = Field(90, ge=1)
    detail_days: int = Field(30, ge=1)
    queue_hours: int = Field(24, ge=1)
    queue_bytes: int = Field(64 << 20, ge=65536)

    @model_validator(mode="after")
    def service_policy(self):
        if self.service.level == "detail":
            raise ValueError("general service permits off/basic")
        return self


def load(core):
    path = os.environ.get("PRIVFRAME_OBSERVABILITY_CONFIG") or core.observability_config
    if path:
        return Settings.model_validate_json(Path(path).read_bytes())
    if core.langsmith_api_key:
        target = Target(
            url=core.langsmith_endpoint or "https://api.smith.langchain.com",
            key=core.langsmith_api_key,
            basic_project=core.langsmith_project,
        )
        return Settings(
            targets={"langsmith": target}, service=Recording(level="basic", destinations=["langsmith"])
        )
    return Settings()


# Only credential and media exclusion. Names, number plates, OCR and legal prose remain intact.
_CREDENTIAL = re.compile(
    r"(authorization|api.?key|password|secret|access.?token|refresh.?token|cookie|signature)", re.I
)
_MEDIA_KEYS = {
    "image",
    "images",
    "image_url",
    "image_data",
    "video",
    "video_url",
    "media",
    "attachments",
    "file_data",
    "base64",
    "bytes",
}
_MEDIA_TEXT = re.compile(r"data:(?:image|video|application/octet-stream)/?[^\s,]*,[a-zA-Z0-9+/=_%-]+", re.I)
_INLINE_KEY = re.compile(
    r"(?i)\b(?:bearer\s+|basic\s+(?=[A-Za-z0-9+/]{12})|(?:x-api-key|api[_-]?key|access[_-]?token|password)\s*[=:]\s*[\"']?)[A-Za-z0-9._+/=-]+"
)
_B64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{256,}={0,2}")


@dataclass
class ExportText:
    secrets: tuple[str, ...] = field(repr=False)

    def clean(self, obj):
        if isinstance(obj, str):
            if obj.lstrip().startswith(("{", "[")):
                try:
                    parsed = json.loads(obj)
                    safe = self.clean(parsed)
                    if parsed != safe:
                        return json.dumps(safe, ensure_ascii=False)
                except (ValueError, RecursionError):
                    pass
            for token in self.secrets:
                if token:
                    obj = obj.replace(token, "[credential]")
            return _INLINE_KEY.sub("[credential]", _B64.sub("[binary]", _MEDIA_TEXT.sub("[media]", obj)))
        if isinstance(obj, dict):
            if str(obj.get("type", "")).lower() in {
                "image",
                "image_url",
                "input_image",
                "video",
                "input_video",
                "media",
                "file",
                "input_file",
            }:
                return None
            return {
                str(k): self.clean(v)
                for k, v in obj.items()
                if not _CREDENTIAL.search(str(k))
                and str(k).lower() not in _MEDIA_KEYS
                and not isinstance(v, (bytes, bytearray))
            }
        if isinstance(obj, (tuple, list)):
            return [v for x in obj if (v := self.clean(x)) is not None]
        if isinstance(obj, (int, float, bool)) or obj is None:
            return obj
        return None  # never stringify arbitrary model objects, file handles or binary buffers
