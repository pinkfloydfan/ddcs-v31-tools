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
  CNC_WEB_JOG       1 turns on the Jog tab (step jogs and zero-all through the bridge's keyboard). Off by default.
  CNC_WEB_JOG_DISTS the controller's four jog distances #2020-#2023, default 0.01,0.1,1,10
The page cannot start a job, stop, reset, home or go to zero. Sending only puts a checked NAME.nc on the virtual stick.
The Jog tab taps one step key at a time and checks every move against the live position; any mismatch locks it.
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
            return {'mach': m.get('mach'), 'work': m.get('work'), 'header': m.get('header'), 'status': m.get('status'),
                    'stopped_at': m.get('stopped_at'), 'stopped_status': m.get('stopped_status'),
                    'line_age': round(now - self.t_line, 2) if self.t_line else None,
                    'pos_age': round(now - self.t_seq, 2) if self.t_seq else None, 'error': self.err}


    def snapshot(self):
        with self.lock:
            m = self.msg or {}
            return self.seq, m.get('mach'), m.get('work'), (time.monotonic() - self.t_seq) if self.t_seq else None



feed = Feed()


class Jog:
    """Step jogging through the bridge keyboard, one verified step at a time."""
    ENABLED = os.environ.get('CNC_WEB_JOG') == '1'
    DISTS = tuple(float(v) for v in os.environ.get('CNC_WEB_JOG_DISTS', '0.01,0.1,1,10').split(','))
    STEPS = (320, 320, 320, 640)       # motor steps per unit, settings #34-#36, #38
    IDLE = 600                         # seconds without a jog before the session ends

    def __init__(self):
        self.busy = threading.Lock()
        self.armed, self.idx, self.locked, self.last, self.note = False, None, None, 0.0, ''

    def state(self):
        if self.armed and time.time() - self.last > self.IDLE: self.armed, self.note = False, 'session ended after 10 min idle'
        return {'enabled': self.ENABLED, 'armed': self.armed, 'dist': self.DISTS[self.idx] if self.idx is not None else None,
                'idx': self.idx, 'dists': self.DISTS, 'locked': self.locked, 'note': self.note, 'busy': self.busy.locked()}

    def lock(self, why):
        self.armed, self.locked = False, why
        return why

    def live(self):
        seq, mach, work, age = feed.snapshot()
        if not mach or age is None or age > 0.6: raise RuntimeError('no live position from the controller')
        return seq, mach, work

    def settle(self, seq0, mach0, expect_move, timeout):
        """Wait until the position has moved (if expected) and then held still for 0.35 s. Returns (mach, work)."""
        t0 = time.monotonic(); moved = not expect_move; still_since, last = None, None
        while time.monotonic() - t0 < timeout:
            seq, mach, work, age = feed.snapshot()
            if seq != seq0 and mach:
                if mach != mach0: moved = True
                if mach == last: still_since = still_since or time.monotonic()
                else: still_since, last = None, mach
                if moved and still_since and time.monotonic() - still_since >= 0.35: return mach, work
            time.sleep(0.03)
        raise TimeoutError

    def arm(self, idx):
        if not self.ENABLED: return 'jogging is turned off on this server'
        if idx not in range(len(self.DISTS)): return 'pick the distance shown on the controller'
        self.live()
        self.armed, self.idx, self.locked, self.last, self.note = True, idx, None, time.time(), ''

    def run(self, fn):
        if not self.ENABLED: return 'jogging is turned off on this server'
        if not self.busy.acquire(blocking=False): return 'busy with the previous step'
        try:
            if not self.state()['armed']: return self.locked or self.note or 'start a jog session first'
            self.last = time.time()
            return fn()
        except RuntimeError as e: return str(e)
        finally: self.busy.release()

    def step(self, axis, sign):
        def go():
            i = 'xyz'.index(axis); k = self.STEPS[i]; d = self.DISTS[self.idx]
            seq0, m0, _ = self.live()
            ok, out = bridge(['key', f'{axis}{"+" if sign > 0 else "-"}'], timeout=10)
            if not ok: return self.lock(f'key not delivered: {out}')
            want = round(d * k) / k * sign
            try: m1, _ = self.settle(seq0, m0, want != 0, 2.5 + d * 0.06)
            except TimeoutError: return self.lock(f'{axis.upper()} did not move as expected within the time allowed. Is the controller in READY and STEP mode?')
            delta = [b - a for a, b in zip(m0, m1)]
            bad = [f'{"XYZA"[j]} {delta[j]:+.4f}' for j in range(4) if abs(delta[j] - (want if j == i else 0)) > 0.6 / self.STEPS[j]]
            if bad: return self.lock(f'expected {axis.upper()} {want:+.4f} mm, measured {", ".join(bad)}. Check the mode is STEP and the distance on screen is {d:g}.')
        return self.run(go)

    def set_dist(self, idx):
        def go():
            if idx not in range(len(self.DISTS)): return 'unknown distance'
            n = (idx - self.idx) % len(self.DISTS)
            if n:
                ok, out = bridge(['key'] + ['step'] * n, timeout=10)
                if not ok: return self.lock(f'key not delivered: {out}')
            self.idx = idx; self.note = f'distance {self.DISTS[idx]:g}: the next step checks it'
        return self.run(go)

    def zero_all(self):
        def go():
            seq0, m0, w0 = self.live()
            ok, out = bridge(['key', 'zero-all'], timeout=10)
            if not ok: return self.lock(f'key not delivered: {out}')
            t0 = time.monotonic()
            while time.monotonic() - t0 < 3:
                seq, m, w, _ = feed.snapshot()
                if seq != seq0 and w and all(abs(v) < 0.0005 for v in w[:3]):
                    if m != m0: return self.lock('the machine moved during zeroing; stopped')
                    self.note = 'work zero set here on all axes'; return None
                time.sleep(0.05)
            return self.lock('work position did not read 0.000 after zeroing. Check the screen.')
        return self.run(go)


jog = Jog()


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

SAFETY = ('<p class="box warn"><b>This page never starts a job.</b> Copy each job to the '
          "controller's internal memory and run it from there. Start stays a physical button; keep a hand near the E-stop.</p>")


def page(title, body, logged_in=True):
    nav = ('<span><a href="/">Jobs</a> · <a href="/jog">Jog</a> <form method="post" action="/logout" style="display:inline"><button>Log out</button></form></span>' if logged_in else '')
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>{CSS}</style></head><body><main>'
            f'<nav><h1><a href="/" style="color:inherit;text-decoration:none">CNC</a></h1>{nav}</nav>{body}</main></body></html>')


