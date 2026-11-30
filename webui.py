"""AimTune web UI for the launcher (replaces the run.bat menu).

Every mouse action runs `aimtune.py <command>` as its own process, exactly like run.bat did,
so the fullscreen aim test and mousepad trace still open as their own windows.
Run standalone: `python webui.py` then open http://127.0.0.1:5000
"""
import json
import os
import subprocess
import sys
import threading
import time

from flask import Flask, jsonify, request

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # no console popups; game windows still show
PORT = int(os.environ.get("PORT", 5000))


# ---------- status (run in a child process so the server never holds the mouse open) ----------
def status_main():
    out = {}
    try:
        import aimtune
        from gamewatch import synapse_running
        from rawaccel_link import RawAccel
        from razer_dpi import find_basilisk
        s = aimtune.load()
        out["synapse"] = bool(synapse_running())
        r = s["rawaccel"]
        ra = {"linked": bool(r["dir"]), "enabled": bool(r["enabled"]), "dir": r["dir"]}
        if r["dir"]:
            try:
                ra["left"], ra["up"] = RawAccel(r["dir"]).get()
            except Exception as e:
                ra["error"] = str(e)
        out["rawaccel"] = ra
        m = find_basilisk()
        try:
            cache = s.setdefault("stage_support", {})
            if f"{m.pid:04x}" not in cache:  # same one-time test run.bat did ("hasstages")
                ok = False
                st = m.get_stages()
                if st:
                    try:
                        m.set_stages([tuple(x) for x in st[0]], st[1])
                        ok = m.get_stages() == st
                    except Exception:
                        ok = False
                cache[f"{m.pid:04x}"] = ok
                aimtune.save(s)
            x, y = m.get_dpi()
            out["mouse"] = {"name": m.name, "pid": f"0x{m.pid:04X}", "max_dpi": m.max_dpi,
                            "dpi": [x, y], "polling": m.get_polling(),
                            "stages": s.get("stage_support", {}).get(f"{m.pid:04x}")}
        finally:
            try:
                m.close()
            except Exception:
                pass
    except Exception as e:
        out["error"] = str(e)
    print(json.dumps(out))


