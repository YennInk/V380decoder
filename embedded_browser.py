"""Native WebView2 browser hosted by the Tk tile's HWND (Windows x64).
Microsoft's WebView2 SDK supplies WebView2Loader.dll; no .NET or Chrome needed.
All COM calls and callbacks run on the Tk UI thread's STA. No JS host bridge.
"""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import time
import urllib.parse
import uuid
from pathlib import Path

HOME = "https://www.youtube.com/"
HRESULT = C.c_int32
PTR = C.c_void_p
BOOL = C.c_int32
U32 = C.c_uint32
TOKEN = C.c_int64
IID_IUNKNOWN = uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le
IID_ENV = "4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d"
IID_CONTROLLER = "6c4819f3-c9b7-4260-8127-c9f5bde7f68c"
IID_SOURCE = "3c067f9f-5388-4772-8b48-79f7ef1ab37c"
IID_NEW_WINDOW = "d4c185fe-c81c-4989-97af-2d3fa7ab5651"
# Vtable positions include IUnknown's three entries. Based on the stable
# ICoreWebView2 / Controller / Environment interface definitions in WebView2.h.
ENV_CREATE_CONTROLLER = 3
CTRL_VISIBLE, CTRL_BOUNDS, CTRL_ZOOM = 4, 6, 8
CTRL_NOTIFY_PARENT, CTRL_CLOSE, CTRL_WEBVIEW = 23, 24, 25
WEB_SETTINGS, WEB_SOURCE, WEB_NAVIGATE = 3, 4, 5
WEB_ADD_SOURCE, WEB_REMOVE_SOURCE = 11, 12
WEB_RELOAD, WEB_BACK, WEB_FORWARD = 31, 40, 41
WEB_ADD_NEW_WINDOW, WEB_REMOVE_NEW_WINDOW = 44, 45

def browser_url(value):
    value=str(value).strip()
    if not value:return HOME
    if any(c in value for c in "\r\n\x00"):raise ValueError("Enter a valid address or search.")
    parsed=urllib.parse.urlsplit(value)
    if parsed.scheme.lower() in ("http","https"):
        if not parsed.hostname:raise ValueError("Enter a valid web address.")
        return value
    # Scheme-less IP/hostname with a port also works; never navigate file:,
    # javascript:, data: or other privileged schemes from the address bar.
    if "://" in value or parsed.scheme.lower() in ("file","javascript","data","about","edge","chrome"):
        raise ValueError("Only HTTP and HTTPS addresses are supported.")
    if " " not in value and ("." in value or value=="localhost" or value.startswith("localhost:")):
        return "https://"+value
    return "https://www.google.com/search?q="+urllib.parse.quote_plus(value)

def failed(hr):
    return C.c_int32(hr).value<0

def check(hr,operation):
    if failed(hr):raise RuntimeError(f"{operation} failed (0x{hr & 0xffffffff:08X}).")
    return hr

def call(ptr,index,types=(),*args,result=HRESULT):
    table=C.cast(ptr,C.POINTER(C.POINTER(PTR))).contents
    return C.WINFUNCTYPE(result,PTR,*types)(table[index])(ptr,*args)

def retain(ptr):
    if ptr:call(ptr,1,result=U32)

def release(ptr):
    if ptr:call(ptr,2,result=U32)

class Callback:
    """IUnknown plus one typed Invoke. References are held by the browser
    for its lifetime so a delayed callback cannot call collected Python code."""
    def __init__(self,iid,argtypes,fn,on_error):
        self.refcount=1
        self.iid=uuid.UUID(iid).bytes_le
        @C.WINFUNCTYPE(HRESULT,PTR,PTR,C.POINTER(PTR))
        def query(this,riid,out):
            if not out:return -2147467261 # E_POINTER
            out[0]=None
            if C.string_at(riid,16) in (IID_IUNKNOWN,self.iid):
                out[0]=this;self.refcount+=1;return 0
            return -2147467262 # E_NOINTERFACE
        @C.WINFUNCTYPE(U32,PTR)
        def addref(this):
            self.refcount+=1;return self.refcount
        @C.WINFUNCTYPE(U32,PTR)
        def rel(this):
            self.refcount=max(0,self.refcount-1);return self.refcount
        @C.WINFUNCTYPE(HRESULT,PTR,*argtypes)
        def invoke(this,*args):
            try:fn(*args)
            except Exception as exc:
                on_error(str(exc))
            return 0
        self.functions=(query,addref,rel,invoke)
        self.vtable=(PTR*4)(*(C.cast(f,PTR).value for f in self.functions))
        self.object=(PTR*1)(C.cast(self.vtable,PTR).value)
        self.pointer=C.cast(self.object,PTR)

