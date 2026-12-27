#!/usr/bin/python3 -I
"""Drives the real browser with Marionette, from inside its network namespace.
usage: drive.py PID OUTDIR ONION   (PID 0: a browser outside the wall, as a control)"""
import ctypes, json, os, socket, sys, time, base64
pid, out = int(sys.argv[1]), sys.argv[2]
libc = ctypes.CDLL(None, use_errno=True)
if pid:
    fd = os.open(f"/proc/{pid}/ns/net", os.O_RDONLY)
    if libc.setns(fd, 0x40000000): sys.exit("setns failed")
s = f = None
n = 0
def connect():
    global s, f
    for _ in range(100):
        try:
            s = socket.create_connection(("127.0.0.1", 2828)); f = s.makefile("rb"); read(); break
        except (OSError, ValueError): time.sleep(.3)
    else: sys.exit("browser is not answering")
    call("WebDriver:NewSession", capabilities={"alwaysMatch": {"pageLoadStrategy": "normal", "timeouts": {"pageLoad": 45000}}})
def read():
    size = b""
    while (c := f.read(1)) != b":":
        if not c: raise ConnectionError("browser closed the connection")
        size += c
    return json.loads(f.read(int(size)))
def call(name, **a):
    global n; n += 1
    m = json.dumps([0, n, name, a]).encode(); s.sendall(str(len(m)).encode() + b":" + m)
    _, _, err, res = read()
    if err: raise RuntimeError(err["message"][:200])
    return res
def js(code, chrome=True):
    call("Marionette:SetContext", value="chrome" if chrome else "content")
    return call("WebDriver:ExecuteAsyncScript", script="const done=arguments[arguments.length-1];(async()=>{" + code + "})().then(done,e=>done('ERROR '+e))", args=[], scriptTimeout=40000, newSandbox=True)["value"]
def load(url):
    call("Marionette:SetContext", value="content")
    try: call("WebDriver:Navigate", url=url)
    except RuntimeError as e: return "failed: " + str(e)
    return call("WebDriver:GetTitle")["value"]
def shot(name):
    open(f"{out}/{name}.png", "wb").write(base64.b64decode(call("WebDriver:TakeScreenshot", full=False)["value"]))
connect()
def report(k, v): print(f"{k}: {v}", flush=True)
report("browser", js("return Services.appinfo.name+' '+Services.appinfo.version+' '+AppConstants.BASE_BROWSER_VERSION"))
report("proxy", js("return Services.prefs.getIntPref('network.proxy.type')+' '+Services.prefs.getStringPref('network.proxy.socks','')"))
report("sandboxed web content", js("return Services.sysinfo.getProperty('hasUserNamespaces')+' level '+Services.prefs.getIntPref('security.sandbox.content.level')"))
if sys.argv[4:] == ["purili"]:
    WAIT = "const until=async f=>{for(let i=0;i<60;i++){const r=await f();if(r)return r;await new Promise(r=>setTimeout(r,200))}return 'TIMED OUT'};const w=Services.wm.getMostRecentWindow('navigator:browser'),d=w.document;"
    ROUTE = WAIT + """w.focus(); const log=[]; for (const t of ['popupshowing','popupshown','popuphiding','popuphidden']) d.addEventListener(t,e=>log.push(t+':'+(e.target.id||e.target.localName)+'@'+Math.round(performance.now())),{capture:true});
d.getElementById('purili-tor-button').doCommand();
await new Promise(r=>setTimeout(r,2500)); const rows=[...d.querySelectorAll('#purili-route-panel li')].map(x=>[...x.children].map(c=>c.textContent).join(' / '));
return [log.join(','), d.getElementById('purili-route-panel').state, d.getElementById('purili-route-title').textContent, ...rows].join(' | ')"""
    CLOSE = WAIT + "d.getElementById('purili-route-panel').hidePopup(); return 1"
    LEVEL = "return Services.prefs.getIntPref('browser.security_level.security_slider')"
    SCREEN = f"{out}/screen-%s.png"
    def screen(name): os.system(f"runuser -u walltest -- env HOME=/home/walltest DISPLAY=:77 import -window root png:- > {SCREEN % name}")
    report("level before", js(LEVEL))
    report("choose Safer", js(WAIT + "const i=await until(()=>d.querySelector('.purili-levels input[value=safer]')); if(i=='TIMED OUT')return i; i.click(); setTimeout(()=>d.querySelector('.purili-dialog .primary').click(),700); return 'chosen'"))
    time.sleep(4); connect()
    report("level after the restart", js(LEVEL))
    report("question asked again", js(WAIT + "await new Promise(r=>setTimeout(r,1500)); return !!d.querySelector('.purili-levels')"))
    report("proxy after the restart", js("return Services.prefs.getStringPref('network.proxy.socks','')"))
    screen("start")
    # Its certificate is not signed by anyone known, so the right result is the
    # browser's warning, which it can only show after reaching the site.
    def secure(url): return load(url) + call("WebDriver:GetTitle")["value"]
    report("website", secure("https://site.test/before")); report("route", js(ROUTE)); screen("route"); js(CLOSE)
    
    for _ in range(4):  # the small test network sometimes needs a moment to find it
        if "failed" not in (r := load(f"http://{sys.argv[3]}/onion")): break
        time.sleep(3)
    report("onion site", r); report("onion route", js(ROUTE)); js(CLOSE)
    js("Services.cookies.add('site.test','/','old','1',false,false,true,Date.now()/1000+9999,{},0,2)")
    report("Start fresh", js(WAIT + "w.markedOld=1; d.getElementById('purili-fresh-button').doCommand(); const b=await until(()=>d.querySelector('.purili-dialog .primary')); if(b=='TIMED OUT')return b; setTimeout(()=>b.click(),500); return 'accepted'"))
    time.sleep(6)
    try: call("WebDriver:GetWindowHandles")
    except (OSError, ValueError): connect()
    call("WebDriver:SwitchToWindow", handle=call("WebDriver:GetWindowHandles")[0])
    report("after Start fresh", js("const w=Services.wm.getMostRecentWindow('navigator:browser'); return JSON.stringify({newWindow: !w.markedOld, tabs: w.gBrowser.tabs.length, page: w.gBrowser.currentURI.spec, cookies: Services.cookies.cookies.length})"))
    report("website again", secure("https://site.test/after")); report("new route", js(ROUTE)); screen("fresh")
    sys.exit()
