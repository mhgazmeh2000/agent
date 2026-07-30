#!/usr/bin/env python3
"""Codespace Agent — Backend with SOCKS5 Proxy & Security"""

import http.server, json, sqlite3, os, sys, re, urllib.parse, time, socketserver, subprocess, platform, base64, secrets
import requests as req

HTTP_PORT = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == '--port' else int(os.environ.get('PORT', 8000))
START_TIME = time.time(); LOG_BUFFER = []

# SCRIPT_DIR must be defined BEFORE DB_PATH uses it
if getattr(sys, 'frozen', False):
    SCRIPT_DIR = os.path.dirname(sys.executable)
else:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(SCRIPT_DIR, 'codespace.db')

ALLOWED_EXEC = ['echo','dir','type','systeminfo','tasklist','wmic','netstat','driverquery','chkdsk','sfc','powercfg','ipconfig','ping','tracert','nslookup','whoami','hostname','ver','set','findstr','find','sort','more','tree','where','path','getmac','arp','route','net','sc','schtasks','reg','python','pip','pip3','node','npm','git']

# Ensure DB tables exist
def _init_tables():
    c = db()
    c.executescript("""CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, content TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS chat_sessions(id TEXT PRIMARY KEY, title TEXT, mode TEXT, messages TEXT, created_at INTEGER, updated_at INTEGER);""")
    c.commit(); c.close()
    log("DB tables ready")

def log(msg):
    ts = time.strftime('%H:%M:%S')
    LOG_BUFFER.append(f"[{ts}] {msg}")
    LOG_BUFFER[:] = LOG_BUFFER[-200:]
    print(f"[{ts}] {msg}")  # print to console

# ======== API Key Encryption ========
def _get_or_create_key():
    """Generate or retrieve the encryption secret from DB"""
    c = db()
    row = c.execute("SELECT value FROM settings WHERE key='_encrypt_secret'").fetchone()
    if row: c.close(); return row['value'].encode()
    secret = secrets.token_hex(32)
    c.execute("INSERT OR REPLACE INTO settings VALUES('_encrypt_secret',?)", (secret,))
    c.commit(); c.close()
    return secret.encode()



def encrypt_api_key(plaintext):
    if not plaintext: return ""
    secret = _get_or_create_key()
    data = plaintext.encode()
    result = bytes(a ^ secret[i % len(secret)] for i, a in enumerate(data))
    return "XOR$" + base64.b64encode(result).decode()

def decrypt_api_key(encrypted):
    if not encrypted: return ""
    if encrypted.startswith("XOR$"):
        try:
            secret = _get_or_create_key()
            data = base64.b64decode(encrypted[4:])
            return "".join(chr(a ^ secret[i % len(secret)]) for i, a in enumerate(data))
        except: pass
    return encrypted


def sget():
    c=db(); r=c.execute("SELECT key,value FROM settings").fetchall(); c.close()
    result = {x['key']:x['value'] for x in r}
    # Decrypt API keys on read
    for k in ('apiKey', 'apiKeys'):
        if k in result and result[k]:
            try:
                if isinstance(result[k], str) and result[k].startswith('{"'):
                    keys = json.loads(result[k])
                    for pk in keys:
                        if keys[pk]: keys[pk] = decrypt_api_key(keys[pk])
                    result[k] = json.dumps(keys)
                else:
                    result[k] = decrypt_api_key(result[k])
            except: pass
    # Remove internal secret from output
    result.pop('_encrypt_secret', None)
    return result

def sput(d):
    c=db()
    # Encrypt API keys before storing
    for k in ('apiKey', 'apiKeys'):
        if k in d and d[k]:
            try:
                if isinstance(d[k], str) and d[k].startswith('{"'):
                    keys = json.loads(d[k])
                    for pk in keys:
                        if keys[pk]: keys[pk] = encrypt_api_key(keys[pk])
                    d[k] = json.dumps(keys)
                else:
                    d[k] = encrypt_api_key(str(d[k]))
            except: pass
    for k,v in d.items():
        if k != '_encrypt_secret':
            c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(k,str(v)))
    c.commit(); c.close()

def clist():
    c=db(); r=c.execute("SELECT * FROM chat_sessions ORDER BY updated_at DESC").fetchall(); c.close()
    o=[dict(x) for x in r]
    for x in o: x['messages']=json.loads(x['messages']) if x['messages'] else []
    return o
