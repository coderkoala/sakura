"""Model provider interface and OpenAI-compatible local providers.

Local providers must use loopback base URLs. Cloud providers are only constructed for
explicit invocation; nothing here retries another provider or reads cloud credentials
unless a configured cloud provider is explicitly invoked.
"""

import json
import os
import queue
import threading
import time
import urllib.error
from pathlib import Path
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import ProviderConfig, is_loopback_url
from .net import open_url
from .proc import CancelToken
from .profiles import InferenceProfile, get_profile


class ProviderError(RuntimeError):
    """Provider unavailable or returned an invalid response."""


class ContextOverflow(ProviderError):
    """The request is longer than the model's context."""


def _http_error(url: str, exc: urllib.error.HTTPError) -> ProviderError:
    body = ""
    try:
        body = exc.read(2048).decode("utf-8", errors="replace")
        exc.close()
    except Exception:
        pass
    overflow = "exceed_context_size" in body or "context_length_exceeded" in body
    return (ContextOverflow if overflow else ProviderError)(f"HTTP {exc.code} from {url}: {body[:400]}")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments_json: str


@dataclass
class ChatRequest:
    model: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_s: float | None = None
    context_length: int | None = None
    tool_choice: str | None = None  # "none": the tools stay in the prompt, and only an answer can come
    extra_body: dict[str, Any] | None = None  # per-request overrides, such as reasoning_effort


@dataclass
class ModelResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    finish_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    streamed: bool = False
    ttft_ms: int | None = None
    elapsed_ms: int | None = None
    cancelled: bool = False
    timed_out: bool = False


@dataclass
class ProviderHealth:
    ok: bool
    detail: str
    models: list[str] = field(default_factory=list)


