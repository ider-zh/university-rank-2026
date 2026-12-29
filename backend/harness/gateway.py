"""Bounded Chat Completions transport shared by typed jobs and Research."""

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from openai import AsyncOpenAI
from pydantic_ai import Agent, UsageLimits
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from .receipts import cause, decode, digest, encode, now, require, save_json, tokens

MODEL = "qwen4-35b-a3b"
OFFLINE = "https://replay.invalid/v1"
MAPPED_MODEL = "qwen4-35b-a3b-custom-qwen4-35b-a3b-abliterated"


def response_shape(message):
    """Only closed categories and a count may be persisted from untrusted response metadata."""
    choices = message.get("choices")
    n = len(choices) if isinstance(choices, list) else None
    model = message.get("model")
    name = "requested" if model == MODEL else "mapped" if model == MAPPED_MODEL else "unknown"
    finish = choices[0].get("finish_reason") if n == 1 and isinstance(choices[0], dict) else None
    return {
        "choices": n,
        "model": name,
        "finish": finish if finish in ("tool_calls", "stop", "length", "content_filter") else "other",
    }


def response_fault(shape):
    """Reproduce the two independent acceptance checks from a redacted receipt."""
    if type(shape["choices"]) is not int or shape["choices"] != 1:
        return "model.choice-count"
    if shape["model"] not in ("requested", "mapped"):
        return "model.unexpected-name"
    return None


@dataclass(frozen=True)
class ReadTool:
    handler: Callable[[str], Awaitable[str]]
    arguments: dict[str, str]
    calls: list[dict]


def endpoint(config):
    url = os.getenv(config + "_GATEWAY_URL", "")
    key = os.getenv(config + "_GATEWAY_KEY", "")
    host = os.getenv(config + "_GATEWAY_HOST", "")
    parts = urlsplit(url)
    require(
        host and re.fullmatch(r"[a-zA-Z0-9.-]+", host) and parts.hostname == host
        and re.fullmatch(r"https?://" + re.escape(host) + r"(?::[1-9]\d{0,4})?/v1", url)
        and (parts.port or 1) <= 65535 and key and not re.search(r"\s", key),
        "gateway configuration",
    )
    return url, key


def stream_receipt(raw):
    model = finish = usage = None
    done = False
    for line in raw.decode("utf8").splitlines():
        if not line or line.startswith(":"):
            continue
        require(not done and line.startswith("data:"), "invalid event")
        data = line[5:].strip()
        if data == "[DONE]":
            done = True
            continue
        chunk = decode(data)
        model = model or chunk["model"]
        require(chunk["model"] == model and not chunk.get("error"), "stream model")
        if chunk.get("usage") is not None:
            require(usage is None, "duplicate usage")
            usage = chunk["usage"]
        if chunk["choices"] == []:
            require(finish and usage, "empty event")
            continue
        choice, = chunk["choices"]
        delta = choice["delta"]
        require(not finish and choice["index"] == 0 and not delta.get("tool_calls")
                and not delta.get("function_call"), "unexpected stream choice")
        finish = choice.get("finish_reason")
    require(done and finish and usage, "incomplete stream")
    return {"model": model, "usage": usage, "choices": [{"finish_reason": finish, "message": {}}]}


