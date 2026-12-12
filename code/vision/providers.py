"""Two fixed HTTPS targets. No tools, redirects, auth in URLs or paid fallback."""
from base64 import b64encode
from dataclasses import dataclass
import http.client
import json
import os
import time

MODELS = {"gemini": "gemini-3.8-flash",
          "nvidia": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"}
KEYS = {"gemini": "GEMINI_API_KEY", "nvidia": "NVIDIA_API_KEY"}
MAX_CALLS = 6


@dataclass(frozen=True)
class Usage:
    attempts: int
    elapsed_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class Failure(Exception):
    def __init__(self, reason, usage=None):
        super().__init__(reason)
        self.usage = usage


def _post(provider, body, timeout):
    if os.environ.get("VISION_FREE_PROVIDER") != provider:
        raise Failure("free account not confirmed")
    key = os.environ.get(KEYS[provider])
    if not key or not key.isascii() or not key.isprintable():
        raise Failure("missing or invalid credential")
    headers = {"Content-Type": "application/json"}
    if provider == "gemini":
        host = "generativelanguage.googleapis.com"
        path = "/v1beta/models/" + MODELS[provider] + ":generateContent"
        headers["x-goog-api-key"] = key
    else:
        host, path = "integrate.api.nvidia.com", "/v1/chat/completions"
        headers["Authorization"] = "Bearer " + key
    conn = http.client.HTTPSConnection(host, timeout=timeout)
    try:
        conn.request("POST", path, body=body, headers=headers)
        reply = conn.getresponse()
        if reply.status != 200:
            return reply.status, b""
        data = reply.read(256_001)
        if len(data) > 256_000 or key.encode() in data:
            raise Failure("unsafe response")
        return 200, data
    finally:
        conn.close()


def _body(provider, instruction, prompt, schema, media):
    parts = [(mime, b64encode(data).decode("ascii")) for mime, data in media]
    if provider == "gemini":
        images = [{"inlineData": {"mimeType": mime, "data": data}} for mime, data in parts]
        return {"systemInstruction": {"parts": [{"text": instruction}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}, *images]}],
                "generationConfig": {"maxOutputTokens": 2048, "responseMimeType": "application/json",
                                     "responseJsonSchema": schema}}
    content = [{"type": "text", "text": prompt + "\nJSON schema: " + json.dumps(schema)}]
    for mime, data in parts:
        kind = "video_url" if mime.startswith("video/") else "image_url"
        content.append({"type": kind, kind: {"url": f"data:{mime};base64,{data}"}})
    return {"model": MODELS[provider], "stream": False, "max_tokens": 2048,
            "messages": [{"role": "system", "content": instruction},
                         {"role": "user", "content": content}]}


def _unpack(provider, response):
    if provider == "gemini":
        row = response["candidates"][0]
        if row.get("finishReason") != "STOP":
            raise ValueError
        return "".join(p["text"] for p in row["content"]["parts"] if not p.get("thought"))
    row = response["choices"][0]
    if row.get("finish_reason") != "stop":
        raise ValueError
    return row["message"]["content"]


class Provider:
    """One pilot run. Every transport attempt consumes a slot, including retries."""
    def __init__(self, name, limit=0, timeout=30, retries=0, *, transport=None):
        if not (type(limit) is int and 0 <= limit <= MAX_CALLS and 0 < timeout <= 90
                and type(retries) is int and 0 <= retries <= 2):
            raise ValueError("Invalid pilot limits")
        self.name, self.model = name, MODELS[name]
        self.remaining, self.timeout, self.retries = limit, timeout, retries
        self.transport = transport or _post
        self.stopped = False

    def ask(self, instruction, prompt, schema, media):
        if self.stopped or not self.remaining:
            raise Failure("request budget closed")
        body = json.dumps(_body(self.name, instruction, prompt, schema, media)).encode()
        if len(body) > 4_000_000:
            raise Failure("local pilot size limit")
        start = time.monotonic()
        tokens = (None, None, None)
        attempts = 0

        def usage():
            return Usage(attempts, round(1000 * (time.monotonic() - start)), *tokens)

        for attempt in range(self.retries + 1):
            attempts += 1
            self.remaining -= 1
            try:
                status, data = self.transport(self.name, body, self.timeout)
            except Failure:
                self.stopped = True
                raise Failure("credential or response safety check failed", usage()) from None
            except (OSError, http.client.HTTPException) as error:
                status = 408 if isinstance(error, TimeoutError) else 0
            if status == 200:
                break
            # Stop the whole run on throttling. Never retry ambiguous timeouts.
            if status not in (502, 503, 504) or attempt == self.retries or not self.remaining:
                self.stopped = True
                reason = {0: "transport failure", 408: "timeout", 429: "rate limited"}
                raise Failure(reason.get(status, f"HTTP {status}"), usage())
            time.sleep(2 ** attempt)
        try:
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError
            if self.name == "gemini":
                stats = result.get("usageMetadata", {})
                keys = ("promptTokenCount", "candidatesTokenCount", "totalTokenCount")
            else:
                stats = result.get("usage", {})
                keys = ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(stats, dict):
                tokens = tuple(t if type(t) is int and t >= 0 else None for t in
                               (stats.get(k) for k in keys))
            parsed = json.loads(_unpack(self.name, result))
        except (KeyError, TypeError, ValueError, IndexError, RecursionError, AttributeError):
            raise Failure("malformed or incomplete response", usage()) from None
        return parsed, usage()