def cpost(d): c=db(); sid=d.get('id','s_'+str(int(time.time()*1000))); c.execute("INSERT OR REPLACE INTO chat_sessions VALUES(?,?,?,?,?,?)",(sid,d.get('title','new'),d.get('mode','agent'),json.dumps(d.get('messages',[])),d.get('createdAt',0),d.get('updatedAt',0))); c.commit(); c.close(); return {'id':sid}
def cput(sid,d): c=db(); f={k:v for k,v in d.items() if k in ('title','mode','messages','updated_at')}; f['messages']=json.dumps(f.get('messages',[])); c.execute("UPDATE chat_sessions SET "+','.join(k+'=?' for k in f)+" WHERE id=?",list(f.values())+[sid]); c.commit(); c.close()
def cdel(sid): c=db(); c.execute("DELETE FROM chat_sessions WHERE id=?",(sid,)); c.commit(); c.close()
def cmsg(sid): c=db(); r=c.execute("SELECT messages FROM chat_sessions WHERE id=?",(sid,)).fetchone(); c.close(); return json.loads(r['messages']) if r else []

def sstat(): dbs=os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0; return {'uptime':int(time.time()-START_TIME),'db_mb':round(dbs/1024/1024,2),'pid':os.getpid()}

def exec_cmd(cmd, to=30, client_ip='127.0.0.1'):
    if client_ip not in ('127.0.0.1', '::1', 'localhost'):
        return {'stdout':'','stderr':'Forbidden: localhost only','exit_code':-1,'command':cmd}
    first = cmd.strip().split()[0].lower() if cmd.strip() else ''
    if first not in ALLOWED_EXEC:
        return {'stdout':'','stderr':f'Command "{first}" not allowed','exit_code':-1,'command':cmd}
    try:
        sh='/c' if platform.system()=='Windows' else '-c'; sh2='cmd.exe' if platform.system()=='Windows' else '/bin/sh'
        p=subprocess.run([sh2,sh,cmd],capture_output=True,text=True,timeout=to,cwd=SCRIPT_DIR)
        log(f"exec: {cmd[:80]}")
        return {'stdout':(p.stdout or '')[-10000:],'stderr':(p.stderr or '')[-5000:],'exit_code':p.returncode,'command':cmd}
    except subprocess.TimeoutExpired: return {'stdout':'','stderr':f'TIMEOUT {to}s','exit_code':-1,'command':cmd}
    except Exception as e: return {'stdout':'','stderr':str(e),'exit_code':-1,'command':cmd}

def http_fetch(url, headers, json_body=None, timeout=60, use_socks=False):
    if use_socks:
        try:
            import socket, socks as sks
            sks.set_default_proxy(sks.SOCKS5, '127.0.0.1', 12334); sks.wrap_module(socket)
        except: pass
    try:
        if json_body: r = req.post(url, headers=headers, json=json_body, timeout=timeout)
        else: r = req.get(url, headers=headers, timeout=timeout)
        return r
    finally:
        if use_socks:
            try: sks.unwrap_module(socket)
            except: pass

def fetch_models(base_url, api_key):
    # Clean base_url: strip trailing /models, /v1/models etc.
    clean = base_url.rstrip('/')
    if clean.endswith('/models'): clean = clean[:len(clean)-7]
    elif clean.endswith('/v1/models'): clean = clean[:len(clean)-10]
    log(f"FETCH MODELS: {clean}")
    candidates = [clean+'/models', clean+'/v1/models'] if not clean.endswith('/v1') else [clean+'/models']
    candidates = list(dict.fromkeys(candidates))  # dedup
    for url in candidates:
        for use_socks in [False, True]:
            try:
                r = http_fetch(url, {"Authorization":f"Bearer {api_key}"}, use_socks=use_socks)
                tag = " [SOCKS5]" if use_socks else ""
                log(f"  {url} -> HTTP {r.status_code}{tag}")
                if r.status_code == 200:
                    d = r.json()
                    raw = d.get("data", d) or []
                    ids = [m.get("id",m) if isinstance(m,dict) else str(m) for m in raw]
                    log(f"  ✅ {len(ids)} models (raw items: {len(raw)})")
                    if ids: return ids
                elif r.status_code >= 400:
                    log(f"  ⚠️ HTTP {r.status_code}: {r.text[:200]}")
            except Exception as e:
                log(f"  ❌ {type(e).__name__}: {str(e)[:80]}")
    log("  ❌ FAILED: 0 models"); return []

