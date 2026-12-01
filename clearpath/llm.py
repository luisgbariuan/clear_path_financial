"""The one place the app talks to Claude.

Every model call goes through `LLM.call()`, which:
  - picks the model and effort for each pipeline step (one config)
  - asks for structured output validated into a Pydantic model
  - turns API errors, refusals, and truncation into LLMError, so callers can
    mark the review incomplete instead of crashing or passing silently
  - optionally records responses to disk and replays them, so tests and the
    demo's cached examples run without network access or cost
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from clearpath.models import Model

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class StepConfig:
    model: str
    effort: str  # low | medium | high | xhigh | max


# Starting picks. The Stage 8 evaluation decides the final choice.
STEPS: dict[str, StepConfig] = {
    "segment": StepConfig("claude-haiku-5-5", "low"),  # label line ranges with roles
    "extract": StepConfig("claude-opus-5-5", "medium"),  # the hard part: implied claims, scope
    "repair": StepConfig("claude-haiku-5-5", "low"),  # re-copy one quote verbatim
    "judge": StepConfig("claude-opus-5-5", "medium"),  # open review: judgment over the whole ad
    "transcribe": StepConfig("claude-opus-5-5", "low"),  # type out the text in an image or scanned page
    "rewrite": StepConfig("claude-opus-5-5", "medium"),  # draft fixed wording for the flagged paragraphs
    "baseline": StepConfig("claude-opus-5-5", "medium"),  # evaluation only: the single-prompt alternative
}
# USD per million tokens (input, output), for the evaluation's cost estimate.
PRICES = {"claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.10, 0.50)}
# Models that support server-side refusal fallbacks: if the model declines,
# the API retries the same request on a fallback model inside the same call.
_FALLBACK_MODELS = {"claude-opus-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """A model call that produced no usable output."""


class Mode(StrEnum):
    LIVE = "live"  # call the API; if a recording exists and the API fails, use it (marked cached)
    REPLAY = "replay"  # recordings only; never touches the network (tests)
    RECORD = "record"  # replay what's recorded; call the API only for new requests, and save them
    # The app: reuse a recorded or earlier answer to an identical request (marked cached);
    # otherwise call the API and remember the answer in memory (never written to disk).
    CACHED = "cached"


class CallMeta(Model):
    step: str
    model: str
    seconds: float
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False  # served from a recording, not a live call


def api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    try:  # Streamlit secrets, when running inside the app or a local secrets.toml
        import streamlit as st

        return st.secrets.get("ANTHROPIC_API_KEY") or None
    except Exception:
        return None


class LLM:
    def __init__(self, mode: Mode = Mode.LIVE, recordings: Path | None = None,
                 client: anthropic.Anthropic | None = None, memory: dict | None = None):
        self.mode = mode
        self.recordings = recordings
        self._client = client
        self.memory = memory if memory is not None else {}  # CACHED mode; may be shared between sessions
        self.live_allowed = True  # the app turns this off when a usage cap is reached
        self.live_calls = 0  # how many calls actually went to the API
        self._lock = threading.Lock()  # extraction and the open review call in parallel

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            key = api_key()
            if not key:
                raise LLMError("No ANTHROPIC_API_KEY is configured, so live review is unavailable.")
            self._client = anthropic.Anthropic(api_key=key, timeout=120, max_retries=2)
        return self._client

    # -- recordings ---------------------------------------------------------

    def _key(self, step: str, system: str, user: str | list[dict], output_model: type[BaseModel]) -> str:
        cfg = STEPS[step]
        payload = json.dumps(
            {"model": cfg.model, "effort": cfg.effort, "system": system, "user": user,
             "schema": output_model.model_json_schema()},
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:24]

    def _path(self, step: str, key: str) -> Path | None:
        return self.recordings / step / f"{key}.json" if self.recordings else None

    def _load(self, path: Path | None, output_model: type[T]) -> tuple[T, CallMeta] | None:
        if path is None or not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = CallMeta(**data["meta"]).model_copy(update={"cached": True})
        return output_model.model_validate(data["output"]), meta

    def _save(self, path: Path | None, output: BaseModel, meta: CallMeta) -> None:
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"meta": meta.model_dump(), "output": output.model_dump(mode="json")},
                                   indent=2) + "\n", encoding="utf-8")

    # -- the call -----------------------------------------------------------

    def call(self, step: str, system: str, user: str | list[dict], output_model: type[T]) -> tuple[T, CallMeta]:
        """`user` is the prompt text, or a list of content blocks (text, image, PDF document)."""
        key = self._key(step, system, user, output_model)
        path = self._path(step, key)
        if self.mode is not Mode.LIVE:
            recorded = self._load(path, output_model)
            if recorded is not None:
                return recorded
        if self.mode is Mode.REPLAY:
            raise LLMError(f"No recording for this {step} request (record it with CLEARPATH_RECORD=1).")
        if self.mode is Mode.CACHED:
            if key in self.memory:
                output, meta = self.memory[key]
                return output, meta.model_copy(update={"cached": True})
            if not self.live_allowed:
                raise LLMError("The live review limit has been reached, so only cached results are available.")
        try:
            output, meta = self._live(step, system, user, output_model)
        except LLMError:
            recorded = self._load(path, output_model) if self.mode is Mode.LIVE else None
            if recorded is None:
                raise
            return recorded  # provider unavailable: fall back to a labeled cached result
        with self._lock:
            self.live_calls += 1
            if self.mode is Mode.CACHED:
                if len(self.memory) > 1000:  # keep memory bounded on a long-running server
                    self.memory.clear()
                self.memory[key] = (output, meta)
        if self.mode is Mode.RECORD:
            self._save(path, output, meta)
        return output, meta

    def _live(self, step: str, system: str, user: str | list[dict], output_model: type[T]) -> tuple[T, CallMeta]:
        cfg = STEPS[step]
        kwargs = dict(
            model=cfg.model, max_tokens=16000, system=system,
            output_config={"effort": cfg.effort}, output_format=output_model,
            messages=[{"role": "user", "content": user}],
        )
        started = time.perf_counter()
        try:
            if cfg.model in _FALLBACK_MODELS:
                response = self.client.beta.messages.parse(
                    betas=[_FALLBACK_BETA], fallbacks="default", **kwargs)
            else:
                response = self.client.messages.parse(**kwargs)
        except anthropic.AuthenticationError as e:
            raise LLMError("The Anthropic API key was rejected.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("The model provider is rate-limiting requests; try again shortly.") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Couldn't reach the model provider (network error or timeout).") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"The model provider returned an error ({e.status_code}).") from e
        seconds = round(time.perf_counter() - started, 2)

        if response.stop_reason == "refusal":
            raise LLMError("The model declined to process this content.")
        if response.stop_reason == "max_tokens":
            raise LLMError("The model's answer was cut off before it finished.")
        if response.parsed_output is None:
            raise LLMError("The model's answer didn't match the expected structure.")
        meta = CallMeta(step=step, model=response.model, seconds=seconds,
                        input_tokens=response.usage.input_tokens,
                        output_tokens=response.usage.output_tokens)
        return response.parsed_output, meta