LIVE = """<div class="box"><h2 style="margin-top:0"><span id="dot"></span>Machine position <small id="lstate" style="font-weight:400">connecting...</small></h2>
<div class="live"><b></b><b>X</b><b>Y</b><b>Z</b><b>A</b>
<b>Work</b><span class="big" id="w0">-</span><span class="big" id="w1">-</span><span class="big" id="w2">-</span><span class="big" id="w3">-</span>
<b>Machine</b><span id="m0">-</span><span id="m1">-</span><span id="m2">-</span><span id="m3">-</span>
<b>Sensor</b><span id="b0"></span><span id="b1"></span><span id="b2"></span><span id="b3"></span></div>
<p style="margin:8px 0 0;font-size:14px">Read from the controller about 10 times a second. Display only: it does not move the machine. Machine position is only meaningful after homing.</p></div>
<script>
(()=>{let busy=0;const $=i=>document.getElementById(i),f=v=>v==null?'-':v.toFixed(3);
async function poll(){if(busy||document.hidden)return;busy=1;try{const r=await fetch('/status.json',{cache:'no-store'});
const s=r.ok?await r.json():{error:r.status==401?'logged out':'page error '+r.status};let col='#b42318',txt;
const a=s.pos_age;if(s.mach&&a!=null&&a<0.6){col='#15803d';txt='live'}else if(s.mach&&a!=null&&a<3){col='#b45309';txt='delayed '+a.toFixed(1)+' s'}
else if(s.stopped_at)txt='helper stopped at machine '+s.stopped_at.slice(0,3).map(v=>v.toFixed(3)).join(' / ')+' (status '+s.stopped_status.join(',')+'): likely an E-stop or far-end trip; reboot the controller to restart it';
else txt=s.header?'helper stopped: '+s.header:(s.error||(a!=null?'no update for '+a.toFixed(0)+' s':'no data'));
$('dot').style.background=col;$('lstate').textContent=txt;
for(let i=0;i<4;i++){$('m'+i).textContent=f(s.mach&&s.mach[i]);$('w'+i).textContent=f(s.work&&s.work[i]);$('w'+i).style.opacity=col=='#15803d'?1:.45;const v=s.status&&s.status[i];$('b'+i).textContent=v==null?'':v&256?'FAR END':v&32?'minus end':v&16?'plus end':'clear'}
dispatchEvent(new CustomEvent('cncstatus',{detail:s}));const pv=document.querySelector('iframe');if(pv&&pv.contentWindow)pv.contentWindow.postMessage({work:col=='#b42318'?null:s.work},'*')}
catch(e){$('dot').style.background='#b42318';$('lstate').textContent='no connection to this page'}busy=0}
setInterval(poll,100);poll()})()</script>"""


