"""Optional, request-scoped notifications for the local model transports."""

import json
from contextvars import ContextVar
from typing import Callable


observer: ContextVar[Callable[[str, str, int | None], None] | None] = ContextVar(
    "ollama_observer", default=None
)


def notify(url: str, model: str, status: int | None = None) -> None:
    callback = observer.get()
    if callback is not None:
        callback(url, model, status)


def before_chat(request):
    if observer.get() is None or request.method != "POST" or request.url.path != "/v1/chat/completions":
        return
    model = json.loads(request.content)["model"]
    request.extensions["ollama_model"] = model
    notify(str(request.url), model)


def after_chat(response):
    request = response.request
    if model := request.extensions.get("ollama_model"):
        notify(str(request.url), model, response.status_code)


async def before_async_chat(request):
    before_chat(request)


async def after_async_chat(response):
    after_chat(response)
