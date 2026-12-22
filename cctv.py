"""V380 CCTV Wall -- Windows, Python 3.10+, VLC 3.x (matching bitness)."""
from __future__ import annotations
import re, base64, ctypes as C, ctypes.wintypes as W, ipaddress, json, math, os
from pathlib import Path
from collections import deque
import queue, socket, subprocess, sys, threading, time, urllib.parse, urllib.request, urllib.error
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP = "V380 CCTV Wall"
VERSION = "1.3.0"
BASE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "V380CCTV"
CONFIG = BASE / "settings.json"
BG, PANEL, TILE, BORDER = "#101419", "#1a2028", "#090d11", "#323d49"
FG, MUTED, ACCENT, GOOD, WARN = "#e9eef4", "#a2afbf", "#308779", "#61c9a7", "#e5b475"
HOTKEY = "F9"
SIREN_SECONDS = 5
SIREN_ON = f"siren/on?seconds={SIREN_SECONDS}"
SIREN_OFF = "siren/off"
STOP_EVENT = "Local\\V380CCTVWallStop"

def connection_source(cam):
    # Settings written by older versions had no source field.
    return str(cam.get("source","lan")).strip().lower()

def blank(i):
    return dict(name=f"Camera {i}", id="", source="lan", ip="", username="admin", password="")

def fresh():
    return dict(decoder="", vlc="", startup=True, cameras=[blank(i) for i in range(1, 5)])

def configured(cam):
    source=connection_source(cam)
    return bool(cam.get("id") and cam.get("username") and
                (source=="cloud" or (source=="lan" and cam.get("ip"))))

def validate(cam):
    source=connection_source(cam)
    cam = {k:str(cam.get(k,"")).strip() if k != "password" else str(cam.get(k,""))
           for k in ("name","id","ip","username","password")}
    cam["source"]=source
    if not cam["name"]: raise ValueError("A camera name is required.")
    if source not in ("lan","cloud"): raise ValueError(f"{cam['name']}: choose LAN or Cloud.")
    # A remembered LAN IP is ignored in cloud mode, including on an unused slot.
    if not cam["id"] and not cam["password"] and (source=="cloud" or not cam["ip"]): return cam
    if not re.fullmatch(r"[0-9]+",cam["id"]) or not 0<int(cam["id"])<=2147483647:
        raise ValueError(f"{cam['name']}: enter its valid numeric Device ID.")
    if source=="lan":
        try: ipaddress.IPv4Address(cam["ip"])
        except ValueError: raise ValueError(f"{cam['name']}: enter its local IPv4 address.") from None
    if not cam["username"]: raise ValueError(f"{cam['name']}: enter the device username.")
    if not cam["password"]: raise ValueError(f"{cam['name']}: enter the device password.")
    return cam

def validate_cameras(cameras):
    cams=[validate(c) for c in cameras]
    ids=[int(c["id"]) for c in cams if configured(c)]
    if len(ids)!=len(set(ids)):
        raise ValueError("Each configured camera must have a different Device ID.")
    ips=[c["ip"] for c in cams if configured(c) and connection_source(c)=="lan"]
    if len(ips)!=len(set(ips)):
        raise ValueError("Each LAN camera must have a different local IP address.")
    return cams

def command(exe, cam, rtsp, http):
    source=connection_source(cam)
    if source not in ("lan","cloud"):raise ValueError("Choose LAN or Cloud.")
    args=[str(exe),"--id",cam["id"],"--username",cam["username"],"--password",cam["password"]]
    if source=="lan":args+=["--ip",cam["ip"],"--port","8800"]
    # Cloud relay discovery belongs to the upstream decoder; no IP supplied.
    return args+["--source",source,"--output","rtsp","--rtsp-port",str(rtsp),
                 "--http-port",str(http),"--enable-api","--secure"]

def connection_waits(cam):
    # Relay lookup and remote camera login can take longer than a local connection.
    return (40,75,45) if connection_source(cam)=="cloud" else (15,30,30)

def stream_uri(cam, port):
    user = urllib.parse.quote(cam["username"], safe="")
    pwd = urllib.parse.quote(cam["password"], safe="")
    return f"rtsp://{user}:{pwd}@127.0.0.1:{port}/live"

def layout(n):
    cols = max(1, math.ceil(math.sqrt(n)))
    return cols, max(1, math.ceil(n / cols))

class DATA_BLOB(C.Structure):
    _fields_ = [("cbData", W.DWORD), ("pbData", C.POINTER(C.c_ubyte))]

def crypt(value: bytes, decrypt=False):
    # DPAPI: current Windows user, no plaintext password on disk.
    src = (C.c_ubyte * max(1,len(value)))()
    if value: C.memmove(src, value, len(value))
    inp = DATA_BLOB(len(value), C.cast(src, C.POINTER(C.c_ubyte)))
    out = DATA_BLOB()
    api = C.windll.crypt32
    if decrypt:
        ok = api.CryptUnprotectData(C.byref(inp),None,None,None,None,1,C.byref(out))
    else:
        ok = api.CryptProtectData(C.byref(inp),None,None,None,None,1,C.byref(out))
    if not ok: raise OSError("Windows credential protection failed.")
    try: return C.string_at(out.pbData, out.cbData)
    finally:
        C.windll.kernel32.LocalFree.argtypes = [C.c_void_p]
        C.windll.kernel32.LocalFree(C.cast(out.pbData,C.c_void_p))

def load_config():
    if not CONFIG.exists(): return fresh()
    data=json.loads(CONFIG.read_text(encoding="utf-8"))
    for cam in data["cameras"]:
        cam.setdefault("source","lan")
        blob=cam.pop("password_dpapi","")
        cam["password"]=crypt(base64.b64decode(blob),True).decode("utf-8") if blob else ""
    return data

def save_config(data):
    result = {k:v for k,v in data.items() if k!="cameras"}
    result["cameras"]=[]
    for c in data["cameras"]:
        item = {k:v for k,v in c.items() if k!="password"}
        item["password_dpapi"]=base64.b64encode(crypt(c["password"].encode())).decode() if c["password"] else ""
        result["cameras"].append(item)
    BASE.mkdir(parents=True,exist_ok=True)
    tmp=CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(result,indent=2),encoding="utf-8")
    os.replace(tmp,CONFIG)

def set_startup(on):
    import winreg
    keypath=r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,keypath,0,winreg.KEY_SET_VALUE) as key:
        if on:
            exe = Path(sys.executable)
            w = exe.with_name("pythonw.exe")
            if w.exists(): exe=w
            cmd = subprocess.list2cmdline([str(exe),str(Path(__file__).resolve())])
            winreg.SetValueEx(key,"V380CCTVWall",0,winreg.REG_SZ,cmd)
        else:
            try: winreg.DeleteValue(key,"V380CCTVWall")
            except FileNotFoundError: pass

