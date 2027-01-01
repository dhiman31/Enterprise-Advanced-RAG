"""Groq chat-model initialization through LangChain's provider-agnostic API."""

from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

load_dotenv()

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


class LLMConfigurationError(RuntimeError):
    """Raised when the Groq model cannot be configured."""


@lru_cache(maxsize=1)
def get_chat_model():
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise LLMConfigurationError(
            "GROQ_API_KEY is missing. Add your Groq API key to backend/.env."
        )

    model_name = os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip()
    if not model_name:
        model_name = DEFAULT_GROQ_MODEL

    # The provider prefix selects LangChain's langchain-groq integration.
    return init_chat_model(
        f"groq:{model_name}",
        temperature=float(os.getenv("GROQ_TEMPERATURE", "0.1")),
        max_tokens=int(os.getenv("GROQ_MAX_TOKENS", "2048")),
        reasoning_format="hidden",
        request_timeout=float(os.getenv("GROQ_TIMEOUT_SECONDS", "60")),
        max_retries=2,
    )
