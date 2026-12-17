"""Load model settings from the project .env file and the environment."""

import os
from pathlib import Path
from typing import Mapping


PROJECT_ENV = Path(__file__).resolve().parent.parent / ".env"
CONFIG_KEYS = ("DATATALK_LLM_ENDPOINT", "DATATALK_LLM_MODEL", "DATATALK_LLM_API_KEY")


def load_config(path: Path = PROJECT_ENV, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Read simple KEY=value lines; .env values take precedence over the environment."""
    env = os.environ if environ is None else environ
    config = {key: env.get(key, "") for key in CONFIG_KEYS}
    if not path.exists():
        return config
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key:
            raise ValueError(f".env 第 {line_number} 行格式错误，应为 KEY=value。")
        if key not in CONFIG_KEYS:
            continue
        value = value.strip()
        if value.startswith(('"', "'")):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f".env 第 {line_number} 行的引号未闭合。")
            value = value[1:-1]
        config[key] = value
    return config
