"""Thin HTTP client for the QueryMind API. Every page goes through here, so
connection errors, auth failures and validation errors all surface as one
APIError with a message that's safe to show in the UI."""

import json
import os
from collections.abc import Iterator
from typing import Any

import httpx
import streamlit as st

DEFAULT_API_URL = os.getenv("QUERYMIND_API_URL", "http://localhost:8000")
DEFAULT_API_KEY = os.getenv("QUERYMIND_API_KEY", "")

# Chat can be slow on the very first request: the API downloads the ~2 GB
# reranker model before it can answer.
_STREAM_TIMEOUT = httpx.Timeout(10.0, read=600.0)


class APIError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _base_url() -> str:
    return st.session_state.get("api_url", DEFAULT_API_URL).strip().rstrip("/")


def _client(timeout: float | httpx.Timeout = 30.0) -> httpx.Client:
    key = st.session_state.get("api_key", DEFAULT_API_KEY).strip()
    headers = {"X-API-Key": key} if key else {}
    return httpx.Client(base_url=_base_url(), headers=headers, timeout=timeout)


def _raise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    if resp.status_code == 401:
        raise APIError("Invalid or missing API key. Set it under API settings in the sidebar.", 401)
    if resp.status_code == 429:
        raise APIError("Too many requests. Wait a minute and try again.", 429)
    try:
        detail = resp.json().get("detail", resp.text)
    except ValueError:
        detail = resp.text
    if isinstance(detail, list):  # FastAPI validation errors
        detail = "; ".join(str(d.get("msg", d)) for d in detail)
    raise APIError(str(detail) or f"Request failed ({resp.status_code})", resp.status_code)


def _request(method: str, path: str, *, timeout: float = 30.0, **kwargs) -> Any:
    try:
        with _client(timeout) as client:
            resp = client.request(method, path, **kwargs)
    except httpx.ConnectError as exc:
        raise APIError(f"Can't reach the API at {_base_url()}. Is it running?") from exc
    except httpx.TimeoutException as exc:
        raise APIError("The API took too long to respond.") from exc
    except httpx.HTTPError as exc:
        raise APIError(f"Request failed: {exc}") from exc
    _raise_for_status(resp)
    return resp.json() if resp.content else None


# Health

def health() -> dict:
    """Returns the readiness payload. A 503 still carries per-service
    checks, so it's returned rather than raised."""
    try:
        with _client(10.0) as client:
            resp = client.get("/health/ready")
    except httpx.HTTPError as exc:
        raise APIError(f"Can't reach the API at {_base_url()}.") from exc
    if resp.status_code in (200, 503):
        return resp.json()
    _raise_for_status(resp)
    return {}


# Documents

def list_documents(limit: int = 100, offset: int = 0) -> dict:
    return _request("GET", "/documents", params={"limit": limit, "offset": offset})


def upload_document(filename: str, content: bytes, chunking_strategy: str, force: bool) -> dict:
    return _request(
        "POST",
        "/documents",
        timeout=120.0,
        files={"file": (filename, content)},
        data={"chunking_strategy": chunking_strategy, "force": str(force).lower()},
    )


def ingest_url(url: str, chunking_strategy: str, force: bool) -> dict:
    return _request(
        "POST",
        "/documents/url",
        json={"url": url, "chunking_strategy": chunking_strategy, "force": force},
    )


# Chat

def stream_chat(
    query: str, conversation_id: str | None = None, document_id: str | None = None
) -> Iterator[tuple[str, dict]]:
    """Yields (event_name, data) pairs from the /chat/stream SSE endpoint."""
    payload = {"query": query, "conversation_id": conversation_id, "document_id": document_id}
    try:
        with _client(_STREAM_TIMEOUT) as client, client.stream(
            "POST", "/chat/stream", json=payload
        ) as resp:
            if not resp.is_success:
                resp.read()
                _raise_for_status(resp)

            event, data_lines = "message", []
            for line in resp.iter_lines():
                if line == "":  # blank line ends one event
                    if data_lines:
                        yield event, json.loads("\n".join(data_lines))
                    event, data_lines = "message", []
                elif line.startswith(":"):  # keep-alive comment
                    continue
                elif line.startswith("event:"):
                    event = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[len("data:"):].lstrip())
            if data_lines:
                yield event, json.loads("\n".join(data_lines))
    except httpx.ConnectError as exc:
        raise APIError(f"Can't reach the API at {_base_url()}. Is it running?") from exc
    except httpx.TimeoutException as exc:
        raise APIError("The answer took too long. Try again.") from exc


# Evaluation

def list_eval_questions() -> list[dict]:
    return _request("GET", "/eval/questions")


def create_eval_question(question: str, expected_answer: str, document_id: str | None) -> dict:
    return _request(
        "POST",
        "/eval/questions",
        json={"question": question, "expected_answer": expected_answer, "document_id": document_id},
    )


def delete_eval_question(question_id: str) -> None:
    _request("DELETE", f"/eval/questions/{question_id}")


def start_eval_run() -> dict:
    return _request("POST", "/eval/runs")


def list_eval_runs() -> list[dict]:
    return _request("GET", "/eval/runs")


def get_eval_run(run_id: str) -> dict:
    return _request("GET", f"/eval/runs/{run_id}")