def stream_chat(h, base_url, api_key, model, messages, use_socks=False):
    """Send chat request — try non-streaming first (proven to work), stream as fallback"""
    start_t = time.time()
    # Clean provider URL - remove any /models suffix
    provider = base_url.rstrip('/')
    if provider.endswith('/models'): provider = provider[:len(provider)-7]
    elif provider.endswith('/v1/models'): provider = provider[:len(provider)-10]
    log(f"CHAT START model={model} provider={provider[:50]} msgs={len(messages)}")
    h.send_response(200); h.send_header("Content-Type","text/event-stream"); h.send_header("Cache-Control","no-cache"); h.send_header("Connection","keep-alive")
    for k,v in cors(): h.send_header(k,v); h.end_headers()
    
    if use_socks:
        try:
            import socket, socks as sks
            sks.set_default_proxy(sks.SOCKS5, "127.0.0.1", 12334); sks.wrap_module(socket)
            log("  [SOCKS5 enabled]")
        except: pass
    
    try:
        # === TRY 1: Non-streaming via http.client (exactly like curl) ===
        import http.client, urllib.parse
        # Build body: remove system messages, send minimal fields like curl
        clean_msgs = [m for m in messages if m.get("role") != "system"]
        body_ns = json.dumps({"model":model,"messages":clean_msgs}, ensure_ascii=False).encode('utf-8')
        purl = urllib.parse.urlparse(provider+"/chat/completions")
        log(f"  TRY http.client → {purl.hostname}:{purl.port or 443} body={len(body_ns)}b msgs={len(clean_msgs)}")
        
        if purl.scheme == 'https':
            if use_socks:
                import socket as sk2, socks as sks2; sks2.set_default_proxy(sks2.SOCKS5, "127.0.0.1", 12334); sks2.wrap_module(sk2)
            conn = http.client.HTTPSConnection(purl.hostname, purl.port or 443, timeout=30)
        else:
            conn = http.client.HTTPConnection(purl.hostname, purl.port or 80, timeout=30)
        
        conn.request("POST", purl.path + ("?"+purl.query if purl.query else ""),
            body=body_ns,
            headers={"Content-Type":"application/json","Authorization":f"Bearer {api_key}"})
        r_ns = conn.getresponse()
        r_ns.body = r_ns.read().decode()
        r_ns.json = lambda: json.loads(r_ns.body)
        r_ns.text = r_ns.body
        
        if r_ns.status == 200:
            data = r_ns.json()
            content = data.get("choices",[{}])[0].get("message",{}).get("content","")
            if content:
                conn.close()
                elapsed = time.time()-start_t; speed = int(len(content)/max(1,elapsed))
                log(f"  ✅ NON-STREAM: {len(content)}c in {elapsed:.1f}s ({speed} c/s)")
                # Simulate streaming
                pos = 0
                while pos < len(content):
                    chunk = content[pos:pos+8]; pos += 8
                    h.wfile.write(f"data: {json.dumps({'content':chunk,'reasoning':'','full':content[:pos]})}\n\n".encode()); h.wfile.flush()
                    time.sleep(0.01)
                h.wfile.write(f"data: {json.dumps({'done':True,'full':content})}\n\n".encode()); h.wfile.flush()
                return
            else:
                conn.close()
                log(f"  ⚠️ Non-stream returned HTTP 200 but empty content. Raw keys: {list(data.keys())[:10]}")
                # Try parsing as OpenAI chat format
                msg = data.get("choices",[{}])[0].get("message",{})
                log(f"  Message structure: {json.dumps(msg)[:200]}")
        else:
            err = r_ns.text[:300]
            log(f"  ❌ Non-stream HTTP {r_ns.status}: {err}")
            # Translate to Persian for user
            em = "مدل پاسخگو نیست."
            if "rejected" in err: em = "مدل این درخواست را رد کرد. از مدل رایگان (mistral-large یا agnes-2.0-flash) استفاده کنید."
            elif "credits" in err or "402" in str(r_ns.status): em = "اعتبار کافی نیست. از مدل‌های رایگان استفاده کنید یا حساب را شارژ کنید."
            elif "401" in str(r_ns.status): em = "کلید API نامعتبر است."
            h.wfile.write(f"data: {json.dumps({'error':em})}\n\n".encode()); h.wfile.flush(); return
        log(f"  TRY streaming (iter_content)")
        body_s = {"model":model,"messages":messages,"stream":True,"temperature":0.7}
        r_s = req.post(provider+"/chat/completions",
            headers={"Content-Type":"application/json","Authorization":f"Bearer {api_key}"},
            json=body_s, timeout=180, stream=True)
        log(f"  Streaming HTTP {r_s.status_code}")
        
        if r_s.status_code == 200:
            full = ""; buf = b""
            for chunk in r_s.iter_content(chunk_size=1):
                if not chunk: continue
                buf += chunk
                while b"\n\n" in buf:
                    msg, buf = buf.split(b"\n\n", 1)
                    lines = msg.split(b"\n")
                    for line in lines:
                        if line.startswith(b"data: "):
                            d2 = line[6:].decode("utf-8","replace")
                            if d2 == "[DONE]":
                                elapsed = time.time()-start_t
                                if full:
                                    log(f"  ✅ STREAM: {len(full)}c in {elapsed:.1f}s")
                                    h.wfile.write(f"data: {json.dumps({'done':True,'full':full})}\n\n".encode()); h.wfile.flush()
                                    return
                                break
                            try:
                                jj = json.loads(d2)
                                delta = jj.get("choices",[{}])[0].get("delta",{})
                                ch = delta.get("content",""); rh = delta.get("reasoning_content","") or delta.get("thinking","")
                                if ch or rh:
                                    full += (ch or "")
                                    h.wfile.write(f"data: {json.dumps({'content':ch or '','reasoning':rh or '','full':full})}\n\n".encode()); h.wfile.flush()
                            except: pass
            if full:
                elapsed = time.time()-start_t
                log(f"  ✅ STREAM DONE: {len(full)}c in {elapsed:.1f}s")
                h.wfile.write(f"data: {json.dumps({'done':True,'full':full})}\n\n".encode()); h.wfile.flush()
                return
        
        # === BOTH FAILED ===
        log(f"  ❌ ALL METHODS FAILED — no content received")
        h.wfile.write(f"data: {json.dumps({'error':'مدل پاسخی نداد. curl مستقیم جواب میده ولی SSE parse نمیشه. مدل رایگان مثل mistral-large یا glm-5.2 (Babel Town) رو امتحان کن.'})}\n\n".encode()); h.wfile.flush()
        
    except Exception as e:
        try: conn.close()
        except: pass
        elapsed = time.time()-start_t
        log(f"  ❌ EXCEPTION after {elapsed:.1f}s: {type(e).__name__}: {str(e)[:150]}")
        try:
            h.wfile.write(f"data: {json.dumps({'error':f'خطا: {str(e)[:150]}'})}\n\n".encode()); h.wfile.flush()
        except: pass
    finally:
        if use_socks:
            try: sks.unwrap_module(socket)
            except: pass

