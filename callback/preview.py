"""PEG website and voice API."""
import json
import re
import secrets
from contextlib import aclosing
from fastapi.responses import StreamingResponse
import asyncio, base64, ipaddress, logging, os, time
from collections import deque
from contextlib import asynccontextmanager
from functools import lru_cache
import numpy as np
import sherpa_onnx
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import httpx
from app import lifespan, sentences, speech, callback, app as webhook

root=Path(__file__).resolve().parent
site=root.parent/'site'
model=root.parent/'sherpa-onnx-whisper-tiny.en'
required_files=(site/'index.html', model/'tiny.en-encoder.int8.onnx',
                model/'tiny.en-decoder.int8.onnx', model/'tiny.en-tokens.txt')


@asynccontextmanager
async def website_lifespan(app):
    missing=[str(path) for path in required_files if not path.is_file()]
    if missing:
        raise RuntimeError('Missing website assets: '+', '.join(missing))
    async with lifespan(app):
        await asyncio.to_thread(recognizer)
        yield


app = FastAPI(lifespan=website_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
fixed={'intro':'Hi there! My name is Peg. Bunny made me for you. We’ll be friends from now on!',
       'sorry':'Oh oh, my brain is braining. I’m sorry, I’m not available right now. So sorry!'}
lock=asyncio.Lock()
asr_lock=asyncio.Lock()
rate_windows={}
last_rate_cleanup=0.0
RATE_WINDOW=60


def verify_site_request(request):
    host=request.headers.get('host','')
    origin=os.getenv('PUBLIC_ORIGIN') or os.getenv('RENDER_EXTERNAL_URL')
    if origin:
        parsed=urlsplit(origin.rstrip('/'))
        if (parsed.scheme not in ('http','https') or not parsed.hostname
                or parsed.username or parsed.password or parsed.path not in ('','/')
                or parsed.query or parsed.fragment
                or (parsed.scheme!='https' and parsed.hostname not in ('127.0.0.1','localhost'))):
            raise HTTPException(503,'Invalid PUBLIC_ORIGIN configuration')
        expected_host=parsed.netloc
        expected_origin=parsed.scheme+'://'+parsed.netloc
    else:
        if host not in ('127.0.0.1:8123','localhost:8123'):
            raise HTTPException(403)
        expected_host=host
        expected_origin='http://'+host
    if host.lower()!=expected_host.lower() or request.headers.get('origin','').lower()!=expected_origin.lower():
        raise HTTPException(403)


def enforce_rate_limit(request, endpoint):
    global last_rate_cleanup
    raw_limit=os.getenv(endpoint+'_REQUESTS_PER_MINUTE','10' if endpoint=='VOICE' else '30')
    try:
        limit=int(raw_limit)
    except ValueError as exc:
        raise RuntimeError(endpoint+'_REQUESTS_PER_MINUTE must be a positive integer') from exc
    if limit<1:
        raise RuntimeError(endpoint+'_REQUESTS_PER_MINUTE must be a positive integer')

    forwarded=request.headers.get('x-forwarded-for')
    client=(forwarded.split(',')[0].strip() if forwarded else
            request.client.host if request.client else '')
    try:
        client=ipaddress.ip_address(client).compressed
    except ValueError as exc:
        raise HTTPException(400,'Could not determine client address') from exc

    now=time.monotonic()
    key=(endpoint,client)
    if now-last_rate_cleanup>=RATE_WINDOW:
        for old_key, attempts in list(rate_windows.items()):
            while attempts and now-attempts[0]>=RATE_WINDOW:
                attempts.popleft()
            if not attempts:
                del rate_windows[old_key]
        last_rate_cleanup=now
    if key not in rate_windows and len(rate_windows)>=10000:
        raise HTTPException(503,'Rate limiter is at capacity')
    attempts=rate_windows.setdefault(key,deque())
    while attempts and now-attempts[0]>=RATE_WINDOW:
        attempts.popleft()
    if len(attempts)>=limit:
        retry_after=max(1,int(RATE_WINDOW-(now-attempts[0])))
        raise HTTPException(429,'Too many requests',headers={'Retry-After':str(retry_after)})
    attempts.append(now)


@app.post("/settings/keys", include_in_schema=False)
async def add_keys(request: Request):
    verify_site_request(request)
    enforce_rate_limit(request, "SETTINGS")
    password = os.getenv("SETTINGS_PASSWORD", "")
    if len(password) < 24:
        raise HTTPException(503)
    if not secrets.compare_digest(request.headers.get("authorization", "").encode(),
                                  ("Bearer " + password).encode()):
        raise HTTPException(403)
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(415)
    size = request.headers.get("content-length", "")
    if not size.isdigit() or len(size) > 4 or int(size) > 5000:
        raise HTTPException(413)
    try:
        data = await request.json()
    except (ValueError, RecursionError):
        raise HTTPException(400) from None
    if not isinstance(data, dict):
        raise HTTPException(400)
    state = request.app.state
    changes = []
    for name, prefix, pool in (("router", "sk-or-", state.router_keys),
                               ("eleven", "sk_", state.eleven_keys)):
        raw = data.get(name, "")
        if not isinstance(raw, str):
            raise HTTPException(400)
        keys = list(dict.fromkeys(re.findall(r"[^,\s]+", raw)))
        if any(not re.fullmatch(prefix + r"[A-Za-z0-9_-]{16,240}", k) for k in keys):
            raise HTTPException(400)
        new = [k for k in keys if k not in pool.keys]
        if len(pool.keys) + len(new) > 12:
            raise HTTPException(409)
        changes.append((pool, new))
    # Validate both providers first. No await while changing the live pools.
    for pool, new in changes:
        pool.keys.extend(new)
        pool.until.extend([0.0] * len(new))
    return {"added": sum(len(new) for _, new in changes)}


@app.get('/health')
async def health():
    return {'status':'ok'}


@lru_cache(maxsize=1)
def recognizer():
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=str(model/'tiny.en-encoder.int8.onnx'),
        decoder=str(model/'tiny.en-decoder.int8.onnx'),
        tokens=str(model/'tiny.en-tokens.txt'), num_threads=3)