class EmbeddedBrowser:
    def __init__(self,base):
        self.base=Path(base)
        self.active=False;self.controller=None;self.webview=None;self.environment=None
        self.loader=None;self.ole=None;self.callbacks=[];self.tokens=[]
        self.generation=0;self.visible=False;self.last_bounds=None;self.last_origin=None
        self.started=0;self.reapply_until=0;self.error="";self.url=HOME
        self.pending_url=None;self.zoom=.8
    def _init(self):
        if self.loader:return
        dll=self.base/"app"/"WebView2Loader.dll"
        if not dll.is_file():
            dll=Path(__file__).resolve().with_name("WebView2Loader.dll")
        if not dll.is_file():raise RuntimeError("Browser setup required. Run Install-Browser.cmd from the downloaded folder.")
        ole=C.WinDLL("ole32",use_last_error=True)
        ole.CoInitializeEx.argtypes=[PTR,U32];ole.CoInitializeEx.restype=HRESULT
        ole.CoTaskMemFree.argtypes=[PTR];ole.CoTaskMemFree.restype=None
        check(ole.CoInitializeEx(None,2),"Initialize browser STA")
        self.ole=ole
        loader=C.WinDLL(str(dll),use_last_error=True)
        loader.CreateCoreWebView2EnvironmentWithOptions.argtypes=[C.c_wchar_p,C.c_wchar_p,PTR,PTR]
        loader.CreateCoreWebView2EnvironmentWithOptions.restype=HRESULT
        self.loader=loader
    def _callback(self,iid,types,fn,gen):
        def error(message):
            if gen==self.generation and self.active:self.error=message
        cb=Callback(iid,types,fn,error);self.callbacks.append(cb)
        return cb.pointer
    def _current(self,gen):return self.active and self.generation==gen
    def start(self,host):
        self._init()
        self.close();self.generation+=1;gen=self.generation
        self.active=True;self.error="";self.started=time.monotonic()
        self.url=HOME;self.pending_url=None
        hwnd=host.winfo_id()
        def controller_ready(hr,controller):
            if not self._current(gen):
                if controller:call(controller,CTRL_CLOSE)
                return
            check(hr,"Create embedded browser")
            if not controller:raise RuntimeError("Browser controller unavailable.")
            retain(controller);self.controller=controller
            web=PTR();check(call(controller,CTRL_WEBVIEW,(C.POINTER(PTR),),C.byref(web)),"Create web view")
            self.webview=web.value
            settings=PTR()
            check(call(self.webview,WEB_SETTINGS,(C.POINTER(PTR),),C.byref(settings)),"Read browser settings")
            try:
                # No native Python bridge, web messaging or devtools exposure.
                for method in (6,10,12,16):check(call(settings,method,(BOOL,),0),"Set browser safety options")
            finally:release(settings)
            self._event(WEB_ADD_SOURCE,WEB_REMOVE_SOURCE,IID_SOURCE,self._source_changed,gen)
            self._event(WEB_ADD_NEW_WINDOW,WEB_REMOVE_NEW_WINDOW,IID_NEW_WINDOW,self._new_window,gen)
            check(call(self.controller,CTRL_ZOOM,(C.c_double,),self.zoom),"Set browser zoom")
            check(call(self.controller,CTRL_VISIBLE,(BOOL,),0),"Hide browser during initialization")
            self.navigate(self.pending_url or self.url)
        def environment_ready(hr,env):
            if not self._current(gen):return
            check(hr,"Initialize WebView2 Runtime")
            if not env:raise RuntimeError("WebView2 Runtime unavailable. Run Install-Browser.cmd.")
            retain(env);self.environment=env
            cb=self._callback(IID_CONTROLLER,(HRESULT,PTR),controller_ready,gen)
            check(call(env,ENV_CREATE_CONTROLLER,(W.HWND,PTR),hwnd,cb),"Create browser controller")
        cb=self._callback(IID_ENV,(HRESULT,PTR),environment_ready,gen)
        try:
            check(self.loader.CreateCoreWebView2EnvironmentWithOptions(None,str(self.base/"browser-profile"),None,cb),
                  "Start WebView2 Runtime")
        except Exception:
            self.close();raise
    def _event(self,add,remove,iid,fn,gen):
        def on_event(sender,args):
            if self._current(gen):fn(sender,args)
        cb=self._callback(iid,(PTR,PTR),on_event,gen)
        token=TOKEN()
        check(call(self.webview,add,(PTR,C.POINTER(TOKEN)),cb,C.byref(token)),"Register browser event")
        self.tokens.append((remove,token.value))
    def _string(self,ptr,method):
        out=PTR()
        try:
            check(call(ptr,method,(C.POINTER(PTR),),C.byref(out)),"Read browser URL")
            return C.wstring_at(out) if out.value else ""
        finally:
            if out.value:self.ole.CoTaskMemFree(out)
    def _source_changed(self,sender,args):
        self.url=self._string(sender,WEB_SOURCE) or self.url
    def _new_window(self,sender,args):
        # Keep user-initiated links in the tile; suppress unsolicited pop-ups.
        check(call(args,6,(BOOL,),1),"Handle browser popup")
        initiated=BOOL()
        check(call(args,8,(C.POINTER(BOOL),),C.byref(initiated)),"Check browser link")
        if initiated.value:
            url=self._string(args,3)
            if urllib.parse.urlsplit(url).scheme.lower() in ("https","http"):
                self.pending_url=url
    def navigate(self,value):
        url=browser_url(value)
        self.url=url
        if not self.webview:self.pending_url=url;return
        self.pending_url=None
        check(call(self.webview,WEB_NAVIGATE,(C.c_wchar_p,),url),"Navigate")
    def back(self):
        if self.webview:call(self.webview,WEB_BACK)
    def forward(self):
        if self.webview:call(self.webview,WEB_FORWARD)
    def reload(self):
        if self.webview:check(call(self.webview,WEB_RELOAD),"Reload browser")
    def change_zoom(self,delta):
        self.zoom=min(2,max(.4,round(self.zoom+delta,2)))
        if self.controller:check(call(self.controller,CTRL_ZOOM,(C.c_double,),self.zoom),"Set browser zoom")
    def invalidate(self):
        self.last_bounds=None;self.last_origin=None;self.reapply_until=time.monotonic()+.6
    def hide(self):
        if self.controller and self.visible:
            call(self.controller,CTRL_VISIBLE,(BOOL,),0)
        self.visible=False;self.invalidate()
    def sync(self,root,host,show):
        if not self.active:return "closed"
        if self.error:return self.error
        if not self.controller:
            return "opening" if time.monotonic()-self.started<35 else "Embedded browser startup timed out. Run Install-Browser.cmd."
        if self.pending_url:
            self.navigate(self.pending_url)
        if not show or not host.winfo_ismapped():
            if self.visible:self.hide()
            return "hidden"
        w,h=host.winfo_width(),host.winfo_height()
        if w<10 or h<10:
            if self.visible:self.hide()
            return "hidden"
        bounds=(w,h);origin=(host.winfo_rootx(),host.winfo_rooty())
        if not self.visible or bounds!=self.last_bounds or origin!=self.last_origin or time.monotonic()<self.reapply_until:
            # Bounds are relative to the child's HWND, never desktop coordinates.
            check(call(self.controller,CTRL_BOUNDS,(W.RECT,),W.RECT(0,0,w,h)),"Resize browser")
            check(call(self.controller,CTRL_NOTIFY_PARENT),"Refresh browser position")
            check(call(self.controller,CTRL_VISIBLE,(BOOL,),1),"Show browser")
            self.visible=True;self.last_bounds=bounds;self.last_origin=origin
        return "visible"
    def close(self):
        self.generation+=1;self.active=False
        if self.webview:
            for remove,token in self.tokens:
                call(self.webview,remove,(TOKEN,),token)
        self.tokens=[]
        if self.controller:call(self.controller,CTRL_CLOSE)
        release(self.webview);release(self.controller);release(self.environment)
        self.webview=self.controller=self.environment=None
        self.pending_url=None;self.visible=False;self.last_bounds=None;self.last_origin=None
