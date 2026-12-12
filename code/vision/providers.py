"""Two fixed HTTPS targets. No tools, redirects, auth in URLs or paid fallback."""
from base64 import b64encode
from dataclasses import dataclass
import http.client
import json
import socket
import ssl
import time
from .config import ConfigurationError, MAX_CALLS, credential

MODELS = {"gemini": "gemini-3.8-flash",
          "nvidia": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"}


@dataclass(frozen=True)
class Usage:
    attempts: int
    elapsed_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class Failure(Exception):
    def __init__(self, reason, usage=None, category="response_validation"):
        super().__init__(reason)
        self.usage = usage
        self.category = category


def _http_failure(status, data, usage):
    # Never surface server text, which may contain account details or request headers.
    if status == 429:
        return Failure("rate limited", usage, "quota")
    if status in (401, 403) or (status == 400 and b"API_KEY_INVALID" in data):
        return Failure(f"HTTP {status} credential rejected or access denied", usage, "authentication")
    if status == 404 or (status == 400 and b"model_not_found" in data):
        return Failure(f"HTTP {status} model or endpoint unavailable", usage, "model")
    if status in (400, 413, 415, 422):
        return Failure(f"HTTP {status} request format or media rejected", usage, "request")
    reason = {0: "transport failure", 408: "timeout"}
    return Failure(reason.get(status, f"HTTP {status}"), usage, "transport")


def _post(provider, body, timeout):
    key = credential(provider)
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
        data = reply.read(256_001)
        if len(data) > 256_000:
            raise Failure("response exceeds safety limit", category="response_safety")
        if key.encode() in data:
            raise Failure("response failed credential redaction check", category="response_safety")
        return reply.status, data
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
    def __init__(self, name, limit=0, timeout=30, retries=0, *, transport=None, before_attempt=None):
        if not (type(limit) is int and 0 <= limit <= MAX_CALLS and 0 < timeout <= 90
                and type(retries) is int and 0 <= retries <= 2):
            raise ValueError("Invalid pilot limits")
        self.name, self.model = name, MODELS[name]
        self.remaining, self.timeout, self.retries = limit, timeout, retries
        self.transport = transport or _post
        self.before_attempt = before_attempt
        self.stopped = False

    def ask(self, instruction, prompt, schema, media):
        if self.stopped or not self.remaining:
            raise Failure("request budget closed", category="skipped")
        body = json.dumps(_body(self.name, instruction, prompt, schema, media)).encode()
        if len(body) > 4_000_000:
            raise Failure("local pilot size limit", category="request")
        start = time.monotonic()
        tokens = (None, None, None)
        attempts = 0

        def usage():
            return Usage(attempts, round(1000 * (time.monotonic() - start)), *tokens)

        for attempt in range(self.retries + 1):
            if self.before_attempt:
                self.before_attempt()
            attempts += 1
            self.remaining -= 1
            try:
                status, data = self.transport(self.name, body, self.timeout)
            except ConfigurationError as error:
                self.remaining += 1
                self.stopped = True
                raise Failure(str(error), category="configuration") from None
            except Failure as error:
                self.stopped = True
                # Never forward an arbitrary exception supplied by a transport.
                if self.transport is _post and error.category == "response_safety":
                    raise Failure(str(error), usage(), error.category) from None
                raise Failure("transport failed a safety check", usage(), "response_safety") from None
            except (ssl.SSLError, socket.gaierror, PermissionError) as error:
                self.stopped = True
                reason = ("TLS connection failed" if isinstance(error, ssl.SSLError) else
                          "hostname resolution failed" if isinstance(error, socket.gaierror) else
                          "network access denied")
                raise Failure(reason, usage(), "transport") from None
            except (OSError, http.client.HTTPException) as error:
                data = b""
                status = 408 if isinstance(error, TimeoutError) else 0
            if status == 200:
                break
            # Stop the whole run on throttling. Never retry ambiguous timeouts.
            if status not in (502, 503, 504) or attempt == self.retries or not self.remaining:
                self.stopped = True
                raise _http_failure(status, data, usage())
            delay = (10 if self.name == "gemini" else 5) if self.before_attempt else 1
            time.sleep(delay * 2 ** attempt)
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
