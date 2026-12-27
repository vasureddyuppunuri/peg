import json, os, sys, base64
from pathlib import Path
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root))
from peg_voice import render
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen

class Peg(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(Path(__file__).resolve().parent),**kwargs)

    def do_POST(self):
        host=self.headers.get('Host')
        if (self.path!='/voice' or host not in ('127.0.0.1:8121','localhost:8121')
            or self.headers.get('Origin')!='http://'+host or self.headers.get_content_type()!='application/json'):
            return self.send_error(403)
        key=os.getenv('OPENROUTER_API_KEY')
        config=root/'PEG-KEY.txt'
        if config.exists():
            for line in config.read_text(encoding='utf-8-sig').splitlines():
                if line.startswith('OPENROUTER_API_KEY='):
                    key=line.partition('=')[2].strip() or key
        if not key:
            return self.send_error(503)
        try:
            size=int(self.headers['Content-Length'])
            if not 0<size<16000: raise ValueError()
            turns=json.loads(self.rfile.read(size))
            if not 1<=len(turns)<=5: raise ValueError()
            messages=[dict(role='system',content='You are Peg, a warm virtual penguin made by Bunny. Respond in one or two short spoken English sentences, without markdown. Listen without judgment. No diagnoses, harmful instructions, exclusivity or promises. For immediate danger encourage contacting emergency services and a trusted nearby person.')]
            for turn in turns:
                if turn['role'] not in ('user','assistant'): raise ValueError()
                messages.append(dict(role=turn['role'],content=turn['content'][:700]))
            payload=dict(model=os.getenv('OPENROUTER_MODEL','openrouter/free'),messages=messages,max_tokens=160)
            req=Request('https://openrouter.ai/api/v1/chat/completions',json.dumps(payload).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
            with urlopen(req,timeout=15) as response:
                reply=json.load(response)['choices'][0]['message']['content'].strip()
            if not reply: raise ValueError()
            reply=reply[:350]
            audio=base64.b64encode(render(reply)).decode('ascii')
        except Exception:
            return self.send_error(502)
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(json.dumps(dict(reply=reply,audio=audio)).encode())

if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1',8121),Peg).serve_forever()