def candidates():
    bases = [os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)"),os.environ.get("LOCALAPPDATA")]
    return [Path(p)/"VideoLAN"/"VLC"/"libvlc.dll" for p in bases if p]

def find_decoder():
    for base in (Path(__file__).parent,Path.home()/"Downloads"):
        if (base/"V380Decoder.exe").is_file(): return str(base/"V380Decoder.exe")
        for path in base.glob("V380Decoder*/V380Decoder.exe"):
            if path.is_file(): return str(path)
    return ""

class VLC:
    def __init__(self, folder=""):
        paths = [Path(folder)/"libvlc.dll"] if folder else candidates()
        errors=[]
        for path in paths:
            if not path.is_file(): continue
            try:
                self.dll_dir=os.add_dll_directory(str(path.parent))
                self.lib=C.CDLL(str(path))
                self.folder=str(path.parent)
                break
            except OSError as e: errors.append(str(e))
        else: raise RuntimeError("Install VLC 3.x 64-bit (match Python architecture), or select its installation directory.")
        os.environ["VLC_PLUGIN_PATH"]=str(Path(self.folder)/"plugins")
        P=C.c_void_p; I=C.c_int; S=C.c_char_p
        funcs = {
            "libvlc_new":(P,[I,C.POINTER(S)]),"libvlc_release":(None,[P]),
            "libvlc_media_new_location":(P,[P,S]),"libvlc_media_release":(None,[P]),
            "libvlc_media_add_option":(None,[P,S]),
            "libvlc_media_player_new_from_media":(P,[P]),"libvlc_media_player_release":(None,[P]),
            "libvlc_media_player_set_hwnd":(None,[P,P]),"libvlc_media_player_play":(I,[P]),
            "libvlc_media_player_stop":(None,[P]),"libvlc_media_player_get_state":(I,[P]),
            "libvlc_audio_set_mute":(None,[P,I]),"libvlc_audio_set_volume":(I,[P,I]),
            "libvlc_video_set_mouse_input":(None,[P,C.c_uint]),"libvlc_video_set_key_input":(None,[P,C.c_uint]),
            "libvlc_media_get_stats":(C.c_int,[P,C.c_void_p]),
        }
        for name,(ret,args) in funcs.items():
            f=getattr(self.lib,name); f.restype=ret; f.argtypes=args
        opts=[b"--no-video-title-show",b"--no-osd",b"--quiet",b"--network-caching=500",b"--rtsp-tcp"]
        self.instance=self.lib.libvlc_new(len(opts),(S*len(opts))(*opts))
        if not self.instance: raise RuntimeError("VLC could not initialize its media backend.")
    def make_player(self, hwnd, cam, port):
        m=self.lib.libvlc_media_new_location(self.instance,stream_uri(cam,port).encode())
        if not m: raise RuntimeError("Could not create VLC media.")
        for option in (":rtsp-tcp",":network-caching=500",":rtsp-user="+cam["username"],":rtsp-pwd="+cam["password"]):
            self.lib.libvlc_media_add_option(m,option.encode())
        p=self.lib.libvlc_media_player_new_from_media(m)
        if not p:
            self.lib.libvlc_media_release(m)
            raise RuntimeError("Could not create VLC player.")
        self.lib.libvlc_media_player_set_hwnd(p,hwnd)
        self.lib.libvlc_video_set_mouse_input(p,0)
        self.lib.libvlc_video_set_key_input(p,0)
        self.lib.libvlc_audio_set_mute(p,1)
        if self.lib.libvlc_media_player_play(p)<0:
            self.lib.libvlc_media_player_release(p); self.lib.libvlc_media_release(m)
            raise RuntimeError("VLC rejected playback.")
        return p,m
    def close_player(self,p,m):
        if p:
            self.lib.libvlc_media_player_stop(p); self.lib.libvlc_media_player_release(p)
        if m: self.lib.libvlc_media_release(m)
    def shutdown(self):
        self.lib.libvlc_release(self.instance)
        self.dll_dir.close()

class VLCStats(C.Structure):
    # VLC 3 libvlc_media_stats_t. Defined in libvlc_media.h.
    _fields_ = [(n,t) for n,t in [
      ("read_bytes",C.c_int),("input_bitrate",C.c_float),("demux_read_bytes",C.c_int),
      ("demux_bitrate",C.c_float),("demux_corrupted",C.c_int),("demux_discontinuity",C.c_int),
      ("decoded_video",C.c_int),("decoded_audio",C.c_int),("displayed_pictures",C.c_int),
      ("lost_pictures",C.c_int),("played_abuffers",C.c_int),("lost_abuffers",C.c_int),
      ("sent_packets",C.c_int),("sent_bytes",C.c_int),("send_bitrate",C.c_float)]]

def available_ports(n):
    sockets=[]
    try:
        for _ in range(n):
            s=socket.socket(); s.bind(("127.0.0.1",0)); sockets.append(s)
        return [s.getsockname()[1] for s in sockets]
    finally:
        for s in sockets:s.close()

def listening(port):
    try:
        with socket.create_connection(("127.0.0.1",port),timeout=.12): return True
    except OSError:return False

def control_label(action):
    if action==SIREN_ON:return f"Siren {SIREN_SECONDS}s"
    if action==SIREN_OFF:return "Siren stop"
    return action.replace("/"," ").title()

def control_error(action, code):
    label=control_label(action)
    if code in (404,405,501) and action.startswith("siren/"):
        return f"{label}: decoder has no siren API (HTTP {code})"
    if code==503:
        return f"{label}: stream unavailable (HTTP 503)"
    if code in (401,403):
        return f"{label}: API authentication rejected (HTTP {code})"
    return f"{label}: HTTP {code}"

def bounded_volume(value):
    return max(0,min(100,int(float(value))))

def api_post(port, cam, action):
    auth=base64.b64encode((cam["username"]+":"+cam["password"]).encode()).decode()
    req=urllib.request.Request(f"http://127.0.0.1:{port}/api/{action}",data=b"",method="POST",
                               headers={"Authorization":"Basic "+auth})
    # Do not use proxy configuration for loopback requests.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=5) as response:
        body=response.read(4096).decode("utf-8","replace").strip()
        try: payload=json.loads(body)
        except ValueError: payload=None
        if isinstance(payload,dict):
            if (payload.get("success") is False or payload.get("ok") is False or
                payload.get("error") or str(payload.get("status","")).lower() in ("error","failed","failure")):
                raise RuntimeError(str(payload.get("error") or payload.get("message") or "Decoder rejected command"))
        if not 200 <= response.status < 300:raise RuntimeError(f"HTTP {response.status}")
        return True

