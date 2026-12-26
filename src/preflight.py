"""Check assignment demo prerequisites before modifying demo records."""
import os
from src.config import active_llm_provider


def require_model() -> None:
    if os.getenv("SHRAMII_OFFLINE_TESTS") == "1":
        return
    if active_llm_provider() == "deterministic_fallback":
        raise RuntimeError("Add one supported LLM API key to .env. Offline tests are not live model evidence.")
