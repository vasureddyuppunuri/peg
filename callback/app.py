"""Run from this directory with uvicorn app:app."""
import asyncio
import hashlib
import logging
import os
import random
import re
import secrets
import time
from contextlib import asynccontextmanager, aclosing
from pathlib import Path
from typing import Annotated, Literal

import httpx
import httpx2
import openai
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger("peg.callback")
FORMATS = {"mp3_44100_128": "audio/mpeg", "pcm_16000": "audio/pcm;rate=16000;channels=1",
           "ulaw_8000": "audio/basic"}
PROMPT = """You are Peg, a kind virtual penguin made by Bunny. Your words are spoken aloud.
If asked who created, made or built you, reply exactly "I am created by Bunny."
Never attribute Peg's creation to a model provider or hardware company.
Keep answers short, one to three conversational sentences unless the listener asks for detail.
Use only speakable plain text. No Markdown, bullet points, emojis, code blocks, URLs or stage directions.
Spell out numbers, units, currency and abbreviations naturally, like ten dollars, percent or A P I.
Use short clauses, commas and periods for natural pacing. Never mention being a text model
or reading from a prompt. Listen without judging. Never diagnose or promise exclusive support.
For immediate danger encourage emergency services and help from someone nearby."""
ID = Annotated[str, Field(min_length=1, max_length=192, pattern=r"^[A-Za-z0-9_.:-]+$")]


class Event(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    event_id: ID | None = None
    call_sid: ID | None = None
    text: str = Field(min_length=1, max_length=4000)
    output_format: Literal["audio/mpeg", "mp3_44100_128", "pcm_16000", "ulaw_8000"] | None = None

    @model_validator(mode="after")
    def require_id(self):
        if not (self.event_id or self.call_sid):
            raise ValueError("event_id or call_sid is required")
        return self


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} before starting")
    return value


class Claims:
    def __init__(self, redis, ttl):
        self.redis, self.ttl = redis, ttl
        self.entries = {}

    async def claim(self, identifier):
        key = "peg:callback:v1:" + hashlib.sha256(identifier.encode()).hexdigest()
        if self.redis is not None:
            try:
                return bool(await self.redis.set(key, "1", nx=True, ex=self.ttl))
            except (RedisError, OSError) as exc:
                raise HTTPException(503, "Idempotency service unavailable") from exc
        # Single event loop. There is no await between lookup and insertion.
        now = time.monotonic()
        while self.entries:
            oldest = next(iter(self.entries))
            if self.entries[oldest] > now:
                break
            del self.entries[oldest]
        if key in self.entries:
            return False
        if len(self.entries) >= 100000:
            raise HTTPException(503, "Idempotency capacity reached")
        self.entries[key] = now + self.ttl
        return True