class ModelProvider:
    """Common interface for local/cloud OpenAI-compatible model servers."""

    def __init__(self, config: ProviderConfig):
        self.config = config

    @property
    def id(self) -> str:
        return self.config.id

    @property
    def locality(self) -> str:
        return self.config.locality

    def health(self, timeout_s: float = 1.5) -> ProviderHealth:
        models = self.list_models(timeout_s=timeout_s)
        return ProviderHealth(ok=True, detail=f"reachable ({len(models)} models)", models=models)

    def list_models(self, timeout_s: float = 1.5) -> list[str]:
        raise NotImplementedError

    def complete(self, request: ChatRequest) -> ModelResponse:
        raise NotImplementedError

    def is_asleep(self, timeout_s: float = 0.5) -> bool:
        """True when the server has unloaded the model and the next request must wait for it."""
        return False

    def is_busy(self) -> bool:
        return False

    def stream_complete(
        self,
        request: ChatRequest,
        *,
        on_text: Callable[[str], None] | None = None,
        on_thinking: Callable[[str], None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> ModelResponse:
        """Fallback streaming interface for providers without native SSE."""
        if cancel_token is not None and cancel_token.is_cancelled():
            return ModelResponse(cancelled=True, elapsed_ms=0)
        started = time.monotonic()
        response = self.complete(request)
        response.elapsed_ms = int((time.monotonic() - started) * 1000)
        if cancel_token is not None and cancel_token.is_cancelled():
            response.cancelled = True
            return response
        if on_text is not None and response.text:
            on_text(response.text)
        return response

    def _validate_transport_policy(self) -> None:
        if self.config.locality == "local" and not is_loopback_url(self.config.base_url):
            raise ProviderError(
                f"refusing non-loopback local provider URL for {self.config.id}: {self.config.base_url}"
            )


def _http_get_list(url: str, timeout_s: float) -> list[dict[str, Any]]:
    try:
        with open_url(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=timeout_s) as response:
            found = json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ProviderError(f"provider request to {url} failed: {exc}") from exc
    return [each for each in found if isinstance(each, dict)] if isinstance(found, list) else []


def _http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout_s: float = 30.0,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = {"Accept": "application/json"}
    if data is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with open_url(request, timeout=timeout_s) as response:
            raw = response.read(4 * 1024 * 1024)
            if not raw:
                return {}
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ProviderError("provider returned a non-object JSON response")
            return parsed
    except urllib.error.HTTPError as exc:
        raise _http_error(url, exc) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
        raise ProviderError(f"request to {url} failed: {exc}") from exc


def _response_from_payload(data: dict[str, Any]) -> ModelResponse:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError("provider response missing choices")
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    text = message.get("content") or ""
    if not isinstance(text, str):
        text = json.dumps(text)
    calls: list[ToolCall] = []
    raw_calls = message.get("tool_calls") or []
    if isinstance(raw_calls, list):
        for idx, raw_call in enumerate(raw_calls):
            if not isinstance(raw_call, dict):
                continue
            fn = raw_call.get("function") if isinstance(raw_call.get("function"), dict) else {}
            name = fn.get("name")
            if not isinstance(name, str) or not name:
                continue
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                args_json = args
            else:
                args_json = json.dumps(args)
            calls.append(
                ToolCall(
                    id=str(raw_call.get("id") or f"call_{idx}"),
                    name=name,
                    arguments_json=args_json,
                )
            )
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    finish = choice.get("finish_reason")
    return ModelResponse(
        text=text,
        tool_calls=calls,
        usage=usage,
        finish_reason=finish if isinstance(finish, str) else None,
        raw=data,
    )


def _stream_http_error(url: str, exc: BaseException) -> ProviderError:
    if isinstance(exc, urllib.error.HTTPError):
        return _http_error(url, exc)
    return ProviderError(f"request to {url} failed: {exc}")


def _stream_worker(
    url: str,
    body_bytes: bytes,
    headers: dict[str, str],
    timeout_s: float,
    events: "queue.Queue[tuple[str, Any]]",
    holder: dict[str, Any],
) -> None:
    """Blocking HTTP/SSE reader; the consumer owns cancellation/deadline checks."""
    try:
        request = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        response = open_url(request, timeout=max(0.001, timeout_s))
        with holder["lock"]:
            holder["response"] = response
        if holder["stop"].is_set():
            try:
                response.close()
            except Exception:
                pass
            return
        content_type = (response.headers.get("Content-Type") or "").lower()
        if "text/event-stream" in content_type:
            events.put(("sse_start", None))
            while not holder["stop"].is_set():
                raw_line = response.readline()
                if not raw_line:
                    break
                events.put(("line", raw_line))
            events.put(("eof", None))
            return
        raw = response.read(4 * 1024 * 1024)
        events.put(("json", raw))
    except BaseException as exc:
        events.put(("error", exc))


class OpenAICompatibleProvider(ModelProvider):
    """OpenAI Chat Completions client used by direct llama.cpp and local OpenAI-compatible servers."""

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.config.api_key_env:
            key = os.environ.get(self.config.api_key_env)
            if key:
                headers["Authorization"] = f"Bearer {key}"
        return headers

    def list_models(self, timeout_s: float = 1.5) -> list[str]:
        self._validate_transport_policy()
        data = _http_json(
            "GET",
            f"{self.config.base_url}/models",
            timeout_s=timeout_s,
            headers=self._headers(),
        )
        models: list[str] = []
        for item in data.get("data") or []:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                models.append(item["id"])
        return models

    def _request_body(self, request: ChatRequest, *, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "stream": stream,
        }
        if request.tools:
            body["tools"] = request.tools
            if request.tool_choice is not None:
                body["tool_choice"] = request.tool_choice
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.max_tokens is not None:
            body["max_tokens"] = request.max_tokens
        if self.config.extra_body:
            for key, value in self.config.extra_body.items():
                body.setdefault(key, value)
        if request.extra_body:
            body.update(request.extra_body)
        if stream:
            # Without this a stream ends with no token counts.
            body.setdefault("stream_options", {"include_usage": True})
        return body

    def complete(self, request: ChatRequest) -> ModelResponse:
        self._validate_transport_policy()
        started = time.monotonic()
        body = self._request_body(request, stream=False)
        timeout = request.timeout_s or self.config.timeout_s
        data = _http_json(
            "POST",
            f"{self.config.base_url}/chat/completions",
            payload=body,
            timeout_s=timeout,
            headers=self._headers(),
        )
        response = _response_from_payload(data)
        response.elapsed_ms = int((time.monotonic() - started) * 1000)
        return response

    def stream_complete(
        self,
        request: ChatRequest,
        *,
        on_text: Callable[[str], None] | None = None,
        on_thinking: Callable[[str], None] | None = None,
        cancel_token: CancelToken | None = None,
    ) -> ModelResponse:
        self._validate_transport_policy()
        if cancel_token is not None and cancel_token.is_cancelled():
            return ModelResponse(cancelled=True, elapsed_ms=0)
        started = time.monotonic()
        timeout = request.timeout_s or self.config.timeout_s
        if timeout <= 0:
            return ModelResponse(timed_out=True, elapsed_ms=0)
        body = self._request_body(request, stream=True)
        url = f"{self.config.base_url}/chat/completions"
        headers = {
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
            **self._headers(),
        }
        events: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        holder: dict[str, Any] = {
            "lock": threading.Lock(),
            "response": None,
            "stop": threading.Event(),
        }

        def close_response() -> None:
            holder["stop"].set()
            with holder["lock"]:
                response = holder["response"]
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

        thread = threading.Thread(
            target=_stream_worker,
            args=(url, json.dumps(body).encode("utf-8"), headers, timeout, events, holder),
            daemon=True,
        )
        thread.start()

        text_parts: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        usage: dict[str, Any] = {}
        finish_reason: str | None = None
        ttft_ms: int | None = None
        streamed = False
        saw_choice = False
        current_data: list[str] = []
        done = False
        cancelled = False
        timed_out = False
        worker_error: BaseException | None = None

        def mark_ttft() -> None:
            nonlocal ttft_ms
            if ttft_ms is None:
                ttft_ms = max(0, int((time.monotonic() - started) * 1000))

        def emit_text(chunk: str) -> None:
            if not chunk:
                return
            mark_ttft()
            text_parts.append(chunk)
            if on_text is not None:
                on_text(chunk)

        def handle_event(lines: list[str]) -> None:
            nonlocal usage, finish_reason, saw_choice, done, streamed
            raw = "\n".join(lines).strip()
            if not raw:
                return
            if raw == "[DONE]":
                done = True
                return
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ProviderError(f"invalid JSON in provider stream from {url}: {exc}") from exc
            if not isinstance(payload, dict):
                raise ProviderError("provider stream chunk must be a JSON object")
            if payload.get("error"):
                raise ProviderError(f"provider stream error: {payload.get('error')}")
            if isinstance(payload.get("usage"), dict):
                usage = payload["usage"]
            choices = payload.get("choices")
            if not isinstance(choices, list) or not choices:
                return
            saw_choice = True
            choice = choices[0] if isinstance(choices[0], dict) else {}
            if isinstance(choice.get("usage"), dict):
                usage = choice["usage"]
            delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else None
            if delta is None and isinstance(choice.get("message"), dict):
                delta = choice["message"]
            if delta:
                thought = delta.get("reasoning_content")
                if on_thinking is not None and isinstance(thought, str) and thought:
                    on_thinking(thought)
                content = delta.get("content")
                if isinstance(content, str) and content:
                    emit_text(content)
                raw_calls = delta.get("tool_calls")
                if isinstance(raw_calls, list) and raw_calls:
                    if any(isinstance(item, dict) for item in raw_calls):
                        mark_ttft()
                    for pos, raw_call in enumerate(raw_calls):
                        if not isinstance(raw_call, dict):
                            continue
                        idx = raw_call.get("index", pos)
                        if not isinstance(idx, int):
                            idx = pos
                        slot = tool_acc.setdefault(
                            idx, {"id": "", "name": "", "arguments": ""}
                        )
                        if raw_call.get("id"):
                            slot["id"] = str(raw_call["id"])
                        fn = raw_call.get("function") if isinstance(raw_call.get("function"), dict) else {}
                        name = fn.get("name")
                        if isinstance(name, str) and name:
                            slot["name"] += name
                        args = fn.get("arguments")
                        if isinstance(args, str):
                            slot["arguments"] += args
                        elif args is not None:
                            slot["arguments"] += json.dumps(args)
            finish = choice.get("finish_reason")
            if finish is not None:
                finish_reason = str(finish)

        try:
            while True:
                if cancel_token is not None and cancel_token.is_cancelled():
                    cancelled = True
                    break
                remaining = started + timeout - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                try:
                    kind, payload = events.get(timeout=min(0.1, remaining))
                except queue.Empty:
                    continue
                if kind == "error":
                    if cancel_token is not None and cancel_token.is_cancelled():
                        cancelled = True
                    elif time.monotonic() >= started + timeout:
                        timed_out = True
                    else:
                        worker_error = payload if isinstance(payload, BaseException) else RuntimeError(str(payload))
                    break
                if kind == "sse_start":
                    streamed = True
                    continue
                if kind == "line":
                    streamed = True
                    line = payload.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line == "":
                        if current_data:
                            handle_event(current_data)
                            current_data.clear()
                            if done:
                                break
                    elif line.startswith("data:"):
                        current_data.append(line[5:].lstrip())
                    elif line.startswith(":"):
                        continue
                    continue
                if kind == "json":
                    raw = payload if isinstance(payload, (bytes, bytearray)) else b""
                    if not raw:
                        raise ProviderError(f"empty response from {url}")
                    try:
                        data = json.loads(bytes(raw).decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ProviderError(f"invalid JSON response from {url}: {exc}") from exc
                    if not isinstance(data, dict):
                        raise ProviderError("provider returned a non-object JSON response")
                    response = _response_from_payload(data)
                    response.elapsed_ms = int((time.monotonic() - started) * 1000)
                    response.streamed = False
                    response.ttft_ms = None
                    if on_text is not None and response.text:
                        on_text(response.text)
                    return response
                if kind == "eof":
                    if current_data:
                        handle_event(current_data)
                        current_data.clear()
                    break
        except KeyboardInterrupt:
            cancelled = True
        finally:
            close_response()
            thread.join(timeout=0.05)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if worker_error is not None:
            raise _stream_http_error(url, worker_error)
        partial_text = "".join(text_parts)
        if cancelled or timed_out:
            return ModelResponse(
                text=partial_text,
                usage=usage,
                finish_reason=finish_reason,
                raw={},
                streamed=streamed,
                ttft_ms=ttft_ms,
                elapsed_ms=elapsed_ms,
                cancelled=cancelled,
                timed_out=timed_out,
            )
        if not saw_choice:
            raise ProviderError(f"provider stream from {url} returned no choices")
        calls: list[ToolCall] = []
        for idx in sorted(tool_acc):
            slot = tool_acc[idx]
            if not slot["name"]:
                raise ProviderError("streamed tool call is missing a function name")
            args_json = slot["arguments"] or "{}"
            calls.append(
                ToolCall(
                    id=slot["id"] or f"call_{idx}",
                    name=slot["name"],
                    arguments_json=args_json,
                )
            )
        return ModelResponse(
            text=partial_text,
            tool_calls=calls,
            usage=usage,
            finish_reason=finish_reason,
            raw={},
            streamed=streamed,
            ttft_ms=ttft_ms,
            elapsed_ms=elapsed_ms,
        )


class LlamaCppProvider(OpenAICompatibleProvider):
    """Direct llama.cpp llama-server OpenAI-compatible provider (loopback only)."""

    def is_asleep(self, timeout_s: float = 0.5) -> bool:
        self._validate_transport_policy()
        try:
            root = self.config.base_url.removesuffix("/v1")
            return _http_json("GET", f"{root}/props", timeout_s=timeout_s).get("is_sleeping") is True
        except ProviderError:
            return False

    def is_busy(self) -> bool:
        """True when every slot of the server writes for somebody else: a request of ours waits until one is free."""
        try:
            slots = _http_get_list(f"{self._root()}/slots", timeout_s=0.5)
            return bool(slots) and all(each.get("is_processing") is True for each in slots)
        except ProviderError:
            return False

    def _root(self) -> str:
        self._validate_transport_policy()
        return self.config.base_url.removesuffix("/v1")

    def is_cold(self) -> str:
        """Which model on which server has nothing read yet, asleep or just started. Empty when it holds a prompt, or when that cannot be told."""
        try:
            props = _http_json("GET", f"{self._root()}/props", timeout_s=1.0)
            if props.get("total_slots") != 1:
                return ""  # with several, a conversation may be in the one that is written over
            if props.get("is_sleeping") is not True:
                slots = _http_get_list(f"{self._root()}/slots", timeout_s=1.0)
                if len(slots) != 1 or slots[0].get("is_processing") or slots[0].get("n_prompt_tokens"):
                    return ""
            path = Path(str(props.get("model_path") or ""))
            facts = path.stat()
            return f"{path}|{facts.st_size}|{facts.st_mtime_ns}|{props.get('build_info')}|{props.get('default_generation_settings', {}).get('n_ctx')}"
        except (ProviderError, OSError):
            return ""

    def prompt_file(self, action: str, name: str) -> int:
        """`save` what the server has read into a file of its own folder, or `restore` it. How many tokens that were, 0 when this server cannot."""
        try:
            return int(_http_json("POST", f"{self._root()}/slots/0?action={action}", {"filename": name}, timeout_s=60.0).get(f"n_{action}d") or 0)
        except ProviderError:
            return 0

    def launch_command(
        self,
        model_path: str,
        port: int = 8080,
        *,
        profile: InferenceProfile | str | None = None,
        context_length: int | None = None,
        model_alias: str | None = None,
        extra_shards: list[str] | None = None,
    ) -> list[str]:
        if isinstance(profile, InferenceProfile):
            selected = profile
        else:
            selected = get_profile(profile)
        binary = str(Path(self.config.binary or "llama-server").expanduser())
        argv = [
            binary,
            "--model",
            str(Path(model_path).expanduser()),
        ]
        if model_alias:
            argv.extend(["--alias", model_alias])
        if context_length is not None:
            selected = InferenceProfile(
                **{**selected.__dict__, "context_length": int(context_length)}
            )
        argv.append("--port")
        argv.append(str(int(port)))
        argv.extend(selected.flags())
        for shard in extra_shards or []:
            argv.extend(["--shard", str(Path(shard).expanduser())])
        return argv


def build_provider(config: ProviderConfig) -> ModelProvider:
    if config.type == "llama_cpp":
        return LlamaCppProvider(config)
    if config.type in ("openai_compatible", "cloud_openai_compatible"):
        return OpenAICompatibleProvider(config)
    raise ProviderError(f"unsupported provider type: {config.type}")
