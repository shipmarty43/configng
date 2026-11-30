"""QA-only HTTP link between browser and guest loopback over QEMU's private UART."""
import base64
import http.client
import http.server
import json
import os
from pathlib import Path
import socket
import sys
import termios
import threading
import time
import tty

LIMIT = 256 * 1024
HEADERS = ("Host","Origin","Authorization","X-OPi-Panel","Content-Type")

def guest():
    # PCI slot 7 is reserved for this management UART on the QEMU machine.
    ports = [p for p in Path("/sys/class/tty").glob("ttyS*") if "0000:00:07.0" in p.resolve().parts]
    if len(ports)!=1: raise RuntimeError(f"Expected one QA PCI UART, found {ports}")
    fd=os.open("/dev/"+ports[0].name, os.O_RDWR|os.O_NOCTTY)
    tty.setraw(fd)
    attrs=termios.tcgetattr(fd)
    attrs[4]=attrs[5]=termios.B115200
    termios.tcsetattr(fd,termios.TCSANOW,attrs)
    with os.fdopen(fd,"r+b",buffering=0) as stream:
        # Buffered reads avoid a syscall per byte on the target CPU.
        with os.fdopen(os.dup(fd),"rb") as reader:
            stream.write(b"READY\n")
            for line in iter(lambda: reader.readline(LIMIT), b""):
                connection=http.client.HTTPConnection("127.0.0.1",5000,timeout=30)
                try:
                    msg=json.loads(line)
                    if msg["method"] not in ("GET","POST") or not msg["path"].startswith("/"):
                        raise ValueError("Invalid request")
                    connection.request(msg["method"],msg["path"],base64.b64decode(msg["body"]),msg["headers"])
                    response=connection.getresponse()
                    body=response.read(LIMIT)
                    reply=[response.status,{k:v for k,v in response.getheaders() if k.lower() in
                           {"content-type","www-authenticate","cache-control","content-security-policy","x-content-type-options"}},
                           base64.b64encode(body).decode()]
                except (ValueError,OSError,http.client.HTTPException):
                    reply=[503,{}, ""]
                finally:
                    connection.close()
                data=memoryview((json.dumps(reply)+"\n").encode())
                while data:
                    data=data[stream.write(data):]

def host(port, path):
    end=time.monotonic()+300
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    while True:
        try:
            sock.connect(str(path))
            break
        except (FileNotFoundError,ConnectionRefusedError):
            if time.monotonic()>end: raise
            time.sleep(.2)
    sock.settimeout(360)
    reader=sock.makefile("rb")
    while True:
        line = reader.readline(LIMIT)
        if line.strip()==b"READY":
            break
        if not line or time.monotonic()>end:
            raise RuntimeError("Guest relay did not start")
    sock.settimeout(50)
    lock=threading.Lock()
    class Forward(http.server.BaseHTTPRequestHandler):
        def forward(self):
            size=int(self.headers.get("Content-Length",0))
            if not 0<=size<=4096: return self.send_error(413)
            msg=dict(method=self.command,path=self.path,headers={h:self.headers[h] for h in HEADERS if h in self.headers},
                     body=base64.b64encode(self.rfile.read(size)).decode())
            with lock:
                sock.sendall((json.dumps(msg)+"\n").encode())
                status,headers,raw=json.loads(reader.readline(LIMIT))
            body=base64.b64decode(raw)
            self.send_response(status)
            for k,v in headers.items(): self.send_header(k,v)
            self.send_header("Content-Length",str(len(body))); self.end_headers()
            self.wfile.write(body)
        do_GET=do_POST=forward
        def log_message(self,*args): pass
    with sock, reader, http.server.ThreadingHTTPServer(("127.0.0.1",port),Forward) as server:
        server.serve_forever()

if __name__=="__main__":
    if sys.argv[1:]==["guest"]: guest()
    else: host(int(sys.argv[1]),Path(sys.argv[2]))