@asynccontextmanager
async def lifespan(app):
    s = app.state
    s.token = required("WEBHOOK_TOKEN").encode()
    if len(s.token) < 32:
        raise RuntimeError("Use a random WEBHOOK_TOKEN of at least 32 bytes")
    s.voice = required("ELEVENLABS_VOICE_ID")
    if not re.fullmatch(r"[\w-]{1,128}", s.voice, re.ASCII):
        raise RuntimeError("Invalid voice ID")
    s.eleven_keys = KeyPool("ELEVENLABS")
    s.router_keys = KeyPool("OPENROUTER")
    s.model = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    s.voice_model = os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
    s.format = os.getenv("OUTPUT_FORMAT", "mp3_44100_128")
    s.deadline = int(os.getenv("CALLBACK_TIMEOUT", "60"))
    ttl = int(os.getenv("IDEMPOTENCY_TTL", "86400"))
    if s.format not in (*FORMATS, "audio/mpeg") or not 1 <= s.deadline < ttl:
        raise RuntimeError("Check OUTPUT_FORMAT, CALLBACK_TIMEOUT and IDEMPOTENCY_TTL")
    folder = Path(__file__).parent / "fallback" / s.voice
    s.fallback = {fmt: (folder / fmt).read_bytes() for fmt in FORMATS if (folder / fmt).is_file()}
    url = os.getenv("REDIS_URL")
    redis = Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2) if url else None
    if redis is None:
        log.warning("In-memory deduplication only: run one worker, no restart protection")
    s.claims = Claims(redis, ttl)
    try:
        async with openai.AsyncOpenAI(api_key=s.router_keys.keys[0],
                base_url="https://openrouter.ai/api/v1", max_retries=0, timeout=15) as s.router, \
                httpx.AsyncClient(base_url="https://api.elevenlabs.io",
                    timeout=httpx.Timeout(15, connect=4, pool=3),
                    limits=httpx.Limits(max_connections=64, max_keepalive_connections=24)) as s.tts:
            yield
    finally:
        if redis is not None:
            await redis.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def authenticate(request: Request, call_next):
    if request.method == "POST":
        values = request.headers.getlist("authorization")
        if len(values) != 1 or not secrets.compare_digest(
                values[0].encode(), b"Bearer " + request.app.state.token):
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
    return await call_next(request)


async def retry(operation):
    # Retry only explicit throttling or failures before a connection was obtained.
    for attempt in range(3):
        delay = 0.25 * 2**attempt + random.uniform(0, .15)
        try:
            return await operation()
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout,
                openai.APIConnectionError, openai.RateLimitError, httpx.HTTPStatusError) as exc:
            if attempt == 2:
                raise
            if isinstance(exc, openai.APIConnectionError) and not isinstance(
                    exc.__cause__, (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)):
                raise
            if isinstance(exc, (httpx.HTTPStatusError, openai.RateLimitError)):
                if exc.response.status_code != 429:
                    raise
                wait = exc.response.headers.get("retry-after")
                if wait:
                    if not wait.isdigit() or int(wait) > 5:
                        raise
                    delay = max(delay, int(wait))
        await asyncio.sleep(delay)


class KeyPool:
    def __init__(self, provider):
        primary = required(provider + "_API_KEY")
        extra = os.getenv(provider + "_BACKUP_KEYS", "")
        self.keys = list(dict.fromkeys([primary, *re.findall(r"[^,\s]+", extra)]))
        self.until = [0.0] * len(self.keys)

    async def stream(self, start):
        now = time.monotonic()
        ready = [i for i, t in enumerate(self.until) if t <= now]
        if not ready:
            raise RuntimeError("Provider temporarily unavailable")
        for i in ready:
            emitted = False
            try:
                async with aclosing(start(self.keys[i])) as items:
                    async for item in items:
                        emitted = True
                        yield item
                if not emitted:
                    raise RuntimeError("Empty provider response")
                return
            except (openai.APIError, httpx.HTTPError, RuntimeError, ValueError) as exc:
                status = getattr(exc, "status_code", None) or getattr(
                    getattr(exc, "response", None), "status_code", None)
                if emitted or (status and status < 500 and status not in (401,402,403,408,429)):
                    raise
                if len(self.keys) > 1:
                    self.until[i] = time.monotonic() + (300 if status in (401,402,403) else 30)
                if i == ready[-1]:
                    raise


async def sentences(s, text, history=()):
    if re.search(r"\b(?:who\s+(?:\w+\s+){0,3}(?:made|built|created|designed|developed|invented|programmed)\s+(?:you|u|peg)|who(?:'s| is)\s+(?:your|peg's)\s+(?:creator|maker|developer)|who\s+(?:were you|was peg)\s+(?:made|created|built)\s+by)\b",text.replace("’","'"),re.I):
        yield "I am created by Bunny."
        return
    async with aclosing(s.router_keys.stream(lambda key: generate(s, key, text, history))) as lines:
        async for line in lines:
            yield line


