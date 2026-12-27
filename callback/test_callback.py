import asyncio
from types import SimpleNamespace
import httpx
import pytest
from fastapi.testclient import TestClient
from fakeredis.aioredis import FakeRedis
from redis.exceptions import ConnectionError as RedisError
import app as mod


@pytest.fixture
def client(monkeypatch):
    for name in ('OPENROUTER_API_KEY','ELEVENLABS_API_KEY','ELEVENLABS_VOICE_ID','WEBHOOK_TOKEN'):
        monkeypatch.setenv(name, 'x'*36)
    monkeypatch.delenv("REDIS_URL", raising=False)
    with TestClient(mod.app) as c:
        c.headers['Authorization']='Bearer '+'x'*36
        s=mod.app.state
        s.fallback={fmt:b'mocked audio' for fmt in mod.FORMATS}
        s.calls=[]
        class Stream:
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def __aiter__(self):
                for token in ['Hello',' there.',' How are',' you?']:
                    s.calls.append(token)
                    yield SimpleNamespace(choices=[SimpleNamespace(
                        delta=SimpleNamespace(content=token),finish_reason=None)])
        async def create(**kw):
            assert kw['stream']
            s.calls.append('chat')
            return Stream()
        monkeypatch.setattr(s.router.chat.completions,'create',create)
        async def send(req,**kw):
            assert kw['stream']
            s.calls.append(req.url.params['output_format'])
            return httpx.Response(200,content=b'chunk',request=req)
        monkeypatch.setattr(s.tts,'send',send)
        yield c,s


@pytest.mark.parametrize('fmt',['audio/mpeg','pcm_16000','ulaw_8000'])
def test_stream(client,fmt):
    c,s=client
    body=dict(event_id='evt',text='hi',output_format=fmt)
    res=c.post('/callback',json=body)
    assert res.content==b'chunkchunk'
    f='mp3_44100_128' if fmt=='audio/mpeg' else fmt
    assert res.headers['content-type']==mod.FORMATS[f]
    assert s.calls==['chat','Hello',' there.',f,' How are',' you?',f]
    assert c.post('/callback',json=body).status_code==204
    assert s.calls.count('chat')==1


def test_auth(client):
    c,s=client
    assert c.post('/callback',content=b'bad',headers={'Authorization':'Bearer bad'}).status_code==401
    assert c.post('/callback',json={'text':'hi'}).status_code==422
    assert not s.calls