# ---------- job runner: one aimtune.py command at a time, with live output and prompts ----------
class Job:
    def __init__(self, args, label):
        self.args, self.label = args, label
        self.out = ""
        self.started = time.time()
        self.code = None
        self.last_data = time.time()
        self.proc = subprocess.Popen([PY, "-u", "aimtune.py", *args], cwd=HERE, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=NO_WINDOW, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            chunk = self.proc.stdout.read1(4096)
            if not chunk:
                break
            self.out = (self.out + chunk.decode("utf-8", "replace").replace("\r\n", "\n"))[-60000:]
            self.last_data = time.time()
        self.code = self.proc.wait()
        self.out += f"\n[{'done' if self.code == 0 else f'exited with code {self.code}'}]\n"

    @property
    def running(self):
        return self.code is None

    def prompt(self):
        """The question the command is waiting on (a last line with no newline yet)."""
        if not self.running or time.time() - self.last_data < 0.3:
            return ""
        tail = self.out.rsplit("\n", 1)[-1]
        return tail if tail.strip() else ""

    def answer(self, text):
        self.proc.stdin.write((text + "\n").encode())
        self.proc.stdin.flush()
        self.out += text + "\n"

    def stop(self):
        if self.running:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/pid", str(self.proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW)
            else:
                self.proc.kill()


job = None
status_cache = {"data": None, "at": 0}
lock = threading.Lock()


def refresh_status():
    try:
        r = subprocess.run([PY, os.path.abspath(__file__), "--status"], cwd=HERE, capture_output=True,
                           timeout=15, creationflags=NO_WINDOW)
        data = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    except Exception as e:
        data = {"error": f"Couldn't read the mouse: {e}"}
    status_cache.update(data=data, at=time.time())
    return data


def state():
    import aimtune
    s = aimtune.load()
    eff = list(aimtune.effective(s)) if s["base"] else None
    return {"settings": s["settings"], "base": s["base"], "speed": s["speed"], "step": s["step"],
            "effective": eff, "rawaccel": s["rawaccel"], "has_original": bool(s["original"]),
            "original": s["original"], "sessions": s["sessions"][-30:][::-1]}


app = Flask(__name__)


@app.get("/")
def home():
    return PAGE


@app.get("/api/state")
def api_state():
    j = job
    busy = j is not None and j.running
    return jsonify(state=state(), status=status_cache["data"], busy=busy,
                   job=None if j is None else {"label": j.label, "out": j.out, "running": j.running,
                                               "code": j.code, "prompt": j.prompt()})


@app.post("/api/status")
def api_status():
    if job is not None and job.running:
        return jsonify(ok=False, message="Wait for the current task to finish.")
    return jsonify(ok=True, status=refresh_status())


ALLOWED = {"calibrate", "speed", "pad", "buttons", "selftest", "restore", "rawaccel", "polling", "set", "history",
           "detect", "hidinfo", "cm360"}


@app.post("/api/run")
def api_run():
    global job
    b = request.get_json(force=True)
    args = [str(a) for a in b.get("args", [])]
    if not args or args[0] not in ALLOWED:
        return jsonify(ok=False, message="Unknown command"), 400
    with lock:
        if job is not None and job.running:
            return jsonify(ok=False, message="Another task is still running. Stop it first.")
        job = Job(args, b.get("label") or " ".join(args))
    return jsonify(ok=True)


@app.post("/api/answer")
def api_answer():
    if job is None or not job.running:
        return jsonify(ok=False)
    job.answer(str(request.get_json(force=True).get("text", "")))
    return jsonify(ok=True)


@app.post("/api/stop")
def api_stop():
    j = job
    if j is None or not j.running:
        return jsonify(ok=True)
    j.stop()
    j.proc.wait(5)
    if j.args[0] == "buttons":  # the watcher normally saves on Ctrl+C; save its last speed on the mouse instead
        import aimtune
        s = aimtune.load()
        if s["base"]:
            x, y = aimtune.effective(s)
            subprocess.run([PY, "aimtune.py", "set", str(x), str(y)], cwd=HERE, capture_output=True,
                           timeout=20, creationflags=NO_WINDOW)
            j.out += f"\nStopped. {x} x {y} saved on the mouse.\n"
    return jsonify(ok=True)


@app.post("/api/setup")
def api_setup():
    """Same questions as `aimtune.py setup`, answered in a form."""
    import aimtune
    if job is not None and job.running:
        return jsonify(ok=False, message="Wait for the current task to finish.")
    b = request.get_json(force=True)
    dpi = (status_cache["data"] or {}).get("mouse", {}).get("dpi") or (refresh_status().get("mouse") or {}).get("dpi")
    if not dpi:
        return jsonify(ok=False, message="AimTune can't see your mouse, so it can't save your current DPI.")

    def num(k):
        try:
            v = float(b.get(k))
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None
    s = aimtune.load()
    st = s["settings"]
    st["hand"] = "left" if b.get("hand") == "left" else "right"
    st["pad_cm"] = num("pad_cm")
    if b.get("pad_h_cm") is not None:
        st["pad_h_cm"] = num("pad_h_cm")
    st["cm360"] = num("cm360")
    st["base_dpi"] = dpi[0]
    st["keep_ratio"] = bool(b.get("keep_ratio", True))
    aimtune.save(s)
    return jsonify(ok=True, message=f"Saved (measured at {dpi[0]} x {dpi[1]} DPI).")


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>AimTune</title><style>
:root{--bg:var(--lx-bg,#16161a);--panel:var(--lx-panel,#1f1f25);--line:var(--lx-line,#2c2c34);--text:var(--lx-text,#ececf1);
--muted:var(--lx-muted,#9a9aa6);--accent:var(--lx-accent,#d97757);--danger:var(--lx-danger,#e5534b);--ok:#3fb950;--warn:#d29922}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 var(--lx-font,system-ui,sans-serif)}
.wrap{max-width:1180px;margin:0 auto;padding:20px;display:grid;grid-template-columns:1fr 1fr;gap:14px}
header{grid-column:1/-1;display:flex;align-items:center;gap:12px}h1{font-size:20px;margin:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}.full{grid-column:1/-1}
h2{font-size:14px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
button{background:var(--line);color:var(--text);border:0;border-radius:8px;padding:7px 12px;cursor:pointer;font:inherit}
button:hover{filter:brightness(1.2)}button.primary{background:var(--accent);color:#fff}button.danger{background:var(--danger);color:#fff}
button:disabled{opacity:.45;cursor:default;filter:none}
input,select{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font:inherit}
input[type=number]{width:90px}label{color:var(--muted)}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
.big{font-size:28px;font-weight:700}.muted{color:var(--muted)}.pill{padding:2px 9px;border-radius:99px;font-size:12px;background:var(--line)}
.pill.ok{background:#1f3d2a;color:#7ee2a0}.pill.off{background:#3d1f1f;color:#f2a3a0}.pill.warn{background:#3d331f;color:#f0cf7a}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.stat{background:var(--bg);border-radius:10px;padding:10px}
.stat b{display:block;font-size:18px}pre{background:var(--bg);border-radius:10px;padding:12px;max-height:420px;overflow:auto;
white-space:pre-wrap;margin:8px 0 0;font:12.5px/1.45 ui-monospace,Consolas,monospace}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left}
th{color:var(--muted);font-weight:500}.prompt{background:var(--bg);border:1px solid var(--accent);border-radius:10px;padding:10px;margin-top:8px}
.hint{font-size:12.5px;color:var(--muted)}.err{color:var(--danger)}
</style></head><body><div class="wrap">
<header><h1>🎯 AimTune</h1><span id="mouseName" class="muted">Looking for your Basilisk…</span><span style="flex:1"></span>
<button onclick="refreshStatus()">Refresh</button></header>

<div class="card"><h2>Mouse</h2><div id="statusErr" class="err"></div>
<div class="stats"><div class="stat"><span class="muted">DPI (X × Y)</span><b id="dpi">–</b></div>
<div class="stat"><span class="muted">Polling</span><b id="poll">–</b></div>
<div class="stat"><span class="muted">Speed</span><b id="speedNow">–</b></div></div>
<div class="row" style="margin-top:10px"><span class="muted">Synapse</span><span id="syn" class="pill">–</span>
<span class="muted">Raw Accel</span><span id="ra" class="pill">–</span><span id="raVals" class="muted"></span>
<span style="flex:1"></span><button id="pollBtn" onclick="run(['polling','1000'],'Set polling 1000 Hz')">Set 1000 Hz</button></div>
<div id="synNote" class="hint"></div></div>

<div class="card"><h2>Calibrate</h2>
<p class="muted" style="margin:0 0 8px">About 4 minutes: flicks, then tracking a moving target. The test opens fullscreen; Esc ends it early.
The result is saved on the mouse so it works in every game.</p>
<div class="row"><label>Flicks</label><input id="trials" type="number" value="80" min="20" max="300">
<label>Tracking (s)</label><input id="track" type="number" value="30" min="0" max="120">
<span style="flex:1"></span><button class="primary" id="calBtn" onclick="calibrate()">Start aim test</button></div>
<div id="setupWarn" class="hint"></div></div>

<div class="card"><h2>Speed</h2>
<div class="row"><span class="big" id="speedBig">×1.000</span><span class="muted" id="speedEff"></span></div>
<div class="row"><button onclick="speed('-5%')">−5%</button><button onclick="speed('-1%')">−1%</button>
<button onclick="speed('1.0')">Reset ×1.0</button><button onclick="speed('+1%')">+1%</button><button onclick="speed('+5%')">+5%</button>
<input id="speedIn" placeholder="1.1, 90%, +5%" style="width:120px"><button onclick="speed(speedIn.value)">Set</button></div>
<div class="row"><label>Each DPI button press</label><input id="step" type="number" min="1" max="25" step="1">%<button onclick="setStep()">Save</button></div>
<div class="hint">Keeps your X:Y ratio. Your DPI up/down buttons step by this percentage around your calibrated DPI.</div>
<div class="row" id="watcherRow" style="display:none"><button onclick="run(['buttons'],'DPI button watcher')">Start DPI button watcher</button>
<span class="hint">Your mouse can't store DPI stages, so keep this running while you play.</span></div></div>

<div class="card"><h2>Setup</h2>
<div class="row"><label>Aim hand</label><select id="hand"><option value="right">Right</option><option value="left">Left</option></select>
<label><input type="checkbox" id="keep"> Keep my X:Y ratio fixed</label></div>
<div class="row"><label>Mousepad (cm)</label><input id="padw" type="number" step="0.1" placeholder="width"> ×
<input id="padh" type="number" step="0.1" placeholder="height"><button onclick="run(['pad'],'Trace mousepad')">Trace my pad</button></div>
<div class="row"><label>cm / 360°</label><input id="cm360" type="number" step="0.1" placeholder="in your main game" style="width:160px"></div>
<div class="hint">cm/360: in your main game put the crosshair on something, slide the mouse along a ruler and turn one full circle.
Measure at your current DPI; it makes the test feel like your games.</div>
<div class="row"><button class="primary" onclick="saveSetup()">Save setup</button><span id="setupMsg" class="muted"></span></div></div>

<div class="card full" id="jobCard" style="display:none"><div class="row"><h2 style="margin:0" id="jobTitle">Output</h2>
<span id="jobState" class="pill"></span><span style="flex:1"></span><button class="danger" id="stopBtn" onclick="post('/api/stop')">Stop</button>
<button onclick="jobCard.style.display='none';hideJob=true">Hide</button></div>
<div id="promptBox" class="prompt" style="display:none"><div id="promptText" style="margin-bottom:8px"></div>
<div class="row"><span id="yn"><button class="primary" onclick="answer('y')">Yes</button><button onclick="answer('n')">No</button></span>
<input id="ans" placeholder="Answer" onkeydown="if(event.key=='Enter')answer(ans.value)"><button onclick="answer(ans.value)">Send</button></div></div>
<pre id="out"></pre></div>

<div class="card"><h2>Raw Accel (optional)</h2>
<div class="hint" style="margin-bottom:6px">Adds separate left/right and up/down sensitivity. Applies in every game; anti-cheat risk is your call (see README).</div>
<div class="row"><input id="raDir" style="flex:1" placeholder="Raw Accel folder"><button onclick="run(['rawaccel','setup',raDir.value],'Link Raw Accel')">Link</button></div>
<div class="row"><button onclick="run(['rawaccel','on'],'Raw Accel on')">Turn on</button><button onclick="run(['rawaccel','off'],'Raw Accel off')">Turn off</button></div></div>

<div class="card"><h2>Tools</h2>
<div class="row"><button onclick="run(['selftest'],'Self-test')">Self-test</button><button onclick="run(['hidinfo'],'HID devices')">HID devices</button>
<button onclick="run(['detect'],'Detect')">Detect</button></div>
<div class="row"><label>Set DPI by hand</label><input id="sx" type="number" placeholder="X"><input id="sy" type="number" placeholder="Y">
<button onclick="sx.value&&run(['set',sx.value].concat(sy.value?[sy.value]:[]),'Set DPI')">Set</button></div>
<div class="row"><button class="danger" id="restoreBtn" onclick="restore()">Restore my settings from before AimTune</button></div>
<div class="hint" id="origNote"></div></div>

<div class="card full"><h2>History</h2><table><thead><tr><th>Date</th><th>DPI</th><th>Hit rate</th><th>Gains</th><th>Recommended</th></tr></thead>
<tbody id="hist"></tbody></table></div>
</div><script>
let S={},hideJob=false,lastLabel='',formLoaded=false;
const $=id=>document.getElementById(id);
async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})});return r.json()}
async function run(args,label){hideJob=false;const r=await post('/api/run',{args,label});if(!r.ok)alert(r.message);tick()}
function speed(v){v=(v||'').trim();if(v)run(['speed',v],'Speed '+v)}
function setStep(){run(['speed',String(S.state.speed),'--step',$('step').value],'DPI button step '+$('step').value+'%')}
function calibrate(){if(!S.state.settings.hand){alert('Fill in Setup first (hand, mousepad, cm/360) and save it.');return}
 run(['calibrate','--trials',$('trials').value,'--track',$('track').value],'Calibration')}
function restore(){if(confirm('Put your DPI (and Raw Accel) back to how they were before AimTune?'))run(['restore'],'Restore')}
async function answer(t){await post('/api/answer',{text:t});$('ans').value='';tick()}
async function saveSetup(){const r=await post('/api/setup',{hand:$('hand').value,keep_ratio:$('keep').checked,pad_cm:$('padw').value||null,
 pad_h_cm:$('padh').value||null,cm360:$('cm360').value||null});$('setupMsg').textContent=r.message||'';$('setupMsg').className=r.ok?'muted':'err';tick()}
async function refreshStatus(){const r=await post('/api/status');if(!r.ok)alert(r.message);tick()}
function fmt(x,d=3){return x==null?'–':Number(x).toFixed(d)}
function render(){const st=S.state,ms=S.status||{},m=ms.mouse;
 $('statusErr').textContent=ms.error||'';$('mouseName').textContent=m?`${m.name} · ${m.pid} · max ${m.max_dpi} DPI`:(S.status?'Mouse not found':'Looking for your Basilisk…');
 $('dpi').textContent=m?`${m.dpi[0]} × ${m.dpi[1]}`:'–';$('poll').textContent=m&&m.polling?m.polling+' Hz':'–';
 $('pollBtn').style.display=m&&m.polling&&m.polling<1000?'':'none';
 $('syn').textContent=ms.synapse?'running':'not running';$('syn').className='pill '+(ms.synapse?'warn':'');
 $('synNote').textContent=ms.synapse&&st.effective?`Synapse may put its own DPI back on restart: set X=${st.effective[0]}, Y=${st.effective[1]} in Synapse > Performance > Enable X-Y Sensitivity.`:'';
 const ra=ms.rawaccel||{};$('ra').textContent=!ra.linked?'not linked':ra.enabled?'on':'linked, off';$('ra').className='pill '+(ra.enabled?'ok':ra.linked?'off':'');
 $('raVals').textContent=ra.error?ra.error:ra.left!=null?`left ×${fmt(ra.left)}  up ×${fmt(ra.up)}`:'';
 $('speedNow').textContent='×'+fmt(st.speed);$('speedBig').textContent='×'+fmt(st.speed);
 $('speedEff').textContent=st.base?`calibrated ${Math.round(st.base[0])} × ${Math.round(st.base[1])} → ${st.effective[0]} × ${st.effective[1]} DPI`:'Not calibrated yet: speed scales your current DPI.';
 $('watcherRow').style.display=m&&m.stages===false?'':'none';
 $('setupWarn').textContent=st.settings.hand?(st.settings.cm360?'':'No cm/360 saved: the test uses a default speed that may not feel like your games.'):'Fill in Setup first.';
 $('origNote').textContent=st.original?`Before AimTune: ${st.original.dpi[0]} × ${st.original.dpi[1]} DPI`+(st.original.ra?`, Raw Accel left ×${st.original.ra[0]} up ×${st.original.ra[1]}`:''):'AimTune hasn\'t changed anything yet.';
 $('restoreBtn').disabled=!st.has_original;
 if(!formLoaded){const s=st.settings;$('hand').value=s.hand||'right';$('keep').checked=s.keep_ratio!==false;$('padw').value=s.pad_cm??'';
  $('padh').value=s.pad_h_cm??'';$('cm360').value=s.cm360??'';$('step').value=Math.round(st.step*100);$('raDir').value=st.rawaccel.dir||'';formLoaded=true}
 $('hist').innerHTML=st.sessions.length?st.sessions.map(x=>`<tr><td>${x.date.replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d).*/,'$1-$2-$3 $4:$5')}</td><td>${x.dpi[0]}×${x.dpi[1]}</td>
  <td>${Math.round(x.hit_rate*100)}%</td><td>${Object.entries(x.gain).filter(e=>e[1]).map(e=>e[0]+' '+e[1].toFixed(2)).join(' · ')}</td>
  <td>${x.recommend[0]}×${x.recommend[1]}${x.recommend_ra?` + RA ${x.recommend_ra[0].toFixed(2)}/${x.recommend_ra[1].toFixed(2)}`:''}</td></tr>`).join(''):'<tr><td colspan=5 class="muted">No calibrations yet.</td></tr>';
 document.querySelectorAll('button').forEach(b=>{if(!['stopBtn'].includes(b.id)&&!b.closest('#jobCard'))b.disabled=S.busy&&!b.closest('.prompt')});
 if(!S.busy)$('restoreBtn').disabled=!st.has_original;
 const j=S.job;if(j){if(j.label!==lastLabel){lastLabel=j.label;hideJob=false}
  if(!hideJob)$('jobCard').style.display='';$('jobTitle').textContent=j.label;$('jobState').textContent=j.running?'running':(j.code===0?'done':'failed');
  $('jobState').className='pill '+(j.running?'warn':j.code===0?'ok':'off');$('stopBtn').style.display=j.running?'':'none';
  const o=$('out'),atEnd=o.scrollTop+o.clientHeight>=o.scrollHeight-20;if(o.textContent!==j.out){o.textContent=j.out;if(atEnd)o.scrollTop=o.scrollHeight}
  $('promptBox').style.display=j.prompt?'':'none';$('promptText').textContent=j.prompt;$('yn').style.display=/\[[yY]\/[nN]\]/.test(j.prompt)?'':'none'}}
let wasBusy=false;
async function tick(){try{S=await (await fetch('/api/state')).json();render();
 if(wasBusy&&!S.busy){formLoaded=false;post('/api/status').then(tick)}wasBusy=S.busy}catch(e){}}
tick();post('/api/status').then(tick);setInterval(tick,700);
</script></body></html>"""


if __name__ == "__main__":
    if "--status" in sys.argv:
        status_main()
    else:
        app.run(host="127.0.0.1", port=PORT, threaded=True)
