from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import dotenv_values
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent

# python-dotenv does not strip a trailing "# comment" on an otherwise-empty
# unquoted value (e.g. "FOO=          # explanation"), so lines like that in
# .env.example leak the comment text in as the value if copied verbatim into
# a real .env. Strip it ourselves before anything touches os.environ.
_INLINE_COMMENT_RE = re.compile(r"\s+#.*$")


def _load_env_file(path: Path) -> None:
    for key, raw_value in dotenv_values(path).items():
        if key in os.environ or raw_value is None:
            continue
        value = raw_value.strip()
        # dotenv already drops leading whitespace before parsing the value, so
        # a comment on an otherwise-empty line arrives with no separating
        # whitespace of its own (e.g. value == "# explanation").
        if value.startswith("#"):
            value = ""
        else:
            value = _INLINE_COMMENT_RE.sub("", value).strip()
        if value:
            # Leave genuinely empty values unset so Optional fields fall back
            # to their Python default instead of failing to parse "" as e.g. int.
            os.environ[key] = value


_ENV_PATH = ROOT / ".env"
if _ENV_PATH.exists():
    _load_env_file(_ENV_PATH)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    groq_api_keys_raw: str = Field(default="", alias="GROQ_API_KEYS")
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_temperature: float = 0.2
    llm_reasoning_effort: str = "medium"
    llm_include_reasoning: bool = True
    llm_max_tokens: int = 4096

    google_oauth_client_secrets: Path = ROOT / "secrets" / "client_secret.json"
    google_token_path: Path = ROOT / "secrets" / "token.json"
    google_sheet_title_prefix: str = "Employee Data"
    google_drive_folder_id: str | None = None
    google_sheet_open_browser: bool = True

    excel_backend: str = "com"
    excel_visible: bool = True
    excel_close_after_save: bool = False

    default_row_count: int = 25
    faker_locale: str = "en_US"
    faker_seed: int | None = None

    output_dir: Path = ROOT / "output"
    trace_dir: Path = ROOT / "traces"
    memory_path: Path = ROOT / "memory" / "history.json"
    max_tool_retries: int = 3
    retry_backoff_seconds: float = 2.0
    max_agent_iterations: int = 15
    tools_enabled_raw: str = Field(default="", alias="TOOLS_ENABLED")
    log_level: str = "INFO"
    trace_html: bool = True

    @field_validator("google_drive_folder_id", mode="before")
    @classmethod
    def _empty_to_none(cls, v):
        return v or None

    @property
    def groq_api_keys(self) -> list[str]:
        return [k.strip() for k in self.groq_api_keys_raw.split(",") if k.strip()]

    @groq_api_keys.setter
    def groq_api_keys(self, value: list[str]) -> None:
        self.groq_api_keys_raw = ",".join(value)

    @property
    def tools_enabled(self) -> list[str]:
        return [k.strip() for k in self.tools_enabled_raw.split(",") if k.strip()]


def _collect_groq_keys() -> list[str]:
    """GROQ_API_KEYS=a,b,c OR numbered GROQ_API_KEY_1..N (as provided in .env)."""
    import os

    csv_val = os.environ.get("GROQ_API_KEYS", "")
    keys = [k.strip() for k in csv_val.split(",") if k.strip()]
    if keys:
        return keys
    numbered = []
    i = 1
    while True:
        val = os.environ.get(f"GROQ_API_KEY_{i}")
        if not val:
            break
        numbered.append(val.strip())
        i += 1
    if numbered:
        return numbered
    single = os.environ.get("GROQ_API_KEY")
    return [single.strip()] if single else []


def load_settings() -> Settings:
    settings = Settings()
    if not settings.groq_api_keys:
        settings.groq_api_keys = _collect_groq_keys()
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    settings.trace_dir.mkdir(parents=True, exist_ok=True)
    settings.memory_path.parent.mkdir(parents=True, exist_ok=True)
    if not settings.groq_api_keys:
        raise RuntimeError(
            "No Groq API key found. Set GROQ_API_KEYS (or GROQ_API_KEY_1..N) "
            "in .env — see .env.example."
        )
    return settings
