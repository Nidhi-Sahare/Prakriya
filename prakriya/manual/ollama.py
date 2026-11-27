"""Client for Ollama's local chat API."""
from dataclasses import dataclass

import httpx


class OllamaError(Exception):
    pass


class OllamaOutputError(Exception):
    pass


@dataclass(frozen=True)
class Ollama:
    host: str = "http://127.0.0.1:11434"
    text_model: str | None = None
    vision_model: str | None = None
    timeout_s: float = 120

    def chat(self, model: str, system: str, content: str, *, schema: dict | None = None,
             image: str | None = None) -> str:
        message = {"role": "user", "content": content}
        if image:
            message["images"] = [image]
        payload = {"model": model, "stream": False, "options": {"temperature": 0},
                   "messages": [{"role": "system", "content": system}, message]}
        if schema is not None:
            payload["format"] = schema
        try:
            with httpx.Client(timeout=self.timeout_s, trust_env=False) as client:
                response = client.post(f"{self.host.rstrip('/')}/api/chat", json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise OllamaError(f"Ollama model '{model}' is unavailable. Check that it is installed.") from exc
            raise OllamaError(f"Ollama returned HTTP {exc.response.status_code} for model '{model}'.") from exc
        except httpx.HTTPError as exc:
            raise OllamaError("Ollama could not be reached or timed out.") from exc
        try:
            text = response.json()["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("empty message")
        except (ValueError, KeyError, TypeError) as exc:
            raise OllamaOutputError("Ollama returned an invalid message.") from exc
        return text