def sanitize_decoder_line(line, cam):
    """Keep useful decoder errors without exposing credentials or connection URLs."""
    line = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(line)).strip()
    if not line: return ""
    # Connection URLs can contain unescaped @ and other punctuation in passwords.
    # Suppress the entire line rather than trying to parse those URLs.
    if "://" in line or re.search(r"\bauthorization\s*:", line, re.I):
        return "[Connection information omitted]"
    values = set()
    for key in ("password", "username", "id", "ip"):
        value = str(cam.get(key, ""))
        if value:
            values.update((value, urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value)))
    values.add(base64.b64encode((cam.get("username","")+":"+cam.get("password","")).encode()).decode())
    for value in sorted(values, key=len, reverse=True):
        if value: line = line.replace(value, "[redacted]")
    # Login tickets and token/key values are sensitive even if not in settings.
    line = re.sub(r"(?i)\b(ticket|token|password|passwd|pwd|secret|sessionkey|authkey|key)\s*[:=]\s*[^\s,;]+",
                  r"\1=[redacted]", line)
    return line[:600]

class CameraRunner:
    def __init__(self, owner, cam, i, parent):
        self.owner=owner; self.cam=cam; self.index=i; self.proc=None; self.p=None; self.media=None
        self.rtsp=0; self.http=0; self.since=0; self.next_attempt=time.monotonic()+i*1.2; self.failures=0
        self.cleanup=None; self.player_cleanup=None; self.vlc=owner.vlc
        self.decoder_started=0;self.stream_ready_at=0;self.next_playback=0;self.playback_failures=0
        self.last_decoded=None; self.last_frame=0; self.live_since=None; self.state="Not configured"
        self.logs=deque(maxlen=100);self.log_lock=threading.Lock()
        self.control_queue=queue.Queue(maxsize=3);self.control_worker=None;self.control_closed=False
        self.box=tk.Frame(parent,bg=BORDER,highlightthickness=1,highlightbackground=BORDER)
        self.bar=tk.Frame(self.box,bg=PANEL); self.bar.pack(side="top",fill="x")
        source_suffix=" · Cloud" if connection_source(cam)=="cloud" else ""
        self.name=tk.Label(self.bar,text=f"{i+1:02d}   {cam['name']}{source_suffix}",bg=PANEL,fg=FG,font=("Segoe UI",11,"bold"),anchor="w")
        self.name.pack(side="left",padx=10,pady=7)
        self.label=tk.Label(self.bar,text=self.state,bg=PANEL,fg=MUTED,font=("Segoe UI",9))
        self.label.pack(side="right",padx=10)
        self.video=tk.Frame(self.box,bg=TILE); self.video.pack(fill="both",expand=True)
        self.placeholder=tk.Label(self.video,text="Configure this camera",bg=TILE,fg=MUTED,font=("Segoe UI",13))
        self.placeholder.place(relx=.5,rely=.5,anchor="center")
        for widget in (self.name,self.bar,self.label,self.placeholder):
            widget.bind("<Button-1>",lambda e:owner.select(i))
            widget.bind("<Double-Button-1>",lambda e:owner.show_single(i))
        self.enabled=configured(cam)
    def log(self, text):
        clean=sanitize_decoder_line(text,self.cam)
        if clean:
            with self.log_lock:self.logs.append(time.strftime("%H:%M:%S")+"  "+clean)
    def read_output(self,proc):
        try:
            for line in proc.stdout:
                # The RTSP listener starts before camera authentication and before
                # the first video data. Do not confuse a listening port with a live stream.
                if proc is self.proc and "[RECV]" in line and "mode=" in line:
                    self.stream_ready_at=time.monotonic()
                self.log(line)
        except (OSError,ValueError):pass
        finally:
            if proc.stdout:proc.stdout.close()
    def diagnostics(self):
        with self.log_lock: return "\n".join(self.logs) or "No decoder logs yet."
    def status(self,s):
        if self.state==s:return
        self.log(s)
        self.state=s
        self.label.configure(text=s,fg=GOOD if s=="Live" else WARN if "retry" in s.lower() or "offline" in s.lower() else MUTED)
        if not self.p:
            self.placeholder.configure(text=s)
            self.placeholder.place(relx=.5,rely=.5,anchor="center")
    def stop(self):
        # Detach handles before starting teardown, so UI actions never use released players.
        proc,p,m,vlc=self.proc,self.p,self.media,self.vlc
        self.proc=self.p=self.media=None
        if not (proc or p or m):return
        def cleanup():
            try:
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired) as exc:self.log("Shutdown: "+str(exc))
            finally:
                if vlc and (p or m):vlc.close_player(p,m)
        self.cleanup=threading.Thread(target=cleanup,daemon=True);self.cleanup.start()
    def stopping(self):
        return any(t is not None and t.is_alive() for t in
                   (self.cleanup,getattr(self,"player_cleanup",None)))
    def playback_ready(self, now):
        if self.stream_ready_at:
            # Let the decoder receive a keyframe and publish valid RTSP metadata.
            return now>=self.stream_ready_at+2
        # Older builds may not emit the marker; do not wait indefinitely.
        return now-self.decoder_started>=connection_waits(self.cam)[0]
    def control_ready(self):
        return self.state=="Live" or bool(getattr(self,"stream_ready_at",0))
    def retry_player(self, reason, now):
        self.log(reason)
        self.playback_failures+=1;self.live_since=None
        if self.playback_failures>=4:
            self.retry("Repeated playback failures; reconnecting decoder");return
        # A video client can fail while the camera session is still connected.
        # Keep the decoder, ports, authentication and API alive between attempts.
        p,m,vlc=self.p,self.media,self.vlc
        self.p=self.media=None
        if p or m:
            self.player_cleanup=threading.Thread(target=vlc.close_player,args=(p,m),daemon=True)
            self.player_cleanup.start()
        self.last_decoded=None;self.last_frame=now
        delay=min(8,2**self.playback_failures)
        self.next_playback=now+delay
        self.status(f"Video retry {delay}s (decoder kept)")
    def retry(self, reason):
        self.log(reason)
        self.stop(); self.failures=min(self.failures+1,6);self.live_since=None
        self.stream_ready_at=0;self.playback_failures=0
        delay=min(30,2**self.failures)
        self.next_attempt=time.monotonic()+delay
        self.status(reason+f" / retry {delay}s")
    def tick(self, now):
        if not self.enabled or self.stopping():return
        if not self.owner.ready:
            self.status("Setup required"); return
        if not self.proc:
            if now<self.next_attempt:return
            try:
                self.rtsp,self.http=available_ports(2)
                self.decoder_started=now;self.stream_ready_at=0;self.next_playback=now;self.playback_failures=0
                self.proc=subprocess.Popen(command(self.owner.data["decoder"],self.cam,self.rtsp,self.http),
                    cwd=str(Path(self.owner.data["decoder"]).parent),stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",
                    creationflags=subprocess.CREATE_NO_WINDOW)
                threading.Thread(target=self.read_output,args=(self.proc,),daemon=True).start()
                self.since=now; self.last_decoded=None; self.last_frame=now;self.live_since=None
                self.status("Connecting via cloud" if connection_source(self.cam)=="cloud" else "Connecting")
            except Exception as exc:
                self.log(type(exc).__name__+": "+str(exc));self.retry("Could not start decoder")
            return
        if self.proc.poll() is not None:
            code=self.proc.returncode
            self.retry(f"Disconnected (decoder {code})" if code==0 else f"Decoder exited ({code})"); return
        if not self.p:
            if now<self.next_playback:return
            if not self.playback_ready(now):
                self.status("Waiting for cloud stream" if connection_source(self.cam)=="cloud" else "Waiting for camera stream");return
            if listening(self.rtsp):
                try:
                    self.placeholder.place_forget()
                    self.p,self.media=self.owner.vlc.make_player(self.video.winfo_id(),self.cam,self.rtsp)
                    self.since=now; self.last_frame=now
                    self.status("Buffering"); self.owner.sync_audio()
                except Exception as exc:
                    self.log(type(exc).__name__+": "+str(exc));self.retry_player("Playback error",now)
            elif now-self.decoder_started>connection_waits(self.cam)[1]:
                self.retry("Cloud connection unavailable" if connection_source(self.cam)=="cloud" else "Camera offline")
            return
        state=self.owner.vlc.lib.libvlc_media_player_get_state(self.p)
        if state==3:
            self.since=now
            stats=VLCStats()
            have_stats=self.owner.vlc.lib.libvlc_media_get_stats(self.media,C.byref(stats))
            if have_stats and stats.decoded_video>0 and stats.decoded_video!=self.last_decoded:
                self.last_decoded=stats.decoded_video; self.last_frame=now
                if self.live_since is None:self.live_since=now
            # Some libVLC builds do not report statistics. Fall back to Playing
            # rather than treating every such stream as stalled.
            if not have_stats:
                self.last_frame=now
                if self.live_since is None:self.live_since=now
            if now-self.last_frame>connection_waits(self.cam)[2]:
                self.retry_player("Stream stalled",now);return
            self.status("Live" if self.last_decoded or not have_stats else "Buffering")
            if self.live_since is not None and now-self.live_since>=30 and now-self.last_frame<10:
                self.failures=0;self.playback_failures=0
        elif state in (5,6,7) or now-self.since>connection_waits(self.cam)[2]:
            self.retry_player(f"VLC playback unavailable (state {state})",now)
        else:
            self.live_since=None;self.status("Buffering")
    def enqueue_control(self, action, generation, seq):
        if self.control_closed:return False
        if action==SIREN_OFF:
            # Stop has priority over commands waiting to be sent. An already
            # active request completes first so a late On can't undo Stop.
            while True:
                try:self.control_queue.get_nowait()
                except queue.Empty:break
        try:self.control_queue.put_nowait((action,generation,seq,self.proc,self.http))
        except queue.Full:return False
        if self.control_worker is None:
            self.control_worker=threading.Thread(target=self._run_controls,daemon=True)
            self.control_worker.start()
        return True
    def close_controls(self):
        self.control_closed=True
        while True:
            try:self.control_queue.get_nowait()
            except queue.Empty:break
        self.control_queue.put_nowait(None)
    def _run_controls(self):
        while True:
            item=self.control_queue.get()
            if item is None:return
            action,gen,seq,proc,port=item
            label=control_label(action);ok=False
            if (self.control_closed or self.owner.closing or self.owner.applying or
                self.owner.generation!=gen or proc is None or
                proc is not self.proc or port!=self.http or proc.poll() is not None or
                (not self.control_ready() and action!=SIREN_OFF)):
                result=f"{label}: connection changed; retry"
            else:
                try:
                    api_post(port,self.cam,action)
                    # The decoder may acknowledge HTTP even if a camera ignores
                    # the hardware command. Do not label its physical state.
                    result=f"{label}: sent; verify on camera";ok=True
                except urllib.error.HTTPError as e:
                    result=control_error(action,e.code)
                except Exception as e:
                    result=f"{label}: "+(sanitize_decoder_line(str(e),self.cam) or type(e).__name__)
            self.log("Control: "+result)
            self.owner.events.put(("control",(gen,self.index,seq,result,ok)))
    def set_audio(self,on,volume=65):
        if self.p:
            if on:
                self.vlc.lib.libvlc_audio_set_volume(self.p,bounded_volume(volume))
            self.vlc.lib.libvlc_audio_set_mute(self.p,0 if on else 1)

