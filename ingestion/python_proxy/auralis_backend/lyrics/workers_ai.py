"""Structured text inference for Behind the Lyrics using Workers AI."""
import json
import os
import re

import requests

_DEFAULT_MODEL = "@cf/meta/llama-3.1-8b-instruct"


def song_model_config(server):
    account = (os.environ.get("WORKER_AI_ACCOUNT_ID") or
               getattr(server, "AURALIS_R2_ACCOUNT_ID", "") or "").strip()
    token = os.environ.get("WORKER_AI_API_TOKEN", "").strip()
    model = os.environ.get("NEATIE_LYRICS_WORKERS_AI_MODEL", _DEFAULT_MODEL).strip()
    if (token and re.fullmatch(r"[a-fA-F0-9]{32}", account)
            and re.fullmatch(r"@cf/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", model)):
        return account, token, model
    return None


def call_song_model(config, messages, schema, *, temperature):
    account, token, model = config
    response = requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": schema},
            "temperature": temperature,
            "max_tokens": 700,
            "stream": False,
        },
        timeout=(3, 12),
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("success") is not True or not isinstance(payload.get("result"), dict):
        raise ValueError("workers_ai_missing_result")
    result = payload["result"].get("response")
    if isinstance(result, str):
        result = json.loads(result)
    if not isinstance(result, dict):
        raise ValueError("workers_ai_invalid_json")
    return result
