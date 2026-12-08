import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

CONFIG = json.loads((Path(__file__).resolve().parent / "kyc_assistant" / "ollama_config.yaml").read_text(encoding="utf-8"))
OLLAMA_URL = os.environ.get("KYC_OLLAMA_URL", CONFIG["ollama_url"]).rstrip("/")
CHAT_MODEL = os.environ.get("KYC_CHAT_MODEL", CONFIG["chat_model"])
EMBED_MODEL = os.environ.get("KYC_EMBED_MODEL", CONFIG["embedding_model"])
OPENER = build_opener(ProxyHandler({}))


def ollama(path, payload=None, timeout=10):
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request(OLLAMA_URL + path, data=data, headers={"Content-Type": "application/json"})
    with OPENER.open(request, timeout=timeout) as response:
        return json.load(response)


def model_status():
    try:
        tags = {item["name"] for item in ollama("/api/tags", timeout=2)["models"]}
        return {"ready": CHAT_MODEL in tags, "model": CHAT_MODEL, "embedding": EMBED_MODEL in tags,
                "message": "" if CHAT_MODEL in tags else f"Install the chat model with ollama pull {CHAT_MODEL}."}
    except (HTTPError, URLError, TimeoutError, KeyError, ValueError):
        return {"ready": False, "model": CHAT_MODEL, "embedding": False,
                "message": "Start Ollama to enable the local Q&A assistant."}
