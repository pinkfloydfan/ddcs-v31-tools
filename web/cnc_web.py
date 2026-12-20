#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""CNC job page: upload, check, preview and send jobs to the Pi bridge. Standard library only.

Configuration comes from environment variables (set in /etc/cnc-web/config by install.sh):
  CNC_WEB_BIND      address:port to listen on, e.g. 100.64.0.10:8080
  CNC_WEB_STATE     state folder (jobs, SSH key)            default /var/lib/cnc-web
  CNC_WEB_PASSWORD  password hash file (cnc-web-passwd)     default /etc/cnc-web/password
  CNC_WEB_TOOLS     folder holding tools/cncjob.py          default /opt/cnc-web
  CNC_WEB_BRIDGE    SSH target of the bridge                default cnc@cnc-bridge.local
  CNC_WEB_BRIDGE_CMD  test only: a local command used instead of SSH to the bridge
The page cannot start, jog or stop the machine. Sending only puts a checked NAME.nc on the virtual stick.
The live panel reads position through the bridge's read-only "watch" command, only while someone is viewing.
"""
import hashlib, hmac, html, http.server, json, os, pathlib, re, resource, secrets, shlex, shutil
import socket, subprocess, sys, threading, time, urllib.parse

BIND = os.environ.get('CNC_WEB_BIND', '127.0.0.1:8080')
STATE = pathlib.Path(os.environ.get('CNC_WEB_STATE', '/var/lib/cnc-web'))
PWFILE = pathlib.Path(os.environ.get('CNC_WEB_PASSWORD', '/etc/cnc-web/password'))
TOOLS = pathlib.Path(os.environ.get('CNC_WEB_TOOLS', '/opt/cnc-web'))
BRIDGE = os.environ.get('CNC_WEB_BRIDGE', 'cnc@cnc-bridge.local')
BRIDGE_CMD = os.environ.get('CNC_WEB_BRIDGE_CMD')
JOBS = STATE / 'jobs'
MAX_UPLOAD = 50 * 1024 * 1024
KEEP_JOBS = 50
SESSION_HOURS = 12
NAME_OK = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,27}')

sessions = {}            # token -> expiry
fails = {}               # client ip -> (count, locked_until)
check_lock = threading.Lock()
state_lock = threading.Lock()


# ---------- password and sessions ----------
def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return f'scrypt$15$8$1${salt.hex()}${h.hex()}'


def password_ok(pw):
    try: _, n, r, p, salt, want = PWFILE.read_text().strip().split('$')
    except (OSError, ValueError): return False
    got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** int(n), r=int(r), p=int(p), maxmem=64 * 1024 * 1024)
    return hmac.compare_digest(got.hex(), want)


# ---------- checker and bridge ----------
def limit_child():
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (300, 300))


def check_job(name, data, stock, origin):
    sha = hashlib.sha256(data).hexdigest()
    d = JOBS / f'{sha[:16]}-{"x".join(map(fmt, stock))}-{"x".join(map(fmt, origin))}'
    if (d / 'meta.json').exists(): return d.name
    tmp = JOBS / f'.tmp-{secrets.token_hex(6)}'
    tmp.mkdir(parents=True)
    (tmp / f'{name}.nc').write_bytes(data)
    with check_lock:
        r = subprocess.run([sys.executable, '-I', str(TOOLS / 'tools/cncjob.py'), str(tmp / f'{name}.nc'),
                            '--stock', ','.join(map(fmt, stock)), '--origin', ','.join(map(fmt, origin)),
                            '--html', str(tmp / 'preview.html')],
                           capture_output=True, text=True, timeout=330, preexec_fn=limit_child)
    out = re.sub(r'\n\s*preview: .*', '', r.stdout + r.stderr).strip()
    meta = dict(name=name, sha=sha, size=len(data), stock=stock, origin=origin, ok=r.returncode == 0,
                output=out or f'checker failed (exit {r.returncode})', time=time.time(), sent=[])
    (tmp / 'meta.json').write_text(json.dumps(meta))
    with state_lock:
        if d.exists(): shutil.rmtree(tmp)
        else: tmp.rename(d)
        old = sorted((p for p in JOBS.iterdir() if not p.name.startswith('.')), key=lambda p: p.stat().st_mtime)
        for p in old[:-KEEP_JOBS]: shutil.rmtree(p, ignore_errors=True)
    return d.name


def bridge(args, data=None, timeout=60):
    cmd = shlex.split(BRIDGE_CMD) + args if BRIDGE_CMD else [
        'ssh', '-i', str(STATE / '.ssh/id_ed25519'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
        '-o', f'UserKnownHostsFile={STATE / ".ssh/known_hosts"}', '-o', 'StrictHostKeyChecking=yes', BRIDGE, *args]
    try:
        r = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)
        return r.returncode == 0, (r.stdout + r.stderr).decode(errors='replace').strip()
    except subprocess.TimeoutExpired:
        return False, 'the bridge did not answer in time'


class Feed:
    """Keeps one "watch" stream from the bridge open while the page is being viewed, and remembers the latest line."""
    IDLE_STOP = 30            # seconds without a viewer before the stream is closed

    def __init__(self):
        self.lock = threading.Lock()
        self.msg, self.t_line, self.t_seq, self.seq = None, 0.0, 0.0, None
        self.err, self.viewed, self.thread = 'starting', 0.0, None

    def cmd(self):
        if BRIDGE_CMD: return shlex.split(BRIDGE_CMD) + ['watch']
        return ['ssh', '-i', str(STATE / '.ssh/id_ed25519'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
                '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2',
                '-o', f'UserKnownHostsFile={STATE / ".ssh/known_hosts"}', '-o', 'StrictHostKeyChecking=yes', BRIDGE, 'watch']

    def run(self):
        while time.monotonic() - self.viewed < self.IDLE_STOP:
            try:
                proc = subprocess.Popen(self.cmd(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            except OSError as e:
                with self.lock: self.err = str(e)
                time.sleep(3); continue
            try:
                for line in proc.stdout:
                    try: m = json.loads(line)
                    except ValueError: continue
                    now = time.monotonic()
                    with self.lock:
                        self.msg, self.t_line, self.err = m, now, None
                        if m.get('seq') is not None and m['seq'] != self.seq: self.seq, self.t_seq = m['seq'], now
                    if now - self.viewed > self.IDLE_STOP: break
            finally:
                proc.kill(); proc.wait()
                tail = proc.stderr.read().decode(errors='replace').strip()[-200:]
                with self.lock: self.err = tail or 'the bridge closed the position stream'
            if time.monotonic() - self.viewed < self.IDLE_STOP: time.sleep(3)
        with self.lock: self.thread = None

    def status(self):
        now = time.monotonic()
        with self.lock:
            self.viewed = now
            if not self.thread:
                self.thread = threading.Thread(target=self.run, daemon=True); self.thread.start()
            m = self.msg or {}
            return {'mach': m.get('mach'), 'work': m.get('work'), 'header': m.get('header'),
                    'line_age': round(now - self.t_line, 2) if self.t_line else None,
                    'pos_age': round(now - self.t_seq, 2) if self.t_seq else None, 'error': self.err}


feed = Feed()


def fmt(v): return f'{v:g}'


# ---------- pages ----------
CSS = """body{font:16px/1.5 system-ui,sans-serif;margin:0;background:#f7f6f3;color:#1b1d1e}
main{max-width:900px;margin:0 auto;padding:20px}h1{font-size:22px}h2{font-size:18px;margin-top:28px}
.box{background:#fff;border:1px solid #d9d6cf;border-radius:10px;padding:16px;margin:12px 0}
pre{white-space:pre-wrap;background:#edeae3;padding:10px;border-radius:6px;font-size:14px}
.ok{color:#15803d;font-weight:700}.bad{color:#b42318;font-weight:700}.warn{border-left:4px solid #b42318}
input[type=number]{width:6em}button{font-size:16px;padding:8px 16px}iframe{width:100%;height:620px;border:1px solid #d9d6cf;border-radius:8px}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:4px 8px;border-bottom:1px solid #d9d6cf}
nav{display:flex;justify-content:space-between;align-items:center}a{color:#b45309}
.live{display:grid;grid-template-columns:auto repeat(4,1fr);gap:2px 14px;font:15px/1.4 ui-monospace,monospace}
.live b{font-family:system-ui,sans-serif}.big{font-size:22px;font-weight:700}#dot{display:inline-block;width:11px;height:11px;border-radius:50%;background:#999;margin-right:6px}
@media(prefers-color-scheme:dark){body{background:#17191b;color:#e9eaec}.box{background:#1f2225;border-color:#33383d}pre{background:#24282c}}"""

SAFETY = ('<p class="box warn"><b>This page never starts or moves the machine.</b> Copy each job to the '
          "controller's internal memory and run it from there. Start stays a physical button; keep a hand near the E-stop.</p>")


def page(title, body, logged_in=True):
    nav = ('<form method="post" action="/logout"><button>Log out</button></form>' if logged_in else '')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>'
            f'<nav><h1><a href="/" style="color:inherit;text-decoration:none">CNC jobs</a></h1>{nav}</nav>{body}</main></body></html>')


LIVE = """<div class="box"><h2 style="margin-top:0"><span id="dot"></span>Machine position <small id="lstate" style="font-weight:400">connecting...</small></h2>
<div class="live"><b></b><b>X</b><b>Y</b><b>Z</b><b>A</b>
<b>Work</b><span class="big" id="w0">-</span><span class="big" id="w1">-</span><span class="big" id="w2">-</span><span class="big" id="w3">-</span>
<b>Machine</b><span id="m0">-</span><span id="m1">-</span><span id="m2">-</span><span id="m3">-</span></div>
<p style="margin:8px 0 0;font-size:14px">Read from the controller about 10 times a second. Display only: it does not move the machine. Machine position is only meaningful after homing.</p></div>
<script>
(()=>{let busy=0;const $=i=>document.getElementById(i),f=v=>v==null?'-':v.toFixed(3);
async function poll(){if(busy||document.hidden)return;busy=1;try{const r=await fetch('/status.json',{cache:'no-store'});
const s=r.ok?await r.json():{error:r.status==401?'logged out':'page error '+r.status};let col='#b42318',txt;
const a=s.pos_age;if(s.mach&&a!=null&&a<0.6){col='#15803d';txt='live'}else if(s.mach&&a!=null&&a<3){col='#b45309';txt='delayed '+a.toFixed(1)+' s'}
else txt=s.header?'helper stopped: '+s.header:(s.error||(a!=null?'no update for '+a.toFixed(0)+' s':'no data'));
$('dot').style.background=col;$('lstate').textContent=txt;
for(let i=0;i<4;i++){$('m'+i).textContent=f(s.mach&&s.mach[i]);$('w'+i).textContent=f(s.work&&s.work[i]);$('w'+i).style.opacity=col=='#15803d'?1:.45}
const pv=document.querySelector('iframe');if(pv&&pv.contentWindow)pv.contentWindow.postMessage({work:col=='#b42318'?null:s.work},'*')}
catch(e){$('dot').style.background='#b42318';$('lstate').textContent='no connection to this page'}busy=0}
setInterval(poll,100);poll()})()</script>"""


UPLOAD_JS = """<script>
document.getElementById('up').onsubmit=async e=>{e.preventDefault();const f=document.getElementById('file').files[0];
if(!f)return;const q=new URLSearchParams({name:f.name});for(const k of['sx','sy','sz','ox','oy'])q.set(k,document.getElementById(k).value);
const s=document.getElementById('status');s.textContent='Checking... (big files can take a minute)';
const r=await fetch('/upload?'+q,{method:'POST',body:f,headers:{'Content-Type':'application/octet-stream'}});
if(r.ok){location=await r.text()}else{s.textContent=await r.text()}}</script>"""


def home_page():
    jobs = []
    if JOBS.exists():
        for d in sorted(JOBS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            try: m = json.loads((d / 'meta.json').read_text())
            except (OSError, ValueError): continue
            jobs.append(f'<tr><td><a href="/job/{d.name}">{html.escape(m["name"])}.nc</a></td><td>{"x".join(map(fmt, m["stock"]))}</td>'
                        f'<td class="{"ok" if m["ok"] else "bad"}">{"passed" if m["ok"] else "errors"}</td>'
                        f'<td>{"sent" if m["sent"] else ""}</td></tr>')
    ok, listing = bridge(['list'], timeout=15)
    stick = f'<pre>{html.escape(listing) or "(empty)"}</pre>' if ok else f'<p class="bad">Bridge not reachable: {html.escape(listing)}</p>'
    return page('CNC jobs', SAFETY + LIVE + f"""
<div class="box"><h2 style="margin-top:0">Check a job</h2>
<form id="up"><p><input type="file" id="file" accept=".nc,.tap,.txt" required></p>
<p>Stock (mm): X <input type="number" id="sx" step="any" min="1" required> Y <input type="number" id="sy" step="any" min="1" required>
thickness <input type="number" id="sz" step="any" min="0.1" required></p>
<p>Work zero from the stock's left-front corner (mm): X <input type="number" id="ox" step="any" value="0"> Y <input type="number" id="oy" step="any" value="0"></p>
<p>Z0 must be the top of the stock.</p><button>Check</button> <span id="status"></span></form></div>
<h2>Recent jobs</h2><table><tr><th>Job</th><th>Stock</th><th>Check</th><th></th></tr>{''.join(jobs) or '<tr><td colspan=4>none yet</td></tr>'}</table>
<h2>On the virtual stick now</h2>{stick}{UPLOAD_JS}""")


def job_page(jid, note=''):
    m = json.loads((JOBS / jid / 'meta.json').read_text())
    verdict = ('<p class="ok">No errors found. Still check the preview: clamps, tool and zero are not checked.</p>' if m['ok']
               else '<p class="bad">DO NOT RUN: the checker found errors. This job cannot be sent.</p>')
    send = ''
    if m['ok']:
        send = f"""<div class="box warn"><h2 style="margin-top:0">Send to the CNC</h2>
<p>The virtual stick disconnects for a few seconds. <b>Never send while a job is running.</b> A file of the same name on the stick is replaced.</p>
<form method="post" action="/job/{jid}/send"><label><input type="checkbox" name="idle" value="yes" required> The machine is stopped and idle</label>
<p><button>Send {html.escape(m['name'])}.nc</button></p></form>{''.join(f'<p>Sent {time.strftime("%d %b %H:%M", time.localtime(t))}</p>' for t in m['sent'])}</div>"""
    return page(m['name'], f"""{note}<h2>{html.escape(m['name'])}.nc</h2>
<p>Stock {'x'.join(map(fmt, m['stock']))} mm, work zero at {','.join(map(fmt, m['origin']))} · {m['size']:,} bytes</p>
{verdict}<pre>{html.escape(m['output'])}</pre>{send}
{LIVE}<h2>Preview</h2><p>The orange marker is the tool, placed from the controller's work position. If it is not where you expect, the work zero is not where the job assumes.</p>
<iframe src="/job/{jid}/preview" sandbox="allow-scripts" title="3D preview"></iframe>""")


# ---------- HTTP ----------
class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'cnc-web'
    sys_version = ''

    def log_message(self, f, *a): sys.stderr.write(f'{self.client_address[0]} {f % a}\n')

    def send(self, code, body, ctype='text/html; charset=utf-8', headers=()):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Cache-Control', 'no-store')
        for k, v in headers: self.send_header(k, v)
        if not any(k == 'Content-Security-Policy' for k, _ in headers):
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(b)

    def redirect(self, where, headers=()): self.send(303, '', headers=[('Location', where), *headers])

    def authed(self):
        c = {}
        for part in self.headers.get('Cookie', '').split(';'):
            k, _, v = part.strip().partition('='); c[k] = v
        exp = sessions.get(c.get('s', ''))
        return bool(exp and exp > time.time())

    def same_origin(self):
        o = self.headers.get('Origin')
        if o and o != 'null': return urllib.parse.urlsplit(o).netloc == self.headers.get('Host')
        # Some browsers send "Origin: null" or none; they all send Sec-Fetch-Site.
        return self.headers.get('Sec-Fetch-Site') == 'same-origin'

    def body(self, limit):
        n = int(self.headers.get('Content-Length') or 0)
        if n > limit: return None
        return self.rfile.read(n)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if not self.authed():
            if path == '/status.json': return self.send(401, '{"error": "logged out"}', 'application/json')
            if path != '/': return self.redirect('/')
            msg = '' if PWFILE.exists() else '<p class="bad">No password set yet. On the server run: sudo cnc-web-passwd</p>'
            return self.send(200, page('Log in', f'{msg}<form method="post" action="/login" class="box"><p><input type="password" name="pw" autofocus autocomplete="current-password"></p><button>Log in</button></form>', False))
        if path == '/': return self.send(200, home_page())
        if path == '/status.json': return self.send(200, json.dumps(feed.status()), 'application/json')
        m = re.fullmatch(r'/job/([0-9a-f]{16}-[0-9.x]+-[-0-9.x]+)(/preview)?', path)
        if m and (JOBS / m[1] / 'meta.json').exists():
            if m[2]:
                return self.send(200, (JOBS / m[1] / 'preview.html').read_bytes(), headers=[
                    ('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; sandbox allow-scripts")])
            return self.send(200, job_page(m[1]))
        self.send(404, page('Not found', '<p>Not found.</p>'))

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path)
        ip = self.client_address[0]
        if not self.same_origin(): return self.send(403, 'cross-site request refused', 'text/plain')
        if path.path == '/login':
            n, until = fails.get(ip, (0, 0))
            if until > time.time(): return self.send(429, page('Wait', f'<p class="bad">Too many wrong passwords. Try again in {int(until - time.time()) // 60 + 1} min.</p>', False))
            form = urllib.parse.parse_qs((self.body(4096) or b'').decode(errors='replace'))
            if password_ok(form.get('pw', [''])[0]):
                fails.pop(ip, None)
                tok = secrets.token_urlsafe(32); sessions[tok] = time.time() + SESSION_HOURS * 3600
                return self.redirect('/', [('Set-Cookie', f's={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS * 3600}')])
            time.sleep(1)
            n += 1
            fails[ip] = (0, time.time() + 300) if n >= 5 else (n, 0)   # 5 wrong in a row: locked 5 min
            return self.send(401, page('Log in', '<p class="bad">Wrong password.</p><p><a href="/">Try again</a></p>', False))
        if not self.authed(): return self.send(401, 'log in first', 'text/plain')
        if path.path == '/logout':
            for part in self.headers.get('Cookie', '').split(';'):
                k, _, v = part.strip().partition('=')
                if k == 's': sessions.pop(v, None)
            return self.redirect('/', [('Set-Cookie', 's=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')])
        if path.path == '/upload':
            q = {k: v[0] for k, v in urllib.parse.parse_qs(path.query).items()}
            stem = q.get('name', '').rsplit('.', 1)[0]
            if not NAME_OK.fullmatch(stem):
                return self.send(400, 'Rename the file: letters, digits, _ and - only (up to 28), no spaces.', 'text/plain')
            try:
                stock = [float(q[k]) for k in ('sx', 'sy', 'sz')]; origin = [float(q.get(k) or 0) for k in ('ox', 'oy')]
                assert all(0 < v < 10000 for v in stock) and all(abs(v) < 10000 for v in origin)
            except (KeyError, ValueError, AssertionError):
                return self.send(400, 'Enter the stock size and work zero as numbers in mm.', 'text/plain')
            data = self.body(MAX_UPLOAD)
            if not data: return self.send(413, 'The file is empty or over 50 MB.', 'text/plain')
            try: jid = check_job(stem, data, stock, origin)
            except subprocess.TimeoutExpired: return self.send(500, 'The checker took too long on this file.', 'text/plain')
            return self.send(200, f'/job/{jid}', 'text/plain')
        m = re.fullmatch(r'/job/([0-9a-f]{16}-[0-9.x]+-[-0-9.x]+)/send', path.path)
        if m and (JOBS / m[1] / 'meta.json').exists():
            form = urllib.parse.parse_qs((self.body(4096) or b'').decode(errors='replace'))
            meta_p = JOBS / m[1] / 'meta.json'; meta = json.loads(meta_p.read_text())
            if not meta['ok']: return self.send(400, page('Refused', '<p class="bad">This job did not pass the checker.</p>'))
            if form.get('idle') != ['yes']: return self.send(400, job_page(m[1], '<p class="bad">Not sent: confirm the machine is idle.</p>'))
            data = (JOBS / m[1] / f'{meta["name"]}.nc').read_bytes()
            if hashlib.sha256(data).hexdigest() != meta['sha']: return self.send(500, page('Error', '<p class="bad">Stored job is damaged; upload it again.</p>'))
            ok, out = bridge(['put', f'{meta["name"]}.nc', meta['sha']], data, timeout=120)
            if ok:
                with state_lock: meta['sent'].append(time.time()); meta_p.write_text(json.dumps(meta))
                note = f'<p class="ok">Sent: {html.escape(out)}. Copy it to internal memory on the controller before running.</p>'
            else:
                note = f'<p class="bad">NOT SENT: {html.escape(out)}</p>'
            return self.send(200, job_page(m[1], note))
        self.send(404, 'not found', 'text/plain')


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def server_bind(self):
        # Lets the service start before Tailscale has brought its address up.
        self.socket.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_FREEBIND', 15), 1)
        super().server_bind()


def main():
    if sys.argv[1:] == ['passwd']:
        import getpass
        a = getpass.getpass('New web password: ')
        if len(a) < 10: sys.exit('Use at least 10 characters.')
        if getpass.getpass('Again: ') != a: sys.exit('They did not match.')
        tmp = PWFILE.with_suffix('.new'); tmp.write_text(hash_password(a) + '\n'); os.chmod(tmp, 0o640)
        shutil.chown(tmp, 'root', 'cnc-web') if os.geteuid() == 0 else None
        tmp.replace(PWFILE); print('Password set. Existing logins stay valid until the service restarts.'); return
    JOBS.mkdir(parents=True, exist_ok=True)
    host, port = BIND.rsplit(':', 1)
    srv = Server((host, int(port)), Handler)
    print(f'cnc-web on http://{BIND}', file=sys.stderr)
    srv.serve_forever()


if __name__ == '__main__': main()
