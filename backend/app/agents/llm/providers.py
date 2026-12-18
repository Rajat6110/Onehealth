"""LLM provider interface.

LLMs never produce evidence, findings, hypotheses or numbers that drive decisions. They only turn an
already-structured, already-verified payload into readable prose, and that prose is stored apart from
the structured statements and checked by the verification agent.

Providers: ``offline`` (deterministic templates, default, no network), ``gemini`` and ``openrouter``
(OpenAI-compatible). Keys come only from environment variables.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

log = logging.getLogger("sentinel.llm")


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    tokens: int = 0
    calls: int = 1
    latency_ms: int = 0
    fell_back: bool = False
    error: str | None = None


class LLMProvider:
    name = "base"

    def __init__(self, model: str | None = None):
        self.model = model or "n/a"

    def summarize(self, system: str, payload: dict) -> LLMResult:  # pragma: no cover - interface
        raise NotImplementedError


class OfflineProvider(LLMProvider):
    """Deterministic, template-based prose assembled only from the structured payload."""

    name = "offline"

    def __init__(self, model: str | None = None):
        super().__init__("template-v1")

    def summarize(self, system: str, payload: dict) -> LLMResult:
        kind = payload.get("kind")
        if kind == "agent":
            findings = payload.get("findings", [])
            if not findings:
                text = f"{payload['agent_label']} found no reportable pattern in the available data."
            else:
                parts = [f"{f['statement']} [{', '.join(f['evidence_codes'])}]" for f in findings[:4]]
                text = f"{payload['agent_label']}: " + " ".join(parts)
            if payload.get("missing"):
                text += " Missing: " + "; ".join(m["item"] for m in payload["missing"][:3]) + "."
        elif kind == "investigation":
            lead = payload.get("leading_hypothesis")
            text = (f"Statistical anomaly review for {payload['pathogen']} in {payload['place']} ({payload['window']}). "
                    f"{payload['n_evidence']} evidence items from {payload['n_groups']} independent source group(s). ")
            if lead:
                text += f"Best-supported explanation so far: {lead['title']} ({lead['status'].lower()}). "
            text += f"Verification: {payload['verification_status'].replace('_', ' ').lower()}. "
            if payload.get("is_synthetic"):
                text += "All underlying data are SIMULATED. "
            text += "This is decision support only; no outbreak has been declared and qualified review is required."
        else:
            text = json.dumps(payload)[:500]
        return LLMResult(text=text, provider=self.name, model=self.model, tokens=0, calls=0)


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, model: str | None = None):
        super().__init__(model or "gemini-2.0-flash")
        self.key = get_settings().gemini_api_key
        if not self.key:
            raise RuntimeError("GEMINI_API_KEY is not set")

    def summarize(self, system: str, payload: dict) -> LLMResult:
        s = get_settings()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, default=str)}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 600}}
        t0 = time.perf_counter()
        r = httpx.post(url, params={"key": self.key}, json=body, timeout=s.llm_timeout_seconds)
        r.raise_for_status()
        data = r.json()
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        tokens = int(data.get("usageMetadata", {}).get("totalTokenCount", 0))
        return LLMResult(text=text.strip(), provider=self.name, model=self.model, tokens=tokens, latency_ms=int((time.perf_counter() - t0) * 1000))


class OpenRouterProvider(LLMProvider):
    name = "openrouter"

    def __init__(self, model: str | None = None):
        super().__init__(model or "google/gemini-2.0-flash-001")
        s = get_settings()
        self.key = s.openrouter_api_key
        self.base = s.openrouter_base_url.rstrip("/")
        if not self.key:
            raise RuntimeError("OPENROUTER_API_KEY is not set")

    def summarize(self, system: str, payload: dict) -> LLMResult:
        s = get_settings()
        t0 = time.perf_counter()
        r = httpx.post(f"{self.base}/chat/completions", headers={"Authorization": f"Bearer {self.key}"}, timeout=s.llm_timeout_seconds,
                       json={"model": self.model, "temperature": 0.1, "max_tokens": 600,
                             "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload, default=str)}]})
        r.raise_for_status()
        data = r.json()
        text = data["choices"][0]["message"]["content"]
        tokens = int(data.get("usage", {}).get("total_tokens", 0))
        return LLMResult(text=text.strip(), provider=self.name, model=self.model, tokens=tokens, latency_ms=int((time.perf_counter() - t0) * 1000))


PROVIDERS = {"offline": OfflineProvider, "gemini": GeminiProvider, "openrouter": OpenRouterProvider}


def build(name: str, model: str | None = None) -> LLMProvider:
    if name not in PROVIDERS:
        raise RuntimeError(f"Unknown LLM provider '{name}'")
    return PROVIDERS[name](model)


class LLMClient:
    """Primary provider with bounded retries and a fallback provider (offline by default)."""

    def __init__(self, primary: str | None = None, fallback: str | None = None, model: str | None = None):
        s = get_settings()
        self.primary_name = primary or s.llm_provider
        self.fallback_name = fallback or s.llm_fallback_provider
        self.model = model or s.llm_model
        self.max_retries = s.llm_max_retries
        try:
            self.primary = build(self.primary_name, self.model)
            self.init_error = None
        except Exception as exc:
            log.warning("primary LLM provider unavailable: %s", exc)
            self.primary = None
            self.init_error = str(exc)
        self.fallback = build(self.fallback_name) if self.fallback_name != self.primary_name or self.primary is None else None

    @property
    def label(self) -> tuple[str, str]:
        p = self.primary or self.fallback or OfflineProvider()
        return p.name, p.model

    def summarize(self, system: str, payload: dict) -> LLMResult:
        last_error = self.init_error
        if self.primary is not None:
            for attempt in range(self.max_retries + 1):
                try:
                    res = self.primary.summarize(system, payload)
                    res.calls = max(res.calls, attempt + 1) if self.primary.name != "offline" else 0
                    return res
                except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError, KeyError, IndexError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    retryable = not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in (429, 500, 502, 503, 504)
                    if not retryable:
                        break
                    time.sleep(min(2 ** attempt, 8))
        fb = self.fallback or OfflineProvider()
        res = fb.summarize(system, payload)
        res.fell_back = self.primary is None or self.primary.name != fb.name
        res.error = last_error
        return res


EV_CODE = re.compile(r"EV-\d{3,}")