class Meter(httpx.AsyncBaseTransport):
    """Fence each POST before forwarding. Never persist secrets, raw IDs or chain of thought."""

    def __init__(self, transport, url, folder, tool, stream, claim):
        self.inner = transport
        self.url = url + "/chat/completions"
        self.folder = folder
        self.tool = tool
        self.claim = claim
        self.stream = stream
        self.tools = [tool.handler.__name__] if tool else []
        self.posts = []
        self.requests = []
        self.calls = tool.calls if tool else []
        self.responses = []
        self.response_error = None
        self.stage = "harness"

    async def aclose(self):
        await self.inner.aclose()

    async def handle_async_request(self, request):
        data = await request.aread()
        body = decode(data)
        seq = len(self.posts) + 1
        require(
            request.method == "POST"
            and str(request.url) == self.url
            and len(data) <= 1024**2
            and body["model"] == MODEL
            and body.get("stream", False) is self.stream
            and [t["function"]["name"] for t in body.get("tools", [])] == self.tools
            and seq <= 1 + len(self.tools)
            and len(self.requests) == len(self.calls) == seq - 1
            and not any(p["body"] == digest(data) for p in self.posts),
            "unexpected gateway request",
        )
        path = self.folder / f"post-{seq}.json"
        post = {"seq": seq, "at": now(), "body": digest(data)}
        with path.open("xb") as target:
            target.write(encode(post).encode())
            target.flush()
            os.fsync(target.fileno())
        self.posts.append(post)
        self.stage = "gateway"
        try:
            response = await self.inner.handle_async_request(request)
        except httpx.TimeoutException:
            self.response_error = "gateway.timeout"
            raise
        try:
            ids = response.headers.get_list("x-oneapi-request-id")
            require(len(ids) == 1 and re.fullmatch(r"[^,\s]{1,200}", ids[0]), "gateway id")
            key = digest(ids[0].encode())
            post.update(id_sha256=key, status=response.status_code)
            save_json(self.folder / f"headers-{seq}.json", post)
            try:
                self.claim.observe(seq, key)
            except ValueError:
                self.response_error = "gateway.duplicate-id"
                raise
            require(
                response.status_code == 200 and not any(x["id_sha256"] == key for x in self.requests),
                "gateway response",
            )
            raw = bytearray()
            async for part in response.aiter_bytes():
                require(len(raw) + len(part) <= 1024**2, "response bound")
                raw.extend(part)
            message = stream_receipt(raw) if self.stream else decode(bytes(raw))
            usage = message["usage"]
            entry = {
                "id_sha256": key, "tokens": tokens(usage), "nonstream": not self.stream,
                "startedAt": post["at"], "finishedAt": now(),
                "reported": {
                    "cacheRead": "cached_tokens" in (usage.get("prompt_tokens_details") or {}),
                    "reasoning": "reasoning_tokens" in (usage.get("completion_tokens_details") or {}),
                },
            }
            save_json(self.folder / f"usage-{seq}.json", entry)
            self.requests.append(entry)
            self.stage = "model"
            shape = response_shape(message)
            diagnostic = dict(shape, seq=seq, id_sha256=key)
            self.responses.append(diagnostic)
            save_json(self.folder / f"response-{seq}.json", diagnostic)
            self.response_error = response_fault(shape)
            require(self.response_error is None, "model response")
            choice = message["choices"][0]
            require(choice["finish_reason"] == ("tool_calls" if self.tool and seq == 1 else "stop"), "model incomplete")
            if self.tool and seq == 1:
                self.stage = "harness"
                tools = choice["message"]["tool_calls"]
                require(
                    len(tools) == 1
                    and tools[0]["function"]["name"] == self.tools[0]
                    and decode(tools[0]["function"]["arguments"].encode()) == self.tool.arguments,
                    "tool scope",
                )
            else:
                require(not choice["message"].get("tool_calls") and not choice["message"].get("function_call"), "unexpected tool")
            mime = "text/event-stream" if self.stream else "application/json"
            return httpx.Response(200, content=bytes(raw), headers={"content-type": mime})
        except httpx.TimeoutException:
            self.response_error = "gateway.timeout"
            raise
        finally:
            await response.aclose()


async def generate(folder, prompt, instructions, parse, *, claim, tool=None, stream=False,
                   history=None, mock=None, loopback=None, config="HARNESS"):
    if mock is not None:
        url, key = OFFLINE, "offline"
        inner = httpx.MockTransport(mock)
    else:
        if loopback is not None:
            require(re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}/v1", loopback), "simulation endpoint")
            url, key = loopback, "offline"
        else:
            url, key = endpoint(config)
        inner = httpx.AsyncHTTPTransport(retries=0, trust_env=False)
    meter = Meter(inner, url, folder, tool, stream, claim)
    out = {
        "model": MODEL,
        "requests": meter.requests,
        "responses": meter.responses,
        "runtime": "pydantic-ai",
        "simulated": mock is not None or loopback is not None,
    }
    try:
        async with httpx.AsyncClient(
            transport=meter, trust_env=False, follow_redirects=False, timeout=600
        ) as client:
            sdk = AsyncOpenAI(api_key=key, base_url=url, http_client=client, max_retries=0, timeout=600)
            model = OpenAIChatModel(MODEL, provider=OpenAIProvider(openai_client=sdk))
            agent = Agent(
                model,
                instructions=instructions,
                tools=[tool.handler] if tool else [],
                retries=0,
                output_retries=0,
                instrument=False,
            )
            limit = 2 if tool else 1
            usage = UsageLimits(request_limit=limit, tool_calls_limit=limit - 1)
            async with asyncio.timeout(1250 if tool else 625):
                if stream:
                    async with agent.run_stream(prompt, message_history=history, usage_limits=usage) as answer:
                        raw = await answer.get_output()
                else:
                    answer = await agent.run(prompt, message_history=history, usage_limits=usage)
                    raw = answer.output
            require(len(meter.requests) == limit and len(meter.calls) == limit - 1, "incomplete run")
            meter.stage = "extract"
            require(raw.strip(), "empty response")
            out.update(state="completed", result=parse(raw), answer_sha256=digest(raw.encode()))
    except Exception as exc:  # noqa: BLE001 - never print provider errors
        uncertain = len(meter.requests) != len(meter.posts)
        stage = "gateway" if uncertain else meter.stage
        timeout = isinstance(exc, TimeoutError) or meter.response_error == "gateway.timeout"
        reason = "gateway.timeout" if timeout else meter.response_error or "gateway.unreconciled"
        out.update(
            state="execution_unknown" if uncertain else "error",
            stage=stage,
            reason=reason if uncertain else meter.response_error or stage + ".invalid-response",
            **cause(exc),
        )
    out.update(requestIds=[x.get("id_sha256") for x in meter.posts], requestsStarted=len(meter.posts))
    return out