JOG_CSS = """<style>.keys{display:grid;grid-template-columns:repeat(6,64px);gap:6px;margin:10px 0}
.kc{border:1px solid #9a958c;border-radius:8px;padding:6px 0;text-align:center;font:700 18px ui-monospace,monospace;background:#fff}
.kc small{display:block;font:12px system-ui,sans-serif;color:#5c6670}.kc.hit{background:#fde68a}.kc.off{opacity:.35}
.dist button{min-width:70px}.dist button.on{background:#b45309;color:#fff;border-color:#b45309}#jmsg{min-height:1.5em}
#pad{outline:none}#pad:focus-within{box-shadow:0 0 0 3px #b45309}
@media(prefers-color-scheme:dark){.kc{background:#24282c;border-color:#55595e}.kc small{color:#9aa5ae}.kc.hit{background:#78350f}}</style>"""


def jog_page():
    if not Jog.ENABLED:
        return page('Jog', LIVE + '<div class="box"><h2 style="margin-top:0">Jogging is off</h2><p>Turn it on only once hard limits work, soft limits are set, '
                    'and someone stays at the E-stop: add <code>CNC_WEB_JOG=1</code> to /etc/cnc-web/config on this server and restart cnc-web.</p></div>')
    d = ''.join(f'<button data-i="{i}">{v:g} mm <small>[{i + 1}]</small></button> ' for i, v in enumerate(Jog.DISTS))
    arm = ''.join(f'<button data-arm="{i}">{v:g}</button> ' for i, v in enumerate(Jog.DISTS))
    return page('Jog', JOG_CSS + LIVE + f"""
<div class="box warn" id="pad" tabindex="0"><h2 style="margin-top:0">Step jog</h2>
<div id="armbox"><p><b>Before you start, at the machine:</b> the status shows <b>READY</b> (not RESET), the mode is <b>STEP</b>, and you can reach the E-stop.
This page cannot reset, start, home, go to zero or switch the spindle.</p><p>Which jog distance does the controller show now? {arm}</p></div>
<div id="jogbox" hidden><p class="dist">Distance: {d}</p>
<div class="keys">
<div></div><div class="kc" data-k="w">W<small>Y+ back</small></div><div></div><div></div><div class="kc" data-k="r">R<small>Z up</small></div><div></div>
<div class="kc" data-k="a">A<small>X−</small></div><div class="kc" data-k="s">S<small>Y− front</small></div><div class="kc" data-k="d">D<small>X+</small></div><div></div><div class="kc" data-k="f">F<small>Z down</small></div><div></div></div>
<p style="font-size:14px">Tap a key for one step; hold it to keep stepping (each step is checked; at most 100 mm per hold). Letting go stops after the current step. Keys work while this box is highlighted; click it if not.
<b>Esc</b> ends the session. To stop a move: <b>E-stop or Reset on the machine.</b></p>
<button id="jstop">End jog session [Esc]</button></div>
<p id="jmsg"></p></div>
<div class="box"><h2 style="margin-top:0">Set work zero</h2><ol>
<li>Clamp the stock. Fit the tool.</li><li>Jog Z up well clear, then jog X and Y until the tool tip is over the corner the job calls zero (usually front left).</li>
<li>Put a sheet of paper on the stock at the corner. Jog Z down at 0.1, then 0.01, until the paper just drags under the tool.</li>
<li>Set zero here: all axes at once. (Per-axis zero comes later, once its key sequence is tested.)</li></ol>
<p><button id="zall">Set work zero here (X, Y, Z, A)</button> <span id="zmsg"></span></p>
<p style="font-size:14px">Paper adds about 0.1 mm. After zeroing, jog Z up before moving X or Y.</p></div>
<script>
(()=>{{const $=i=>document.getElementById(i);let st=null,pending=0;
const KEY={{w:['y',1],s:['y',-1],a:['x',-1],d:['x',1],r:['z',1],f:['z',-1]}};
function show(j){{if(!j)return;st=j;$('armbox').hidden=j.armed;$('jogbox').hidden=!j.armed;
document.querySelectorAll('[data-i]').forEach(b=>b.classList.toggle('on',+b.dataset.i===j.idx));
document.querySelectorAll('.kc').forEach(k=>k.classList.toggle('off',!j.armed||j.busy||pending));
const m=$('jmsg');if(j.locked){{m.className='bad';m.textContent='Locked: '+j.locked+' Start a new session to continue.'}}else{{m.className='';m.textContent=j.note||''}}}}
async function post(a,b){{pending=1;show(st);try{{const r=await fetch('/jog/'+a,{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(b||{{}})}});
const j=await r.json();show(j);if(j.error&&!j.locked){{$('jmsg').className='bad';$('jmsg').textContent=j.error}}return j}}catch(e){{$('jmsg').className='bad';$('jmsg').textContent='no answer from the page server'}}finally{{pending=0;show(st)}}}}
addEventListener('cncstatus',e=>{{if(!pending)show(e.detail.jog)}});
document.querySelectorAll('[data-arm]').forEach(b=>b.onclick=()=>post('arm',{{idx:+b.dataset.arm}}).then(()=>$('pad').focus()));
document.querySelectorAll('[data-i]').forEach(b=>b.onclick=()=>post('dist',{{idx:+b.dataset.i}}));
$('jstop').onclick=()=>post('stop');
$('zall').onclick=async()=>{{if(!confirm('Set work zero for X, Y, Z and A at the current position?'))return;const j=await post('zero-all');$('zmsg').textContent=j&&!j.error?'done: work reads 0.000':''}};
let held=null;const HOLD_MAX=100;
async function hold(k){{held=k;let moved=0;const c=document.querySelector('[data-k="'+k+'"]');c.classList.add('hit');
try{{while(held===k&&st&&st.armed&&!st.locked){{const j=await post('step',{{axis:KEY[k][0],dir:KEY[k][1]}});if(!j||j.error)break;
moved+=st.dist;if(moved>=HOLD_MAX-1e-9){{$('jmsg').className='';$('jmsg').textContent='Stopped after '+HOLD_MAX+' mm in one hold: let go and press again.';break}}}}}}
finally{{c.classList.remove('hit');if(held===k)held=null}}}}
const release=()=>{{held=null}};
$('pad').addEventListener('keydown',e=>{{if(e.ctrlKey||e.metaKey||e.altKey)return;const k=e.key.toLowerCase();
if(k==='escape'){{release();post('stop');return}}if(!st||!st.armed)return;
if(KEY[k]){{e.preventDefault();if(e.repeat||held||pending||st.busy)return;hold(k)}}
else if('1234'.includes(k)&&k.length===1&&+k<=st.dists.length){{e.preventDefault();if(!e.repeat&&!pending&&!held)post('dist',{{idx:+k-1}})}}}});
$('pad').addEventListener('keyup',e=>{{if(e.key.toLowerCase()===held)release()}});
$('pad').addEventListener('focusout',release);addEventListener('blur',release);document.addEventListener('visibilitychange',release);
}})()</script>""")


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
        if path == '/status.json': return self.send(200, json.dumps({**feed.status(), 'jog': jog.state()}), 'application/json')
        if path == '/jog': return self.send(200, jog_page())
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
        if path.path.startswith('/jog/'):
            try: q = json.loads(self.body(4096) or b'{}')
            except ValueError: q = {}
            act = path.path[5:]
            try:
                if act == 'arm': err = jog.arm(q.get('idx'))
                elif act == 'stop': jog.armed, jog.note, err = False, 'session stopped', None
                elif act == 'step' and q.get('axis') in ('x', 'y', 'z') and q.get('dir') in (1, -1): err = jog.step(q['axis'], q['dir'])
                elif act == 'dist' and isinstance(q.get('idx'), int): err = jog.set_dist(q['idx'])
                elif act == 'zero-all': err = jog.zero_all()
                else: return self.send(404, 'not found', 'text/plain')
            except RuntimeError as e: err = str(e)
            st = {**jog.state(), 'error': err}
            return self.send(200 if not err else 409, json.dumps(st), 'application/json')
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
