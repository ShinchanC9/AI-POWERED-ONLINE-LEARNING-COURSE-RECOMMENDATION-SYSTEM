"""Ollama provider for the local Qwen model.

* Talks only to a loopback Ollama server unless explicitly allowed otherwise.
* JSON-schema constrained output (Ollama structured outputs), thinking disabled.
* One generation at a time: the 6 GB laptop GPU must not hold several contexts.
* Circuit breaker: after a failure, calls fail fast for ``cooldown_s`` so a dead
  or overloaded server never adds its timeout to every user request.
"""
from __future__ import annotations

import ipaddress
import logging
import threading
import time
from urllib.parse import urlparse

import httpx

from llm.provider import LLMBusy, LLMError, LLMResult, LLMUnavailable

log = logging.getLogger("llm.ollama")


def _is_loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, *, timeout_s: float = 60.0, num_ctx: int = 4096,
                 keep_alive: str = "10m", cooldown_s: float = 30.0, queue_wait_s: float = 20.0,
                 allow_remote: bool = False, transport: httpx.BaseTransport | None = None) -> None:
        if urlparse(base_url).scheme not in ("http", "https"):
            raise ValueError("Ollama base URL must be http(s)")
        if not allow_remote and not _is_loopback(base_url):
            raise ValueError("Ollama base URL must be a loopback address (set LLM_ALLOW_REMOTE to override)")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive
        self.cooldown_s = cooldown_s
        self.queue_wait_s = queue_wait_s
        self._client = httpx.Client(base_url=self.base_url, transport=transport,
                                    timeout=httpx.Timeout(timeout_s, connect=3.0))
        self._slot = threading.Semaphore(1)
        self._down_until = 0.0
        self._health: tuple[float, bool] = (0.0, False)

    # ------------------------------------------------------------ circuit breaker
    def _trip(self, why: str) -> None:
        self._down_until = time.monotonic() + self.cooldown_s
        log.warning("LLM unavailable for %.0fs: %s", self.cooldown_s, why)

    def available(self) -> bool:
        """Cheap readiness check (cached 15 s): server up and the model installed."""
        now = time.monotonic()
        if now < self._down_until:
            return False
        if now - self._health[0] < 15:
            return self._health[1]
        try:
            r = self._client.get("/api/tags", timeout=2.0)
            ok = r.status_code == 200 and any(m.get("name") == self.model for m in r.json().get("models", []))
        except (httpx.HTTPError, ValueError):
            ok = False
        self._health = (now, ok)
        return ok

    # ------------------------------------------------------------ generation
    def chat(self, system: str, user: str, *, schema: dict, max_tokens: int, temperature: float = 0.2
             ) -> LLMResult:
        if time.monotonic() < self._down_until:
            raise LLMUnavailable("circuit open")
        if not self._slot.acquire(timeout=self.queue_wait_s):
            raise LLMBusy("generation slot busy")
        try:
            t0 = time.perf_counter()
            r = self._client.post("/api/chat", json={
                "model": self.model,
                "stream": False,
                "think": False,
                "keep_alive": self.keep_alive,
                "format": schema,
                "options": {"temperature": temperature, "top_p": 0.9, "num_ctx": self.num_ctx,
                            "num_predict": max_tokens, "seed": 7},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            })
            if r.status_code != 200:
                self._trip(f"HTTP {r.status_code}")
                raise LLMError(f"Ollama returned HTTP {r.status_code}")
            data = r.json()
            text = (data.get("message") or {}).get("content") or ""
            if data.get("done_reason") == "length":
                raise LLMError("output truncated at max_tokens")
            return LLMResult(text=text, model=self.model, prompt_tokens=int(data.get("prompt_eval_count") or 0),
                             output_tokens=int(data.get("eval_count") or 0),
                             latency_ms=int((time.perf_counter() - t0) * 1000),
                             load_ms=int((data.get("load_duration") or 0) / 1e6))
        except httpx.HTTPError as exc:
            self._trip(type(exc).__name__)
            raise LLMUnavailable(type(exc).__name__) from exc
        except ValueError as exc:            # invalid JSON envelope from the server
            raise LLMError("invalid response envelope") from exc
        finally:
            self._slot.release()

    def warm_up(self) -> None:
        """Load the model into GPU memory ahead of the first user request (optional)."""
        try:
            self._client.post("/api/generate", json={"model": self.model, "keep_alive": self.keep_alive},
                              timeout=120.0)
        except httpx.HTTPError as exc:
            log.warning("LLM warm-up failed: %s", type(exc).__name__)

    def close(self) -> None:
        self._client.close()