class Hotkey(threading.Thread):
    def __init__(self, events):
        super().__init__(daemon=True); self.events=events; self.tid=0
    def run(self):
        u=C.windll.user32; k=C.windll.kernel32
        self.tid=k.GetCurrentThreadId(); msg=W.MSG()
        # Create the message queue before registering the thread hotkey.
        u.PeekMessageW(C.byref(msg),None,0,0,0)
        if not u.RegisterHotKey(None,1,0x4000,0x78):
            self.events.put(("hotkey",False));return
        self.events.put(("hotkey",True))
        try:
            while u.GetMessageW(C.byref(msg),None,0,0)>0:
                if msg.message==0x0312:self.events.put(("toggle",None))
        finally:u.UnregisterHotKey(None,1)
    def close(self):
        if self.tid:C.windll.user32.PostThreadMessageW(self.tid,0x12,0,0)

class App:
    def __init__(self,root,stop_event=None):
        self.stop_event=stop_event; self.applying=False; self.control_seq=0
        self.root=root; self.events=queue.Queue(); self.hidden=False; self.hotkey_ok=False
        self.selected=0; self.single=False; self.audio=False; self.volume=65; self.runners=[]; self.vlc=None
        self.dialog=None; self.ready=False; self.generation=0; self.closing=False
        self.root.title(APP); self.root.configure(bg=BG); self.root.protocol("WM_DELETE_WINDOW",self.quit)
        self.root.geometry("1100x700"); self.root.attributes("-fullscreen",True)
        self.root.bind("<Escape>",lambda e:self.toggle() if not self.dialog else None)
        self.root.bind("<F9>",lambda e:self.toggle() if not self.hotkey_ok and not self.dialog else None)
        self.root.bind("<F11>",lambda e:self.toggle_single() if not self.dialog else None)
        for n in range(1,10):
            self.root.bind(str(n),lambda e,n=n:self.select(n-1) if not self.dialog else None)
        try:self.data=load_config()
        except Exception:
            self.data=fresh()
            messagebox.showwarning(APP,"Saved settings could not be read. Existing file is preserved until you explicitly save new settings.")
        if not self.data.get("decoder"): self.data["decoder"]=find_decoder()
        self.build()
        self.hotkey=Hotkey(self.events); self.hotkey.start()
        self.apply(self.data)
        self.root.after(250,self.poll)
        self.root.after(600,self.tick)
        if not any(configured(c) for c in self.data["cameras"]) or not self.ready:
            self.root.after(500,self.settings)
    def button(self, parent, text, fn, **kw):
        opts=dict(text=text,command=fn,bg="#303a46",fg=FG,activebackground=ACCENT,activeforeground=FG,
                  font=("Segoe UI",10,"bold"),bd=0,padx=10,pady=8,cursor="hand2",relief="flat")
        opts.update(kw);return tk.Button(parent,**opts)
    def heading(self,parent,text):
        tk.Label(parent,text=text,bg=PANEL,fg=MUTED,font=("Segoe UI",10,"bold"),anchor="w").pack(fill="x",padx=12,pady=(6,2))
    def build(self):
        header=tk.Frame(self.root,bg=PANEL);header.pack(fill="x",side="top")
        tk.Label(header,text=f"CCTV WALL  v{VERSION}",bg=PANEL,fg=FG,font=("Segoe UI",15,"bold")).pack(side="left",padx=15,pady=10)
        self.summary=tk.Label(header,text="",bg=PANEL,fg=MUTED,font=("Segoe UI",10))
        self.summary.pack(side="left")
        self.clock=tk.Label(header,bg=PANEL,fg=MUTED,font=("Segoe UI",11))
        self.clock.pack(side="right",padx=14)
        self.button(header,"Exit app",self.quit,bg="#8b3d45",pady=5).pack(side="right",padx=8)
        self.button(header,"Windows  [F9]",self.toggle,bg=ACCENT,pady=5).pack(side="right")
        body=tk.Frame(self.root,bg=BG);body.pack(fill="both",expand=True)
        self.side=tk.Frame(body,bg=PANEL,width=250)
        self.side.pack(side="right",fill="y",padx=(4,0));self.side.pack_propagate(False)
        self.area=tk.Frame(body,bg=BG);self.area.pack(side="left",fill="both",expand=True,padx=5,pady=5)
        # Reserve bottom space first: these controls stay visible on shorter monitors.
        bottom=tk.Frame(self.side,bg=PANEL);bottom.pack(side="bottom",fill="x",padx=10,pady=(3,8))
        self.feedback=tk.Label(bottom,text="",bg=PANEL,fg=WARN,font=("Segoe UI",9),wraplength=225,
                               justify="left",anchor="w",height=2)
        self.feedback.pack(fill="x",pady=(1,3))
        tools_row=tk.Frame(bottom,bg=PANEL);tools_row.pack(fill="x",pady=2)
        self.button(tools_row,"Settings",self.settings,padx=4,pady=5).pack(side="left",fill="x",expand=True,padx=(0,2))
        self.button(tools_row,"Diagnostics",self.show_diagnostics,padx=4,pady=5).pack(side="left",fill="x",expand=True,padx=(2,0))
        self.hotkey_label=tk.Label(bottom,text="F9  Windows / CCTV\nF11  Single / grid    |    1–9  Select\nAlt + F4  Exit app",bg=PANEL,fg=MUTED,
                                  font=("Segoe UI",9),justify="left",anchor="w")
        self.hotkey_label.pack(fill="x",pady=3)
        self.heading(self.side,"SELECT CAMERA  [1–9]")
        self.number_host=tk.Frame(self.side,bg=PANEL);self.number_host.pack(fill="x",padx=12)
        self.selected_label=tk.Label(self.side,text="",bg=PANEL,fg=FG,font=("Segoe UI",11,"bold"),wraplength=220,anchor="w")
        self.selected_label.pack(fill="x",padx=12,pady=(4,0))
        self.grid_btn=self.button(self.side,"Single camera  [F11]",self.toggle_single,pady=6)
        self.grid_btn.pack(fill="x",padx=12,pady=(5,2))
        # Keep selection, feedback and hotkeys outside the scrolling controls.
        # Even on a short monitor every control remains reachable.
        control_host=tk.Frame(self.side,bg=PANEL);control_host.pack(fill="both",expand=True)
        control_canvas=tk.Canvas(control_host,bg=PANEL,highlightthickness=0,bd=0)
        control_scroll=ttk.Scrollbar(control_host,orient="vertical",command=control_canvas.yview)
        control_canvas.configure(yscrollcommand=control_scroll.set)
        control_scroll.pack(side="right",fill="y")
        control_canvas.pack(side="left",fill="both",expand=True)
        control_panel=tk.Frame(control_canvas,bg=PANEL)
        control_window=control_canvas.create_window((0,0),window=control_panel,anchor="nw")
        control_panel.bind("<Configure>",lambda e:control_canvas.configure(scrollregion=control_canvas.bbox("all")))
        control_canvas.bind("<Configure>",lambda e:control_canvas.itemconfigure(control_window,width=e.width))
        def scroll_controls(event):
            widget=event.widget
            while widget is not None:
                if widget is control_host:
                    if event.delta:control_canvas.yview_scroll(-int(event.delta/120) or (-1 if event.delta>0 else 1),"units")
                    return "break"
                widget=getattr(widget,"master",None)
        self.root.bind("<MouseWheel>",scroll_controls,add="+")
        self.heading(control_panel,"ROTATION")
        d=tk.Frame(control_panel,bg=PANEL);d.pack(padx=12,pady=(0,3),fill="x")
        for j in range(3):d.grid_columnconfigure(j,weight=1,uniform="d")
        self.controls=[];self.action_buttons={}
        for title,direction,r,c in [("↑","up",0,1),("←","left",1,0),("→","right",1,2),("↓","down",2,1)]:
            b=self.button(d,title,lambda direction=direction:self.control("ptz/"+direction),font=("Segoe UI",14,"bold"),pady=2)
            b.grid(row=r,column=c,sticky="ew",padx=2,pady=2);self.controls.append(b);self.action_buttons["ptz/"+direction]=b
        tk.Label(d,text="PTZ",bg=PANEL,fg=MUTED,font=("Segoe UI",9)).grid(row=1,column=1)
        self.heading(control_panel,"SPOTLIGHT")
        light=tk.Frame(control_panel,bg=PANEL);light.pack(fill="x",padx=12)
        for txt,mode in [("On","on"),("Off","off"),("Auto","auto")]:
            b=self.button(light,txt,lambda mode=mode:self.control("light/"+mode),padx=4,pady=7)
            b.pack(side="left",fill="x",expand=True,padx=2);self.controls.append(b);self.action_buttons["light/"+mode]=b
        self.heading(control_panel,"NIGHT VISION")
        image=tk.Frame(control_panel,bg=PANEL);image.pack(fill="x",padx=12)
        for txt,mode in [("Color","color"),("B&W","bw"),("Auto","auto")]:
            action="image/"+mode
            b=self.button(image,txt,lambda action=action:self.control(action),padx=3,pady=4)
            b.pack(side="left",fill="x",expand=True,padx=2);self.controls.append(b);self.action_buttons[action]=b
        self.heading(control_panel,"SIREN")
        siren=tk.Frame(control_panel,bg=PANEL);siren.pack(fill="x",padx=12)
        for txt,action,color in [(f"Sound {SIREN_SECONDS}s",SIREN_ON,"#8b3d45"),("Stop",SIREN_OFF,"#303a46")]:
            b=self.button(siren,txt,lambda action=action:self.control(action),bg=color,padx=4,pady=5)
            b.pack(side="left",fill="x",expand=True,padx=2);self.controls.append(b);self.action_buttons[action]=b
        self.heading(control_panel,"LIVE AUDIO")
        self.audio_btn=self.button(control_panel,"Audio: muted",self.audio_toggle,pady=5)
        self.audio_btn.pack(fill="x",padx=12,pady=2)
        volume_row=tk.Frame(control_panel,bg=PANEL);volume_row.pack(fill="x",padx=12)
        self.volume_label=tk.Label(volume_row,text=f"{self.volume}%",width=4,bg=PANEL,fg=FG,font=("Segoe UI",9,"bold"))
        self.volume_label.pack(side="right")
        self.volume_var=tk.IntVar(value=self.volume)
        self.volume_slider=tk.Scale(volume_row,from_=0,to=100,orient="horizontal",variable=self.volume_var,
                                    command=self.change_volume,showvalue=False,highlightthickness=0,
                                    bg=PANEL,fg=FG,troughcolor="#303a46",activebackground=ACCENT,
                                    bd=0,sliderlength=15,width=10,resolution=1)
        self.volume_slider.pack(side="left",fill="x",expand=True)
    def apply(self,data):
        if self.closing:return
        self.generation+=1;self.applying=True
        for r in self.runners:r.close_controls();r.stop()
        self._finish_apply(data)
    def _finish_apply(self,data):
        if self.closing:return
        if any(r.stopping() for r in self.runners):
            self.root.after(100,lambda:self._finish_apply(data));return
        for r in self.runners:r.box.destroy()
        self.runners=[]
        if self.vlc:
            self.vlc.shutdown();self.vlc=None
        self.data=data;self.ready=False;self.selected=0;self.single=False;self.audio=False
        try:
            if not Path(data["decoder"]).is_file():raise RuntimeError("Select V380Decoder.exe in camera settings.")
            self.vlc=VLC(data.get("vlc",""));self.ready=True
        except Exception as e:self.feedback.configure(text=str(e))
        for i,cam in enumerate(data["cameras"]):
            self.runners.append(CameraRunner(self,cam,i,self.area))
        self.rebuild_numbers();self.render();self.applying=False
        if self.ready:self.feedback.configure(text="Ready")
        self.sync_audio()
    def rebuild_numbers(self):
        for child in self.number_host.winfo_children():child.destroy()
        self.num=[]
        # Direct clickable buttons; a compact dropdown supports slots beyond eight.
        for col in range(4):self.number_host.grid_columnconfigure(col,weight=1,uniform="cams")
        for i in range(min(8,len(self.runners))):
            b=self.button(self.number_host,str(i+1),lambda i=i:self.select(i),padx=2,pady=5)
            b.grid(row=i//4,column=i%4,sticky="ew",padx=2,pady=2);self.num.append(b)
        self.more=None
        if len(self.runners)>8:
            self.more=ttk.Combobox(self.number_host,state="readonly",
                values=[f"{i+1}: {r.cam['name']}" for i,r in enumerate(self.runners)],width=14)
            self.more.grid(row=2,columnspan=4,sticky="ew",pady=3)
            self.more.bind("<<ComboboxSelected>>",lambda e:self.select(self.more.current()))
    def render(self):
        for r in self.runners:r.box.grid_forget()
        for n in range(32):
            self.area.grid_rowconfigure(n,weight=0,uniform="")
            self.area.grid_columnconfigure(n,weight=0,uniform="")
        n=len(self.runners)
        if not n:return
        if self.single:
            self.area.grid_rowconfigure(0,weight=1);self.area.grid_columnconfigure(0,weight=1)
            self.runners[self.selected].box.grid(row=0,column=0,sticky="nsew",padx=3,pady=3)
        else:
            cols,rows=layout(n)
            for j in range(cols):self.area.grid_columnconfigure(j,weight=1,uniform="cols")
            for j in range(rows):self.area.grid_rowconfigure(j,weight=1,uniform="rows")
            for i,r in enumerate(self.runners):r.box.grid(row=i//cols,column=i%cols,sticky="nsew",padx=3,pady=3)
        self.update_selection()
    def update_selection(self):
        if not self.runners:return
        for i,r in enumerate(self.runners):
            selected=i==self.selected
            r.box.configure(highlightbackground=GOOD if selected else BORDER,highlightcolor=GOOD if selected else BORDER)
            r.name.configure(fg=GOOD if selected else FG)
        for i,b in enumerate(self.num):b.configure(bg=ACCENT if i==self.selected else "#303a46")
        if self.more is not None:self.more.current(self.selected)
        self.grid_btn.configure(text="Back to grid  [F11]" if self.single else "Single camera  [F11]",
                                bg=ACCENT if self.single else "#303a46")
        self.selected_label.configure(text=f"Selected: {self.selected+1} · {self.runners[self.selected].cam['name']}")
    def select(self,i):
        if self.closing or self.applying or not 0<=i<len(self.runners):return
        changed=i!=self.selected;self.selected=i
        if changed:
            self.control_seq+=1;self.feedback.configure(text=f"Camera {i+1} selected",fg=GOOD)
        if self.single and changed:self.render()
        else:self.update_selection()
        self.sync_audio()
    def show_single(self,i):
        self.select(i)
        if not self.single:self.toggle_single()
    def toggle_single(self):
        if not self.runners or self.closing or self.applying:return
        self.single=not self.single;self.render()
    def sync_audio(self):
        # Silence the other players before unmuting a newly selected camera.
        for i,r in enumerate(self.runners):
            if i!=self.selected:r.set_audio(False,self.volume)
        if self.runners and 0<=self.selected<len(self.runners):
            self.runners[self.selected].set_audio(self.audio and not self.hidden,self.volume)
        self.audio_btn.configure(text="Audio: on" if self.audio else "Audio: muted",bg=ACCENT if self.audio else "#303a46")
    def change_volume(self,value):
        if self.closing:return
        self.volume=bounded_volume(value)
        self.volume_label.configure(text=f"{self.volume}%")
        self.sync_audio()
    def audio_toggle(self):
        if self.closing or self.applying:return
        self.control_seq+=1
        self.audio=not self.audio;self.sync_audio()
        self.feedback.configure(text="Selected camera audio on" if self.audio else "Audio muted",fg=GOOD)
    def show_diagnostics(self):
        if not self.runners or self.applying or self.closing:return
        if self.dialog and self.dialog.winfo_exists():self.dialog.lift();return
        runner=self.runners[self.selected]
        w=tk.Toplevel(self.root);self.dialog=w
        w.title("Camera diagnostics");w.geometry("840x480");w.configure(bg=PANEL);w.transient(self.root);w.grab_set()
        tk.Label(w,text=f"Camera {runner.index+1} | Decoder diagnostics",bg=PANEL,fg=FG,
                 font=("Segoe UI",13,"bold")).pack(anchor="w",padx=12,pady=(12,4))
        tk.Label(w,text="Connection URLs and credentials are filtered. Review before sharing.",bg=PANEL,fg=MUTED).pack(anchor="w",padx=12)
        box=tk.Text(w,bg=BG,fg=FG,font=("Consolas",10),wrap="word",state="disabled")
        box.pack(fill="both",expand=True,padx=12,pady=8)
        def refresh():
            if not w.winfo_exists():return
            content=runner.diagnostics()
            box.configure(state="normal");box.delete("1.0","end");box.insert("1.0",content)
            box.configure(state="disabled");box.see("end")
            w.after(1500,refresh)
        def close():
            w.destroy();self.dialog=None
        def copy():
            w.clipboard_clear();w.clipboard_append(runner.diagnostics());w.update()
        bar=tk.Frame(w,bg=PANEL);bar.pack(fill="x",padx=12,pady=(0,12))
        self.button(bar,"Copy diagnostics",copy,bg=ACCENT).pack(side="left")
        self.button(bar,"Close",close).pack(side="right")
        w.protocol("WM_DELETE_WINDOW",close);refresh()
    def control(self, action):
        if not self.runners or self.applying or self.closing:return
        r=self.runners[self.selected];label=control_label(action)
        button=self.action_buttons[action]
        normal="#8b3d45" if action==SIREN_ON else "#303a46"
        button.configure(bg=ACCENT,relief="sunken")
        self.root.after(220,lambda:button.configure(bg=normal,relief="flat"))
        self.control_seq+=1;seq=self.control_seq
        if not r.proc or r.proc.poll() is not None:
            self.feedback.configure(text=f"Camera {r.index+1} is not connected.",fg=WARN);return
        if not r.control_ready() and action!=SIREN_OFF:
            self.feedback.configure(text=f"Camera {r.index+1}: wait for camera stream",fg=WARN);return
        self.feedback.configure(text=f"Camera {r.index+1}: sending {label}…",fg=FG)
        if not r.enqueue_control(action,self.generation,seq):
            self.feedback.configure(text="Control queue busy; try again",fg=WARN)
    def tick(self):
        if self.closing:return
        now=time.monotonic()
        if not self.applying:
            for r in self.runners:r.tick(now)
        self.sync_audio()
        count=sum(r.state=="Live" for r in self.runners)
        self.summary.configure(text=f"{count}/{len(self.runners)} live")
        self.clock.configure(text=time.strftime("%H:%M:%S"))
        # Allow clicks even offline so the user gets an explanation, not an inert button.
        for b in self.controls:b.configure(state="disabled" if self.applying else "normal")
        self.root.after(1000,self.tick)
    def poll(self):
        if self.closing:return
        if self.stop_event and C.windll.kernel32.WaitForSingleObject(self.stop_event,0)==0:
            self.quit();return
        while True:
            try:kind,val=self.events.get_nowait()
            except queue.Empty:break
            if kind=="hotkey":
                self.hotkey_ok=val
                if not val:self.hotkey_label.configure(text="F9 unavailable globally; use taskbar\nF11  Single / grid    |    1–9  Select\nAlt + F4  Exit app")
            elif kind=="toggle":self.toggle()
            elif kind=="control":
                gen,i,seq,result,ok=val
                if gen==self.generation and i==self.selected and seq==self.control_seq:
                    self.feedback.configure(text=result,fg=GOOD if ok else WARN)
        self.root.after(100,self.poll)
    def toggle(self):
        if self.closing:return
        if self.dialog and self.dialog.winfo_exists():return
        if self.hidden:
            self.hidden=False
            self.root.unbind("<Map>")
            self.root.deiconify();self.root.attributes("-fullscreen",True)
            self.root.lift();self.root.focus_force();self.sync_audio()
        else:
            self.hidden=True;self.sync_audio()
            self.root.attributes("-fullscreen",False);self.root.iconify()
            # The taskbar is also a recovery path even when F9 is registered.
            def resume(e):
                if e.widget is self.root and self.hidden and not self.closing:
                    self.root.unbind("<Map>");self.hidden=False
                    self.root.attributes("-fullscreen",True);self.sync_audio()
            self.root.bind("<Map>",resume)
    def settings(self):
        if self.closing or self.applying:return
        if self.dialog and self.dialog.winfo_exists():self.dialog.lift();return
        self.dialog=tk.Toplevel(self.root);w=self.dialog
        w.title("Camera settings");w.configure(bg=PANEL);w.geometry(f"810x{min(630,max(540,self.root.winfo_screenheight()-70))}");w.transient(self.root);w.grab_set()
        w.minsize(710,540)
        def cancel():
            w.destroy();self.dialog=None
        w.protocol("WM_DELETE_WINDOW",cancel)
        work=[dict(c) for c in self.data["cameras"]]
        decoder=tk.StringVar(value=self.data.get("decoder",""))
        vlc=tk.StringVar(value=self.data.get("vlc",""))
        start=tk.BooleanVar(value=self.data.get("startup",True))
        top=tk.Frame(w,bg=PANEL);top.pack(fill="x",padx=15,pady=10)
        def pathrow(label,var,browse):
            row=tk.Frame(top,bg=PANEL);row.pack(fill="x",pady=3)
            tk.Label(row,text=label,width=15,anchor="w",bg=PANEL,fg=FG).pack(side="left")
            ttk.Entry(row,textvariable=var).pack(side="left",fill="x",expand=True,padx=5)
            self.button(row,"Browse",browse,pady=4).pack(side="right")
        def pick_decoder():
            p=filedialog.askopenfilename(parent=w,title="Select V380Decoder.exe",filetypes=[("Executable","*.exe")])
            if p:decoder.set(p)
        def pick_vlc():
            p=filedialog.askdirectory(parent=w,title="Select VLC folder containing libvlc.dll")
            if p:vlc.set(p)
        pathrow("V380 Decoder",decoder,pick_decoder)
        pathrow("VLC folder (opt.)",vlc,pick_vlc)
        center=tk.Frame(w,bg=PANEL);center.pack(fill="both",expand=True,padx=15,pady=5)
        left=tk.Frame(center,bg=PANEL);left.pack(side="left",fill="y",padx=(0,15))
        lb=tk.Listbox(left,width=23,bg=BG,fg=FG,selectbackground=ACCENT,font=("Segoe UI",11),exportselection=False,bd=0)
        lb.pack(fill="both",expand=True)
        side_buttons=tk.Frame(left,bg=PANEL);side_buttons.pack(fill="x",pady=5)
        form=tk.Frame(center,bg=PANEL);form.pack(side="left",fill="both",expand=True)
        keys=[("name","Display name"),("source","Connection mode"),("id","Device ID"),
              ("ip","Local IP address (LAN only)"),("username","Device username"),("password","Device password")]
        vars={k:tk.StringVar() for k,_ in keys}
        entries={}
        for k,label in keys:
            tk.Label(form,text=label,anchor="w",bg=PANEL,fg=MUTED,font=("Segoe UI",10)).pack(fill="x",pady=(4,1))
            if k=="source":
                entry=ttk.Combobox(form,textvariable=vars[k],values=("LAN","Cloud"),state="readonly")
            else:
                entry=ttk.Entry(form,textvariable=vars[k],show="*" if k=="password" else "")
            entry.pack(fill="x");entries[k]=entry
        help_label=tk.Label(form,text="",bg=PANEL,fg=MUTED,anchor="w",justify="left",wraplength=370)
        help_label.pack(fill="x",pady=6)
        def sync_mode(*_):
            cloud=vars["source"].get()=="Cloud"
            entries["ip"].configure(state="disabled" if cloud else "normal")
            help_label.configure(text=("Cloud uses V380's relay over the internet. IP is not needed."
                if cloud else "LAN uses the camera's local IP address.")+
                "\nUse device credentials, not the V380 account. Leave ID and password empty for unused slots.")
        vars["source"].trace_add("write",sync_mode)
        current=[None]
        def stash():
            if current[0] is not None and current[0]<len(work):
                work[current[0]]={k:v.get() for k,v in vars.items()}
                work[current[0]]["source"]=work[current[0]]["source"].lower()
        def refresh(i):
            lb.delete(0,"end")
            for j,c in enumerate(work):
                suffix=" · Cloud" if connection_source(c)=="cloud" else ""
                lb.insert("end",f"{j+1}. {c['name']}{suffix}")
            lb.selection_set(i);lb.activate(i);current[0]=i
            for k,v in vars.items():
                v.set(("Cloud" if connection_source(work[i])=="cloud" else "LAN")
                      if k=="source" else work[i].get(k,""))
        def selected(e):
            val=lb.curselection()
            if val and val[0]!=current[0]:
                stash();refresh(val[0])
        lb.bind("<<ListboxSelect>>",selected)
        def add():
            stash()
            if len(work)>=32:messagebox.showinfo(APP,"Maximum 32 configured slots in this version.",parent=w);return
            work.append(blank(len(work)+1));refresh(len(work)-1)
        def remove():
            if len(work)<=1:return
            stash();i=current[0]
            if messagebox.askyesno(APP,"Remove this slot from the dashboard (camera itself is unaffected)?",parent=w):
                work.pop(i);current[0]=None;refresh(min(i,len(work)-1))
        self.button(side_buttons,"+ Add",add,pady=5).pack(side="left",fill="x",expand=True)
        self.button(side_buttons,"Remove",remove,pady=5,padx=5).pack(side="right",fill="x",expand=True)
        refresh(0)
        foot=tk.Frame(w,bg=PANEL);foot.pack(side="bottom",fill="x",padx=15,pady=12)
        tk.Checkbutton(foot,text="Start automatically at Windows sign-in",variable=start,bg=PANEL,fg=FG,
                       selectcolor=BG,activebackground=PANEL,activeforeground=FG).pack(side="left")
        def save():
            stash()
            try:
                exe=Path(decoder.get()).expanduser()
                if not exe.is_file():raise ValueError("Select the extracted V380Decoder.exe.")
                newcams=validate_cameras(work)
                vdir=vlc.get().strip()
                if vdir and not (Path(vdir)/"libvlc.dll").is_file():raise ValueError("Select VLC's actual install folder.")
                data=dict(decoder=str(exe.resolve()),vlc=vdir,startup=start.get(),cameras=newcams)
                save_config(data)
                set_startup(start.get())
            except Exception as e:
                messagebox.showerror(APP,str(e),parent=w);return
            w.destroy();self.dialog=None;self.apply(data)
        self.button(foot,"Save and apply",save,bg=ACCENT).pack(side="right")
        self.button(foot,"Cancel",cancel).pack(side="right",padx=5)
    def quit(self):
        if self.closing:return
        self.closing=True;self.hotkey.close()
        if self.dialog and self.dialog.winfo_exists():self.dialog.destroy()
        self.root.withdraw()
        for r in self.runners:r.close_controls();r.stop()
        self._finish_quit()
    def _finish_quit(self):
        if any(r.stopping() for r in self.runners):
            self.root.after(100,self._finish_quit);return
        if self.vlc:self.vlc.shutdown()
        self.root.destroy()

def main():
    if os.name!="nt":raise SystemExit("This is a Windows application.")
    # Prevent duplicate dashboard processes. The hotkey remains active while hidden.
    C.windll.kernel32.CreateMutexW.argtypes=[C.c_void_p,W.BOOL,W.LPCWSTR]
    C.windll.kernel32.CreateMutexW.restype=C.c_void_p
    mutex=C.windll.kernel32.CreateMutexW(None,False,"Local\\V380CCTVWall")
    exists=(C.windll.kernel32.GetLastError()==183)
    root=tk.Tk()
    C.windll.kernel32.CloseHandle.argtypes=[C.c_void_p]
    if exists:
        root.withdraw();messagebox.showinfo(APP,"Already running. Press "+HOTKEY+" to bring it back.");root.destroy()
        if mutex:C.windll.kernel32.CloseHandle(mutex)
        return
    k=C.windll.kernel32
    k.CreateEventW.argtypes=[C.c_void_p,W.BOOL,W.BOOL,W.LPCWSTR];k.CreateEventW.restype=C.c_void_p
    k.WaitForSingleObject.argtypes=[C.c_void_p,W.DWORD];k.WaitForSingleObject.restype=W.DWORD
    event=k.CreateEventW(None,True,False,STOP_EVENT)
    try:
        app=App(root,event);root.mainloop()
    finally:
        if event:k.CloseHandle(event)
        if mutex:C.windll.kernel32.CloseHandle(mutex)
if __name__=="__main__": main()
