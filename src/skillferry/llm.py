"""Optional bring-your-own-key LLM access. Nothing here runs by default.

skillferry's core — install, sync, validate, doctor, export, rollback —
is deterministic file work and never touches the network. This module is
reached only from ``skillferry describe --ai`` (or ``--ollama``), typed
explicitly by the user, and only then if a key or a local model is
configured. There is no bundled key, no account, no telemetry, and no
dependency: one POST through the standard library's ``urllib`` to an
OpenAI-compatible ``/chat/completions`` endpoint.

Configuration is environment only, so a key never lands in a config file
someone commits:

    SKILLFERRY_LLM_API_KEY   your key (falls back to OPENAI_API_KEY)
    SKILLFERRY_LLM_BASE_URL  default https://api.openai.com/v1
    SKILLFERRY_LLM_MODEL     default gpt-4o-mini (llama3.2 for Ollama)

Two deliberate safety choices:

* ``OPENAI_API_KEY`` is only used with the default OpenAI base URL. Point
  ``SKILLFERRY_LLM_BASE_URL`` somewhere else and you must set
  ``SKILLFERRY_LLM_API_KEY`` for that provider — an ambient OpenAI key is
  never shipped to a third-party endpoint by surprise.
* Ollama (``--ollama``, or a base URL on port 11434) is treated as local:
  no key is required and no ``Authorization`` header is sent at all.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
OLLAMA_BASE_URL = "http://localhost:11434/v1"
OLLAMA_MODEL = "llama3.2"

#: (url, headers, payload, timeout) -> parsed JSON body. Injectable so
#: tests exercise the whole path with a fake and never open a socket.
Transport = Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]]


class LLMError(RuntimeError):
    """The optional AI call failed. The offline result still stands."""


@dataclass(frozen=True)
class LLMConfig:
    api_key: str | None
    base_url: str
    model: str
    provider: str  # "openai-compatible" or "ollama"

    @property
    def configured(self) -> bool:
        """True when a call can be attempted: a key, or a local model."""
        return self.provider == "ollama" or bool(self.api_key)

    def public_dict(self) -> dict[str, str]:
        """Config safe to print. The key is never in here, in any form."""
        return {"provider": self.provider, "base_url": self.base_url,
                "model": self.model}


def resolve_llm_config(env: Mapping[str, str] | None = None,
                       ollama: bool = False) -> LLMConfig:
    env = os.environ if env is None else env
    base = (env.get("SKILLFERRY_LLM_BASE_URL") or "").strip().rstrip("/")
    model = (env.get("SKILLFERRY_LLM_MODEL") or "").strip()
    key = (env.get("SKILLFERRY_LLM_API_KEY") or "").strip() or None

    if ollama or ":11434" in base:
        return LLMConfig(api_key=None, base_url=base or OLLAMA_BASE_URL,
                         model=model or OLLAMA_MODEL, provider="ollama")
    if not base:
        base = DEFAULT_BASE_URL
        # Ambient OPENAI_API_KEY only ever goes to OpenAI itself.
        key = key or (env.get("OPENAI_API_KEY") or "").strip() or None
    return LLMConfig(api_key=key, base_url=base,
                     model=model or DEFAULT_MODEL,
                     provider="openai-compatible")


def _urllib_transport(url: str, headers: dict[str, str],
                      payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300].strip()
        raise LLMError(f"LLM endpoint returned HTTP {exc.code}"
                       + (f": {detail}" if detail else "")) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"could not reach the LLM endpoint at {url} ({exc})") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LLMError("LLM endpoint did not return JSON") from exc


def chat(config: LLMConfig, messages: list[dict[str, str]],
         transport: Transport | None = None, timeout: float = 60.0) -> str:
    """One OpenAI-compatible chat completion; returns the reply text."""
    if not config.configured:
        raise LLMError("no API key configured")
    url = config.base_url
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    headers = ({"Authorization": f"Bearer {config.api_key}"}
               if config.api_key else {})
    payload = {"model": config.model, "messages": messages, "temperature": 0.2}
    body = (transport or _urllib_transport)(url, headers, payload, timeout)
    try:
        text = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("LLM response had no choices[0].message.content") from exc
    if not isinstance(text, str) or not text.strip():
        raise LLMError("LLM returned an empty suggestion")
    return text.strip()
