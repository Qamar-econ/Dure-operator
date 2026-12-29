"""Thin wrapper around a local GGUF model run by llama.cpp (llama-cpp-python).

The model only ever returns JSON that matches a schema we give it (grammar-constrained
decoding). If llama.cpp is not installed or the model file is missing, `available` is False
and callers fall back to rules. Nothing here touches the network.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class LocalLLM:
    def __init__(self, model_path: str, n_ctx: int = 4096, n_threads: int = 0, max_tokens: int = 512,
                 expected_sha256: str = ""):
        self.model_path = model_path
        self.max_tokens = max_tokens
        self.available = False
        self.error = ""
        self._llm = None
        self._lock = threading.Lock()
        self.last_latency_s: float | None = None
        if not model_path:
            self.error = "no model configured"
            return
        if not Path(model_path).exists():
            self.error = f"model file not found: {model_path}"
            return
        # Only load a model whose fingerprint the operator registered: a swapped or tampered
        # file is refused, and the market falls back to rules.
        from ..security import sha256_file
        if not expected_sha256:
            self.error = "model fingerprint (SHA-256) not configured; model not loaded"
            return
        if sha256_file(model_path).lower() != expected_sha256.lower().strip():
            self.error = "model file fingerprint does not match; model not loaded"
            return
        try:
            from llama_cpp import Llama  # type: ignore
            kw = dict(model_path=model_path, n_ctx=n_ctx, verbose=False)
            if n_threads:
                kw["n_threads"] = n_threads
            self._llm = Llama(**kw)
            self.available = True
        except Exception as e:  # llama.cpp missing or model failed to load
            self.error = f"llama.cpp unavailable: {e}"

    def json(self, system: str, user: str, schema: dict, max_tokens: int | None = None,
             temperature: float = 0.1, top_p: float = 0.95, seed: int | None = None) -> dict | None:
        """Grammar-constrained JSON: the model can only write text that matches `schema`."""
        if not self.available:
            return None
        with self._lock:
            t0 = time.time()
            try:
                kw = {"seed": seed} if seed is not None else {}
                out = self._llm.create_chat_completion(
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    response_format={"type": "json_object", "schema": schema},
                    temperature=temperature, top_p=top_p,
                    max_tokens=max_tokens or self.max_tokens, **kw,
                )
                text = out["choices"][0]["message"]["content"]
                return json.loads(text)
            except Exception as e:
                self.error = f"inference failed: {e}"
                return None
            finally:
                self.last_latency_s = round(time.time() - t0, 2)

    def chat(self, messages: list[dict], max_tokens: int = 60) -> str | None:
        """Plain greedy chat completion, for a model fine-tuned to answer in its own format."""
        if not self.available:
            return None
        with self._lock:
            t0 = time.time()
            try:
                out = self._llm.create_chat_completion(messages=messages, temperature=0, max_tokens=max_tokens)
                return out["choices"][0]["message"]["content"]
            except Exception as e:
                self.error = f"inference failed: {e}"
                return None
            finally:
                self.last_latency_s = round(time.time() - t0, 2)

    def complete(self, prompt: str, max_tokens: int = 60, stop: list[str] | None = None) -> str | None:
        """Raw greedy completion of a prompt written in the model's exact chat layout (the fine-tuned reader is
        trained on that layout, so no template is applied here)."""
        if not self.available:
            return None
        with self._lock:
            t0 = time.time()
            try:
                # the prompt already starts with <|begin_of_text|>: tokenized as text it would get a second one
                # (llama.cpp adds its own), which the fine-tune never saw in training
                p = self._llm.tokenize(prompt.encode("utf-8"), add_bos=False, special=True) \
                    if prompt.startswith("<|begin_of_text|>") else prompt
                out = self._llm.create_completion(prompt=p, temperature=0, max_tokens=max_tokens,
                                                  stop=stop or ["<|eot_id|>", "\n"])
                return out["choices"][0]["text"]
            except Exception as e:
                self.error = f"inference failed: {e}"
                return None
            finally:
                self.last_latency_s = round(time.time() - t0, 2)

    def complete_json(self, prompt: str, schema: dict, max_tokens: int = 220, temperature: float = 0.4,
                      top_p: float = 0.9, seed: int | None = None) -> dict | None:
        """Grammar-constrained JSON from a prompt written in the model's exact chat layout (Dure's fine-tunes are
        trained on that layout, so no chat template is applied: what the model sees here is what it saw in training)."""
        if not self.available:
            return None
        with self._lock:
            t0 = time.time()
            try:
                from llama_cpp import LlamaGrammar  # type: ignore
                key = json.dumps(schema, sort_keys=True)
                cache = self.__dict__.setdefault("_grammars", {})
                if key not in cache:
                    if len(cache) > 32:
                        cache.clear()
                    cache[key] = LlamaGrammar.from_json_schema(json.dumps(schema), verbose=False)
                p = self._llm.tokenize(prompt.encode("utf-8"), add_bos=False, special=True) \
                    if prompt.startswith("<|begin_of_text|>") else prompt
                kw = {"seed": seed} if seed is not None else {}
                out = self._llm.create_completion(prompt=p, grammar=cache[key], temperature=temperature, top_p=top_p,
                                                  max_tokens=max_tokens, **kw)
                return json.loads(out["choices"][0]["text"])
            except Exception as e:
                self.error = f"inference failed: {e}"
                return None
            finally:
                self.last_latency_s = round(time.time() - t0, 2)

    def info(self) -> dict:
        return {"available": self.available, "model": Path(self.model_path).name if self.model_path else None,
                "error": self.error or None, "last_latency_s": self.last_latency_s}
