"""Web calls use the paired Mac worker; the optional local profile uses loopback."""
import json
import os
from pathlib import Path
import httpx
from .relay import broker

QWEN = "http://127.0.0.1:11435"


def local_mode():
    return os.getenv("FOODSEEK_LOCAL") == "1"


def local_models():
    try:
        with httpx.Client(timeout=3, trust_env=False) as client:
            response = client.get(QWEN + "/v1/models")
            response.raise_for_status()
            return [row["id"] for row in response.json()["data"]]
    except (httpx.HTTPError, KeyError, ValueError):
        return []


def models():
    return local_models() if local_mode() else broker.status().get("models", [])


def local_chat(payload):
    with httpx.Client(timeout=95, trust_env=False) as client:
        response=client.post(QWEN + "/v1/chat/completions", json=payload)
        response.raise_for_status()
        return response.json()


def complete(payload):
    return local_chat(payload) if local_mode() else broker.request("chat",payload)


def shared_library():
    return {} if local_mode() else broker.status().get("library", {})


def search_library(query, limit=6, filters=None):
    from . import store

    if shared_library():
        results = broker.request("library_search", {"query": query, "limit": limit, "filters": filters})
        if results:
            return results
    return store.search_local(query, limit=limit, filters=filters)


def graph_settings(password=""):
    if local_mode():
        saved = Path(__file__).resolve().parents[1] / "runtime/node-graph.json"
        if not password and saved.is_file():
            return json.loads(saved.read_text())
        return {"uri":"bolt://127.0.0.1:7687","user":os.getenv("FOODSEEK_NEO4J_USER","neo4j"),
                "database":os.getenv("FOODSEEK_NEO4J_DATABASE","foodseek"),"password":password}
    if broker.status().get("graph"):
        return {"relay":True,"database":"foodseek"}
    return None