def transcribe(data):
    model=recognizer()
    stream=model.create_stream()
    stream.accept_waveform(16000,np.frombuffer(data,dtype='<i2').astype('float32')/32768)
    model.decode_stream(stream)
    return stream.result.text.strip()


@app.post('/listen')
async def listen(request:Request):
    verify_site_request(request)
    enforce_rate_limit(request,'LISTEN')
    size=int(request.headers.get('content-length','0'))
    if not 3200<=size<=1000000 or size%2:
        raise HTTPException(422)
    data=await request.body()
    async with asr_lock:
        return {'text':await asyncio.to_thread(transcribe,data)}


class Turn(BaseModel):
    role: Literal['assistant','user']
    content: str = Field(min_length=1,max_length=700)


async def synth(s,text,kind):
    async def generate():
        return b''.join([block async for block in speech(s,text,'mp3_44100_128')])
    if not kind:
        return await generate()
    async with lock:
        folder=root/'fallback'/s.voice
        path=folder/('intro' if kind=='intro' else 'mp3_44100_128')
        if not path.exists():
            data=await generate()
            folder.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        return path.read_bytes()


async def voice_parts(s, turns):
    async def packet(text):
        sound = await synth(s, text, None)
        return json.dumps({"reply": text, "audio": base64.b64encode(sound).decode()}) + "\n"

    try:
        async with asyncio.timeout(50):
            history = [t.model_dump() for t in turns[:-1]]
            async with aclosing(sentences(s, turns[-1].content, history)) as lines:
                first = await anext(lines)
                # Bound synthesis to two requests even for long answers.
                yield await packet(first)
                rest = " ".join([line async for line in lines])
                if rest:
                    yield await packet(rest)
    except Exception as exc:
        logging.warning("Voice stream failed: %s", type(exc).__name__)
        yield '{"error":503}\n'


@app.post('/voice')
async def voice(request:Request, turns:list[Turn], kind:Literal['intro','sorry','reply']='reply'):
    verify_site_request(request)
    enforce_rate_limit(request,'VOICE')
    if len(turns)>5 or (kind=='reply' and (not turns or turns[-1].role!='user')):
        raise HTTPException(422)
    s=request.app.state
    if kind == "reply" and request.headers.get("accept") == "application/x-ndjson":
        return StreamingResponse(voice_parts(s, turns), media_type="application/x-ndjson",
                                 headers={"Cache-Control":"no-store", "X-Accel-Buffering":"no"})
    async with asyncio.timeout(55):
        if kind=='reply':
            try:
                history=[t.model_dump() for t in turns[:-1]]
                text=' '.join([line async for line in sentences(s,turns[-1].content,history)])
                if not text.strip():kind='sorry'
            except Exception as exc:
                logging.warning("Reply failure %s %s",type(exc).__name__,getattr(exc,'status_code',None))
                kind='sorry'
        if kind!='reply':text=fixed[kind]
        try:
            sound=await synth(s,text,None if kind=='reply' else kind)
        except httpx.HTTPStatusError as error:
            return {'reply':text,'error':error.response.status_code}
        except Exception:
            return {'reply':text,'error':503}
        return {'reply':text,'audio':base64.b64encode(sound).decode('ascii')}


app.mount('/',StaticFiles(directory=site,html=True))
