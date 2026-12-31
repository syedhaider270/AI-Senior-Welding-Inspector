"""The single CrewAI agent: inspect, advise, answer."""
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

import yaml  # noqa: E402
from crewai import LLM, Agent  # noqa: E402
from crewai_files import FileBytes, ImageFile  # noqa: E402
from google.genai import types  # noqa: E402
from pydantic import BaseModel, ValidationError  # noqa: E402

from . import prompts  # noqa: E402
from .schemas import Advisory, InspectionResult  # noqa: E402

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "agent.yaml"
T = TypeVar("T", bound=BaseModel)
log = logging.getLogger("weldinspect")
TRANSIENT = ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "timed out")


class AgentError(RuntimeError):
    """A failure with a message that is safe to show to the user."""


def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH, encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    config["model"] = os.getenv("GEMINI_MODEL") or config["model"]
    return config


def build_agent(api_key: str, model: str, thinking: str) -> Agent:
    config = load_config()
    llm = LLM(model=f"gemini/{model}", api_key=api_key,
              temperature=config["temperature"],
              thinking_config=types.ThinkingConfig(thinking_level=thinking))
    return Agent(role=config["role"], goal=config["goal"], backstory=config["backstory"],
                 llm=llm, allow_delegation=False, max_iter=3, max_retry_limit=0, verbose=False)


def friendly(exc: Exception) -> str:
    text = str(exc)
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        return "Gemini rate limit or daily quota reached. Wait and retry, or check AI Studio."
    if "API key" in text or "401" in text or "403" in text:
        return "Gemini rejected the API key. Check GEMINI_API_KEY."
    if "404" in text or "NOT_FOUND" in text:
        return "The configured model is not available. Change GEMINI_MODEL."
    if isinstance(exc, (ValidationError, json.JSONDecodeError, ValueError)):
        return "The model returned an unreadable answer. Please try again."
    if any(code in text for code in ("500", "502", "503", "504", "UNAVAILABLE", "timed out")):
        return ("Google's model service returned a server error on both Gemma models. "
                "Your findings are kept; wait a minute and try again.")
    return f"The request to Gemini failed ({type(exc).__name__}). Please try again."


def with_retry(call: Callable[[], Any], attempts: int = 4,
               sleep: Callable[[float], None] = time.sleep) -> Any:
    """Retry rate limits and server errors with backoff; retry bad JSON once."""
    for attempt in range(attempts):
        try:
            return call()
        except Exception as exc:  # CrewAI and the SDK raise several unrelated types
            transient = any(mark in str(exc) for mark in TRANSIENT)
            bad_output = isinstance(exc, ValueError) and attempt == 0
            if attempt == attempts - 1 or not (transient or bad_output):
                raise AgentError(friendly(exc)) from exc
            sleep(2 ** (attempt + 1))


def run_with_fallback(call: Callable[[str], Any], sleep: Callable[[float], None] = time.sleep) -> Any:
    """Run call(model) on the main model, then on the other one if Google's side fails."""
    config = load_config()
    models = list(dict.fromkeys([config["model"], config["fallback_model"]]))
    for position, model in enumerate(models):
        last = position == len(models) - 1
        try:
            return with_retry(lambda: call(model), attempts=3, sleep=sleep)
        except AgentError as exc:
            cause = str(exc.__cause__)
            log.warning("Model %s failed: %s", model, cause[:500])
            if last or not any(mark in cause for mark in TRANSIENT):
                raise


def parse_reply(raw: str, schema: type[T]) -> T:
    """Return the first JSON object in the reply that satisfies the schema."""
    decoder = json.JSONDecoder()
    for start, char in enumerate(raw):
        if char != "{":
            continue
        try:
            return schema.model_validate(decoder.raw_decode(raw, start)[0])
        except (json.JSONDecodeError, ValidationError):
            continue
    raise ValueError("No valid JSON object in the model reply")


def _structured(api_key: str, prompt: str, schema: type[T],
                files: Optional[dict] = None) -> T:
    # The schema goes in the prompt and Python validates the reply, so this does not
    # depend on the model supporting native structured output.
    prompt += ("\n\nReply with one JSON object only, no other text, matching this JSON schema:\n"
               + json.dumps(schema.model_json_schema()))

    # Only the photo inspection needs deep thinking.
    level = load_config()["thinking_level" if files else "text_thinking_level"]

    def call(model: str) -> T:
        agent = build_agent(api_key, model, level)
        return parse_reply(agent.kickoff(prompt, input_files=files).raw, schema)

    return run_with_fallback(call)


def inspect_image(api_key: str, jpeg: bytes) -> InspectionResult:
    image = ImageFile(source=FileBytes(data=jpeg, filename="weld.jpg"))
    return _structured(api_key, prompts.INSPECT, InspectionResult, {"weld": image})


def advise(api_key: str, data: dict) -> Advisory:
    return _structured(api_key, prompts.ADVISE.format(data=json.dumps(data)), Advisory)


def answer(api_key: str, question: str, data: dict, history: list[dict]) -> str:
    recent = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:]) or "(none)"
    prompt = prompts.ANSWER.format(data=json.dumps(data), history=recent,
                                   question=question[:1000])
    level = load_config()["text_thinking_level"]
    return run_with_fallback(
        lambda model: build_agent(api_key, model, level).kickoff(prompt).raw)