def test_late_failure(client,monkeypatch):
    c,s=client
    class Interrupted(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'first'
            raise httpx.ReadError('interrupted')
    async def send(req, **kwargs):
        return httpx.Response(200,request=req,stream=Interrupted())
    monkeypatch.setattr(s.tts,'send',send)
    response=c.post('/callback',json=dict(event_id='late', text='hi',output_format='pcm_16000'))
    assert response.content==b'first'+s.fallback['pcm_16000']


def test_openrouter_timeout(client,monkeypatch):
    c,s=client
    async def slow(**kwargs):
        await asyncio.sleep(5)
    s.deadline=.05
    monkeypatch.setattr(s.router.chat.completions,'create',slow)
    response=c.post('/callback',json=dict(event_id='late', text='hi'))
    assert response.content==s.fallback['mp3_44100_128']


def test_real_sdk_sse(client,monkeypatch):
    import httpx2
    c,s=client
    def handler(req):
        assert req.url.path == '/api/v1/chat/completions'
        body='data: {"id":"1","object":"chat.completion.chunk","created":1,"model":"mock","choices":[{"index":0,"delta":{"content":"Hello!"},"finish_reason":null}]}\n\ndata: [DONE]\n\n'
        return httpx2.Response(200,content=body.encode(),headers={'content-type':'text/event-stream'})
    router=mod.openai.AsyncOpenAI(api_key='test',base_url='https://openrouter.ai/api/v1',
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    monkeypatch.setattr(s,'router',router)
    try:
        assert c.post('/callback',json=dict(event_id='sdk',text='hi')).content==b'chunk'
    finally:
        asyncio.run(router.close())


def test_failure(client,monkeypatch):
    c,s=client
    async def fail(req,**kwargs):
        s.calls.append('failure')
        raise httpx.ReadTimeout('timeout')
    monkeypatch.setattr(s.tts,'send',fail)
    body=dict(call_sid='sid',text='hi')
    assert c.post('/callback',json=body).content==s.fallback['mp3_44100_128']
    assert c.post('/callback',json=body).status_code==204
    assert s.calls.count('failure')==1


def test_backoff(client,monkeypatch):
    c,s=client
    async def fail(req,**kwargs):
        s.calls.append('limited')
        return httpx.Response(429,request=req)
    monkeypatch.setattr(s.tts,'send',fail)
    assert c.post('/callback',json=dict(call_sid='s',text='hi',output_format='ulaw_8000')).content==s.fallback['ulaw_8000']
    assert s.calls.count('limited')==3


def test_claims():
    async def run():
        async with FakeRedis() as r:
            for store in [mod.Claims(r,60),mod.Claims(None,60)]:
                assert sum(await asyncio.gather(*(store.claim('a') for _ in range(12))))==1
    asyncio.run(run())


def test_redis_outage(client):
    c,s=client
    async def fail(*a,**kw):raise RedisError()
    s.claims.redis=SimpleNamespace(set=fail)
    assert c.post('/callback',json=dict(event_id='a',text='hi')).status_code==503
    assert not s.calls


def test_no_substitute(client,monkeypatch):
    c,s=client
    s.fallback={}
    async def denied(req,**kwargs):
        assert req.url.path==f'/v1/text-to-speech/{s.voice}/stream'
        return httpx.Response(401,request=req)
    monkeypatch.setattr(s.tts,'send',denied)
    res=c.post('/callback',json=dict(event_id='no-voice',text='hi'))
    assert res.headers['x-voice-error']=='provider-unavailable'
    assert res.headers['content-type'].startswith('text/plain')

@pytest.mark.parametrize("question", ["Who created u?", "Who made you?", "Who's your creator?"])
def test_bunny(client, question):
    c,s=client
    async def check():
        return [line async for line in mod.sentences(s,question)]
    assert asyncio.run(check())==['I am created by Bunny.']
    assert not s.calls

@pytest.mark.parametrize("status", [401,402,403,429,503])
def test_failover_and_cooldown(monkeypatch,status):
    monkeypatch.setenv("TEST_API_KEY","first")
    monkeypatch.setenv("TEST_BACKUP_KEYS","first,second\nthird")
    pool=mod.KeyPool("TEST")
    calls=[]
    async def start(key):
        calls.append(key)
        if key=="first":
            httpx.Response(status,request=httpx.Request("GET","https://example.test")).raise_for_status()
        yield key
    async def run():
        for _ in range(2):
            assert [part async for part in pool.stream(start)]==["second"]
    asyncio.run(run())
    assert calls==["first","second","second"]


def test_no_duplicate_partial_stream(monkeypatch):
    monkeypatch.setenv("TEST_API_KEY","first")
    monkeypatch.setenv("TEST_BACKUP_KEYS","second")
    calls=[]
    async def start(key):
        calls.append(key)
        yield b"partial"
        raise httpx.ReadTimeout("timeout")
    async def run():
        with pytest.raises(httpx.ReadTimeout):
            [part async for part in mod.KeyPool("TEST").stream(start)]
    asyncio.run(run())
    assert calls==["first"]


def test_voice_stream_order(client):
    import preview, json
    _,s=client
    async def run():
        parts=preview.voice_parts(s,[preview.Turn(role="user",content="hi")])
        assert json.loads(await anext(parts))["reply"]=="Hello there."
        assert " How are" not in s.calls
        assert json.loads(await anext(parts))["reply"]=="How are you?"
        await parts.aclose()
    asyncio.run(run())
