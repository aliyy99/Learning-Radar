"""LLM setup check.

Usage (in the backend folder):
    python -m app.check_llm            # checks the configuration and that the model answers
    python -m app.check_llm --models   # lists the models available with your key

No student data and no questions are sent; the model is only asked to return a tiny JSON object.
"""

import argparse
import json
import sys
import time

from .config import get_settings
from .services.ai_service import CloudLLMProvider, LLMRateLimited, LLMUnavailable, ai_status, extract_json_object, get_provider

_PING_SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def main() -> int:
    parser = argparse.ArgumentParser(description="LLM connection check")
    parser.add_argument("--models", action="store_true", help="List the models available with your key")
    args = parser.parse_args()

    s = get_settings()
    status = ai_status()
    print(f"LLM_PROVIDER = {s.llm_provider!r}")
    print(f"Key          = {'set (' + str(len(s.llm_api_key.strip())) + ' characters)' if s.llm_api_key.strip() else 'MISSING'}")
    print(f"Model        = {status['model'] or '-'}")
    print(f"Fallbacks    = {', '.join(status.get('fallback_models') or []) or '-'}")
    if not status["enabled"]:
        print(f"\n✗ LLM disabled. Reason: {status['issue'] or 'LLM_PROVIDER=none'}")
        print("  backend/.env must contain LLM_PROVIDER=cloud, LLM_API_KEY=<your key> and LLM_MODEL=<model name>.")
        return 1

    if args.models:
        provider = CloudLLMProvider()
        models = provider.list_models()
        print(f"\n{len(models)} models supporting generateContent:")
        for m in models:
            print(f"  {m}{'   ← selected' if m == provider.model else ''}")
        return 0

    print("\nAsking the model for a short JSON reply…")
    provider = get_provider()
    try:
        raw = provider.complete_vision_json(
            "Reply with a JSON object only.", 'Return {"ok": true}.', [], schema=_PING_SCHEMA,
            deadline=time.monotonic() + s.llm_timeout_seconds,
        )
    except LLMRateLimited:
        print("✗ The quota/rate limit of your key is exceeded (HTTP 429). Try again later.")
        return 1
    except LLMUnavailable as exc:
        print(f"✗ The models are busy or not responding ({exc}). This is usually temporary; try again in a few minutes.")
        return 1
    except Exception as exc:
        print(f"✗ The request failed: {exc}")
        print("  Check the key and the model name (python -m app.check_llm --models).")
        return 1
    data = extract_json_object(raw)
    if not data or data.get("ok") is not True:
        print(f"✗ The model answered, but not with the expected JSON: {raw[:200]!r}")
        return 1
    print(f"✓ The AI connection works (responding model: {getattr(provider, 'last_model_used', None)}): {json.dumps(data)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