# ======== MISSING UTILITIES (restored) ========
def db(): c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row; c.execute("PRAGMA journal_mode=WAL"); return c
def cors(): return [('Access-Control-Allow-Origin','*'),('Access-Control-Allow-Methods','*'),('Access-Control-Allow-Headers','*')]

def send_json(h,d,s=200):
    b = json.dumps(d,ensure_ascii=False).encode()
    h.send_response(s); h.send_header('Content-Type','application/json; charset=utf-8'); h.send_header('Content-Length',str(len(b)))
    for k,v in cors(): h.send_header(k,v); h.end_headers(); h.wfile.write(b)

def send_html(h,html_str,code=200):
    b = html_str.encode('utf-8')
    h.send_response(code); h.send_header('Content-Type','text/html; charset=utf-8'); h.send_header('Content-Length',str(len(b)))
    for k,v in cors(): h.send_header(k,v); h.end_headers(); h.wfile.write(b)

def read_body(h): l = int(h.headers.get('Content-Length',0)); return json.loads(h.rfile.read(l)) if l else {}

def flist(): c=db(); r=c.execute("SELECT path FROM files ORDER BY path").fetchall(); c.close(); return [x['path'] for x in r]
def fget(p): c=db(); r=c.execute("SELECT content FROM files WHERE path=?",(p,)).fetchone(); c.close(); return r['content'] if r else None
def fput(p,ct): c=db(); c.execute("INSERT OR REPLACE INTO files VALUES(?,?)",(p,ct)); c.commit(); c.close()
def fdel(p): c=db(); c.execute("DELETE FROM files WHERE path=?",(p,)); c.commit(); c.close()

def get_static():
    # EXE: check both bundle dir and cwd
    if getattr(sys, 'frozen', False):
        candidates = [
            os.path.join(sys._MEIPASS, 'index.html'),
            os.path.join(os.path.dirname(sys.executable), 'index.html'),
            os.path.join(os.getcwd(), 'index.html'),
        ]
    else:
        candidates = [
            os.path.join(SCRIPT_DIR, 'index.html'),
            os.path.join(SCRIPT_DIR, 'codespace-agent.html'),
            os.path.join(os.getcwd(), 'index.html'),
        ]
    for p in candidates:
        if os.path.exists(p):
            log(f"HTML: {p}")
            return open(p,'r',encoding='utf-8').read()
    log(f"HTML NOT FOUND in: {candidates}")
    return '<h1>Codespace Agent</h1><p>index.html not found. Put it next to server.py.</p>'