if len(sys.argv) > 4:  # download a file through Tor, then open it like a click would
    report("download and open", js("""const { Downloads } = ChromeUtils.importESModule("resource://gre/modules/Downloads.sys.mjs");
const { DownloadsCommon } = ChromeUtils.importESModule("moz-src:///browser/components/downloads/DownloadsCommon.sys.mjs");
const path = "/home/purili/Downloads/through-the-wall.html";
const d = await Downloads.createDownload({source: "http://%s/file", target: path}); await d.start();
await DownloadsCommon.openDownload(d); await new Promise(r=>setTimeout(r,4000));
return "saved " + d.currentBytes + " bytes";""" % sys.argv[3]))
    sys.exit()
if pid: report("onion page through Tor", load(f"http://{sys.argv[3]}/real-browser"))
if pid: shot("page")
direct = """const t=Cc['@mozilla.org/network/socket-transport-service;1'].getService(Ci.nsISocketTransportService)
 .createTransport([], '10.77.0.2', 443, null, null);
return await new Promise(r=>{t.setEventSink({onTransportStatus(_, st){ if(st==0x804B0004) r('CONNECTED');}}, Services.tm.mainThread);
 t.openInputStream(0,0,0).QueryInterface(Ci.nsIAsyncInputStream).asyncWait({onInputStreamReady(i){try{i.available();r('CONNECTED')}catch(e){r('failed '+e.name)}}},0,0,Services.tm.mainThread);});"""
report("direct connection from the browser core", js(direct))
report("name lookup from the browser core", js("""Services.prefs.setBoolPref('network.dns.disabled', false);
return await new Promise(r=>{try{Services.dns.asyncResolve('leak.test',0,0,null,{onLookupComplete(a,b,st){r(st==0?'RESOLVED':'failed '+st.toString(16))}},Services.tm.mainThread,{})}catch(e){r('failed '+e.name)}});"""))
report("proxy switched off, then a direct page", js("""const {ProxyService}={};
const pps=Cc['@mozilla.org/network/protocol-proxy-service;1'].getService(Ci.nsIProtocolProxyService);
for (const k of ['network.proxy.type']) Services.prefs.setIntPref(k,0);
Services.prefs.setBoolPref('network.proxy.failover_direct',true);
return 'type '+Services.prefs.getIntPref('network.proxy.type')""") + ", " + load("http://10.77.0.2/proxy-off"))
