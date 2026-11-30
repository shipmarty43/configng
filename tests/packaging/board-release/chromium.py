"""Drive the packaged ARM64 dashboard through its private test transport."""
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

import websocket


def until(test, timeout, description):
    end = time.monotonic()+timeout
    while time.monotonic() < end:
        try:
            value = test()
        except (OSError, ValueError):
            value = None
        if value:
            return value
        time.sleep(.3)
    raise RuntimeError("Timed out waiting for "+description)


def check(url, files):
    assert url.startswith(("https://127.0.0.1:","http://127.0.0.1:"))
    viewer = (files/"viewer").read_text().strip()
    operator = (files/"operator").read_text().strip()
    request = Request(url+"/interfaces",headers={"Authorization":"Bearer "+viewer})
    def ready():
        with urlopen(request, timeout=2, context=ssl._create_unverified_context()) as r:
            return r.status == 200
    until(ready, 420, "guest HTTPS server")
    chrome = os.environ.get("CHROME_BIN") or shutil.which("google-chrome-stable") or shutil.which("chromium")
    with tempfile.TemporaryDirectory() as user:
        proc = subprocess.Popen([chrome,"--headless","--disable-gpu","--disable-dev-shm-usage",
            "--disable-background-networking","--disable-extensions","--no-first-run","--no-default-browser-check",
            "--ignore-certificate-errors","--remote-debugging-port=0","--user-data-dir="+user,"about:blank"],
            stdout=subprocess.DEVNULL)
        try:
            portfile = Path(user)/"DevToolsActivePort"
            until(lambda: portfile.is_file(),15,"isolated browser")
            port = int(portfile.read_text().splitlines()[0])
            with urlopen(f"http://127.0.0.1:{port}/json/list") as r:
                target = next(t for t in json.load(r) if t["type"]=="page")
            ws = websocket.create_connection(target["webSocketDebuggerUrl"],suppress_origin=True,timeout=20)
            sequence = 0
            def call(method, params):
                nonlocal sequence
                sequence += 1
                ws.send(json.dumps(dict(id=sequence,method=method,params=params)))
                while True:
                    reply = json.loads(ws.recv())
                    if reply.get("id")==sequence:
                        if "error" in reply: raise RuntimeError(reply["error"])
                        return reply["result"]
            def js(expr):
                reply=call("Runtime.evaluate",dict(expression=expr,returnByValue=True,awaitPromise=True))
                if "exceptionDetails" in reply: raise RuntimeError(reply["exceptionDetails"])
                return reply["result"].get("value")
            def visit(token):
                call("Network.setExtraHTTPHeaders",{"headers":{"Authorization":"Bearer "+token}})
                call("Page.navigate",{"url":url+"/interfaces"})
                until(lambda: js("document.querySelector('#cvbs dl')?.textContent.includes('PAL')"),20,"live PAL property")
            def choose(dev, value=None):
                action = "set" if value else "undo"
                selector = f"#{dev} button[data-action={action}]"
                until(lambda: js(f"document.querySelector('{selector}')?.disabled === false"),12,selector)
                if value: js(f"document.querySelector('#{dev} select').value={json.dumps(value)}")
                js(f"document.querySelector('{selector}').click()")
                until(lambda: js(f"document.querySelector('#{dev} button[data-action=set]').disabled === false"),20,"profile update")
                expected = value or "pal"
                assert js(f"document.querySelector('#{dev} select').value")==expected
                if dev == "usb0":
                    assert js("fetch('/api/interfaces/usb0').then(r=>r.json()).then(s=>[s.managed,s.saved])")==[expected,expected]
            call("Network.enable",{})
            visit(viewer)
            assert js("document.querySelectorAll('button[data-action]').length")==0
            response = js("""fetch('/api/interfaces/usb0',{method:'POST',headers:{'Content-Type':'application/json','X-OPi-Panel':'1'},body:'{"profile":"acm"}'}).then(r=>r.status)""")
            assert response==403
            visit(operator)
            # Exercise the empty-UDC presentation without detaching the
            # guest controller under test. All writes below use the guest.
            assert js("""(async () => {
                const section = document.querySelector('#usb0'), original = window.fetch;
                try {
                    window.fetch = async () => new Response(JSON.stringify({saved:'acm',managed:'off',udc:null}));
                    await update(section);
                    return section.querySelector('select').value === 'off'
                        && !section.querySelector('button').disabled
                        && [...section.querySelectorAll('option')].every(o => o.disabled === (o.value !== 'off'));
                } finally { window.fetch = original; await update(section); }
            })()""")
            choose("cvbs","ntsc")
            choose("cvbs")
            for profile in ("acm","ecm","ncm","acm+ecm","off"):
                choose("usb0",profile)
            # Apply the final video setting before USB; the guest waits for both.
            choose("cvbs","ntsc")
            choose("usb0","acm+ncm")
            visit(viewer)
            until(lambda: js("document.querySelector('#usb0 dl')?.textContent.includes('acm+ncm')"),15,"viewer USB state after reconnect")
            assert js("fetch('/api/interfaces/cvbs?qa=complete').then(r=>r.status)")==200
            ws.close()
            print("PASS Chromium viewer read-only / POST 403; operator NTSC, undo PAL, NTSC; all six USB0 profiles and final ACM+NCM",flush=True)
        finally:
            proc.terminate()
            try: proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()


if __name__=="__main__":
    check(sys.argv[1],Path(sys.argv[2]))