class RequestHandler(http.server.BaseHTTPRequestHandler):
    def do_OPTIONS(self): self.send_response(204); [self.send_header(k,v) for k,v in cors()]; self.end_headers()

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if p in ('/', '/codespace-agent.html'): return send_html(self, get_static())
        if p == '/api/files': return send_json(self, flist())
        if p == '/api/settings': return send_json(self, sget())
        if p == '/api/chat/sessions': return send_json(self, clist())
        if p == '/api/system/status': return send_json(self, sstat())
        m = re.match(r'^/api/files/(.+)$', p)
        if m:
            c = fget(urllib.parse.unquote(m.group(1)))
            return send_json(self, {'path':m.group(1),'content':c}) if c is not None else send_json(self, {'error':'not found'}, 404)
        m = re.match(r'^/api/chat/sessions/([^/]+)/messages$', p)
        if m: return send_json(self, cmsg(m.group(1)))
        send_html(self, get_static())

    def do_POST(self):
        try:
            p = urllib.parse.urlparse(self.path).path; d = read_body(self)
            if p == '/api/chat': return stream_chat(self, d.get('baseUrl',''), d.get('apiKey',''), d.get('model',''), d.get('messages',[]), d.get('useSocks',False))
            if p == '/api/chat/sessions': return send_json(self, cpost(d), 201)
            if p == '/api/models/fetch': return send_json(self, {'models': fetch_models(d.get('baseUrl',''), d.get('apiKey',''))})
            if p in ('/api/system/exec', '/api/system/exec-admin'):
                return send_json(self, exec_cmd(d.get('command',''), d.get('timeout',30), self.client_address[0]))
            send_json(self, {'error':'not found'}, 404)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:
            try: send_json(self, {'error':str(e)[:100]}, 500)
            except: pass

    def do_PUT(self):
        try:
            p = urllib.parse.urlparse(self.path).path; d = read_body(self)
            if p == '/api/settings': sput(d); return send_json(self, {'ok':True})
            m = re.match(r'^/api/files/(.+)$', p)
            if m: fput(urllib.parse.unquote(m.group(1)), d.get('content','')); return send_json(self, {'ok':True})
            m = re.match(r'^/api/chat/sessions/([^/]+)$', p)
            if m: cput(m.group(1), d); return send_json(self, {'ok':True})
            send_json(self, {'error':'not found'}, 404)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass  # Client disconnected before response - ignore
        except Exception as e:
            try: send_json(self, {'error':str(e)[:100]}, 500)
            except: pass

    def do_DELETE(self):
        try:
            p = urllib.parse.urlparse(self.path).path
            m = re.match(r'^/api/files/(.+)$', p)
            if m: fdel(urllib.parse.unquote(m.group(1))); return send_json(self, {'ok':True})
            m = re.match(r'^/api/chat/sessions/([^/]+)$', p)
            if m: cdel(m.group(1)); return send_json(self, {'ok':True})
            send_json(self, {'error':'not found'}, 404)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:
            try: send_json(self, {'error':str(e)[:100]}, 500)
            except: pass

    def log_message(self, fmt, *args):
        if '/api/' in str(args[0]): sys.stderr.write(f"[api] {args[0]}\n")

class TS(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True; daemon_threads = True

if __name__ == '__main__':
    # Write startup to a visible log file (helps debug EXE)
    import datetime
    log_file = os.path.join(SCRIPT_DIR, 'agent_startup.log')
    with open(log_file, 'w') as lf:
        lf.write(f"Startup: {datetime.datetime.now()}\nPort: {HTTP_PORT}\nDB: {DB_PATH}\n")
    print('='*55)
    print(f'   Codespace Agent :{HTTP_PORT}')
    print(f'   DB: {DB_PATH}')
    print('='*55)
    _init_tables()
    s = TS(('0.0.0.0', HTTP_PORT), RequestHandler)
    print(f'  Open http://localhost:{HTTP_PORT} in your browser')
    with open(log_file, 'a') as lf:
        lf.write(f"Server started on port {HTTP_PORT}\nOpen http://localhost:{HTTP_PORT}\n---\n")
    try: s.serve_forever()
    except KeyboardInterrupt: print('\nStopped.'); s.shutdown()
    except Exception as e:
        with open(log_file, 'a') as lf:
            import traceback
            lf.write(f"FATAL: {e}\n{traceback.format_exc()}\n")
        raise
