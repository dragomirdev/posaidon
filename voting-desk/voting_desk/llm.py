"""Calls a model on Databricks and insists on a valid JSON answer."""
from __future__ import annotations

import json
import re
import time

import requests


class ModelError(Exception):
    pass


def text_of(content) -> str:
    """Some models return plain text, others a list of reasoning and text blocks."""
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content or ""


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the answer holds no JSON object")
    try:
        d = json.loads(m.group())
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}") from None
    if not isinstance(d, dict):
        raise ValueError("the answer is not a JSON object")
    return d


class DatabricksModel:
    def __init__(self, workspace):
        self.cfg = workspace.config

    def chat(self, model: str, messages: list[dict]) -> str:
        body = {"model": model, "messages": messages, "max_tokens": 3000, "temperature": 0}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "medium"
        url = f"{self.cfg.host.rstrip('/')}/ai-gateway/mlflow/v1/chat/completions"
        for attempt in range(5):
            try:
                r = requests.post(url, headers=self.cfg.authenticate(), json=body, timeout=120)
            except (requests.ConnectionError, requests.Timeout) as e:
                error = type(e).__name__
            else:
                if r.ok:
                    return text_of(r.json()["choices"][0]["message"]["content"])
                error = f"HTTP {r.status_code}: {r.text[:300]}"
                if r.status_code != 429 and r.status_code < 500:
                    break
            if attempt < 4:
                time.sleep(3 * 2 ** attempt)
        raise ModelError(f"{model}: {error}")


def ask(llm, model: str, system: str, user: str, check):
    """One question, one chance to correct a bad answer. `check` validates and converts it."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(2):
        answer = llm.chat(model, messages)
        try:
            return check(parse_json(answer))
        except ValueError as e:
            problem = str(e)
            messages += [{"role": "assistant", "content": answer or "(empty)"},
                         {"role": "user", "content": f"Your answer was refused: {problem}. Send the corrected JSON object only."}]
    raise ModelError(f"no valid answer from {model}: {problem}")