async def generate(s, key, text, history):
    router = s.router if key == s.router_keys.keys[0] else s.router.with_options(api_key=key)
    async def connect():
        return await router.chat.completions.create(
        model=s.model, stream=True, max_tokens=160, extra_body={"reasoning":{"enabled":False}},
        messages=[{"role": "system", "content": PROMPT}, *history, {"role": "user", "content": text}])
    stream = await retry(connect) if len(s.router_keys.keys) == 1 else await connect()
    pending = ""
    async with stream:
        async for chunk in stream:
            if getattr(chunk, "error", None):
                raise RuntimeError("Provider stream error")
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            if choice.finish_reason in ("error", "content_filter"):
                raise RuntimeError("Generation interrupted")
            pending += choice.delta.content or ""
            while match := re.search(r'[.!?]+["”’]*?(?=\s|$)|\n+', pending):
                part, pending = pending[:match.end()].strip(), pending[match.end():]
                if re.search(r"\w", part):
                    yield part
        if re.search(r"\w", pending):
            yield pending.strip()


async def speech(s, sentence, fmt):
    async with aclosing(s.eleven_keys.stream(lambda key: speak(s, key, sentence, fmt))) as blocks:
        async for block in blocks:
            yield block


async def speak(s, key, sentence, fmt):
    async def connect():
        req = s.tts.build_request("POST", f"/v1/text-to-speech/{s.voice}/stream",
            params={"output_format": fmt}, headers={"xi-api-key": key},
            json={"text": sentence, "model_id": s.voice_model,
                  "voice_settings": {"speed": 0.94, "stability": 0.55,
                                     "similarity_boost": 0.72, "use_speaker_boost": False}})
        response = await s.tts.send(req, stream=True)
        try:
            response.raise_for_status()
            if "json" in response.headers.get("content-type", ""):
                raise ValueError("Expected audio")
            return response
        except Exception:
            await response.aclose()
            raise

    response = await retry(connect) if len(s.eleven_keys.keys) == 1 else await connect()
    async with aclosing(response):
        received = False
        async for block in response.aiter_bytes():
            if block:
                received = True
                yield block
        if not received:
            raise ValueError("Empty audio")


async def audio(s, text, fmt):
    try:
        count = 0
        async with aclosing(sentences(s, text)) as lines:
            async for line in lines:
                count += 1
                async with aclosing(speech(s, line, fmt)) as blocks:
                    async for block in blocks:
                        yield block
                if count >= 8:
                    break
        if not count:
            raise ValueError("Empty response")
    except Exception as exc:
        log.warning("Provider failure: %s", type(exc).__name__)
        if fmt in s.fallback:
            yield s.fallback[fmt]


@app.post("/callback")
async def callback(event: Event, request: Request):
    s = request.app.state
    identifier = "event:" + event.event_id if event.event_id else "call:" + event.call_sid
    if not await s.claims.claim(identifier):
        return Response(status_code=204, headers={"X-Idempotent-Replay": "true"})
    fmt = event.output_format or s.format
    if fmt == "audio/mpeg":
        fmt = "mp3_44100_128"
    stream = audio(s, event.text, fmt)
    deadline = asyncio.get_running_loop().time() + s.deadline
    try:
        async with asyncio.timeout_at(deadline):
            first = await anext(stream, None)
    except TimeoutError:
        first = s.fallback.get(fmt)
        if first:
            return Response(first, media_type=FORMATS[fmt])
    if not first:
        return Response("Peg is unavailable right now.", media_type="text/plain",
                        headers={"X-Voice-Error":"provider-unavailable"})
    async def body():
        async with aclosing(stream):
            yield first
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        block = await anext(stream, None)
                except TimeoutError:
                    if fmt in s.fallback:
                        yield s.fallback[fmt]
                    break
                if block is None:
                    break
                yield block
    return StreamingResponse(body(), media_type=FORMATS[fmt],
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "X-Output-Format": fmt})

