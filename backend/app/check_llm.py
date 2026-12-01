"""LLM setup check.

Usage (in the backend folder):
    python -m app.check_llm            # tests the configuration and a single sample diagnosis
    python -m app.check_llm --models   # lists the Gemini models available with your key

The sample request is fully synthetic; no real student data is sent.
"""

import argparse
import sys

from .config import get_settings
from .services.ai_service import AIRequest, AIService, AnswerItem, GeminiProvider, ai_status


def main() -> int:
    parser = argparse.ArgumentParser(description="LLM connection check")
    parser.add_argument("--models", action="store_true", help="List available Gemini models")
    args = parser.parse_args()

    s = get_settings()
    status = ai_status()
    print(f"LLM_PROVIDER = {s.llm_provider!r}")
    print(f"Key          = {'set (' + str(len(s.llm_api_key.strip())) + ' characters)' if s.llm_api_key.strip() else 'MISSING'}")
    print(f"Model        = {status['model'] or '-'}")
    print(f"Fallbacks    = {', '.join(status.get('fallback_models') or []) or '-'}")
    if not status["enabled"]:
        print(f"\n✗ LLM disabled. Reason: {status['issue'] or 'LLM_PROVIDER=none'}")
        print("  backend/.env must contain LLM_PROVIDER=gemini and LLM_API_KEY=<your key>.")
        return 1

    if args.models:
        provider = GeminiProvider()
        models = provider.list_models()
        print(f"\n{len(models)} models supporting generateContent:")
        for m in models:
            print(f"  {m}{'   ← selected' if m == provider.model else ''}")
        return 0

    print("\nSending a sample (synthetic) diagnosis request…")
    svc = AIService(min_interval=0, budget_seconds=0)
    out = svc.analyze(
        AIRequest(
            question_id="Q1",
            question_text="What is the result of 3/5 + 1/5?",
            correct_answer="4/5",
            concept="Adding fractions with like denominators",
            subject="Mathematics",
            topic="Fractions",
            grade=7,
            learning_objective="Adding fractions.",
            answers=[
                AnswerItem("A01", "4/10", "I added the tops and the bottoms."),
                AnswerItem("A02", "4/5", "3 fifths and 1 fifth make 4 fifths."),
            ],
        )
    )
    if out is None:
        print(f"✗ No valid response received. Calls: {svc.stats.calls}, errors: {svc.stats.failures}")
        for n in svc.stats.notes:
            print(f"  - {n}")
        if svc.stats.unavailable:
            print("  The models are currently busy (HTTP 503) or not responding — a temporary issue on Google's side.")
            print("  Try again in a few minutes; the analysis cannot run until the models respond.")
        else:
            print("  See the warning logs above for details. For model names: python -m app.check_llm --models")
        return 1
    print(f"✓ Gemini connection works (responding model: {svc.last_model}); response matches the schema:\n")
    print(out.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
