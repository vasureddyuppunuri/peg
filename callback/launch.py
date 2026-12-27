"""Local launcher. Provider clients only read their process environment."""
import os, re, secrets, sys, asyncio
from pathlib import Path

here = Path(__file__).resolve().parent
keys = here.parent / 'api.txt'
if keys.exists():
    for value in re.findall(r'sk[-_][a-zA-Z0-9_-]+', keys.read_text(encoding='utf-8-sig')):
        if value.startswith('sk-or-'):
            os.environ.setdefault('OPENROUTER_API_KEY',value)
        elif value.startswith('sk_'):
            os.environ.setdefault('ELEVENLABS_API_KEY',value)
os.environ['ELEVENLABS_VOICE_ID']='jKjt13bwGD2cc288Fzw4'
os.environ.setdefault('WEBHOOK_TOKEN',secrets.token_urlsafe(40))
os.environ.setdefault('OPENROUTER_MODEL','nvidia/nemotron-3.5-lightning:free')
os.environ.setdefault('PUBLIC_ORIGIN','http://127.0.0.1:8123')

if __name__=='__main__':
    import uvicorn
    uvicorn.run('preview:app',host='127.0.0.1',port=8123,access_log=False)
