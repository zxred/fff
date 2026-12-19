#!/usr/bin/env python3
"""Gift Lab: start the local-only server and an isolated desktop window."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parent
PORT = 18764
MARKER = ".gift-lab-sandbox-v1"
BRAND = "Gift Lab / local sandbox"

def default_dir():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "GiftLab" / "tdata-lab"
    return Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local"/"share"))/"GiftLab"/"tdata-lab"

def safe_data_dir(raw):
    p = Path(raw).expanduser().absolute()
    physical = p.resolve()
    for part in (p,physical):
        if part.name.lower() != "tdata-lab" or any(n.casefold() in {"telegram desktop","tdata"} for n in part.parts):
            raise ValueError("use a new folder named tdata-lab outside official Telegram data")
    # Reject redirected subpaths and adopt only an empty folder that we created or a marked lab.
    if p.is_symlink() or getattr(p,"is_junction",lambda:False)():
        raise ValueError("redirected data directories are not supported")
    physical.mkdir(parents=True,exist_ok=True,mode=0o700)
    marker = physical / MARKER
    if marker.is_file() and not marker.is_symlink():
        if marker.read_text(encoding="ascii")!="Gift Lab local data v1\n":
            raise ValueError("unrecognized sandbox data marker")
    elif any(physical.iterdir()):
        raise ValueError("refusing to adopt a nonempty directory, select an empty tdata-lab")
    else:
        with marker.open("x",encoding="ascii",newline="\n") as f: f.write("Gift Lab local data v1\n")
    for child in physical.iterdir():
        if child.is_symlink() or getattr(child,"is_junction",lambda:False)():
            raise ValueError("redirected files or folders in the sandbox data root are not supported")
    return physical

def locate_browser():
    if os.name == "nt":
        for var in ("PROGRAMFILES(X86)","PROGRAMFILES","LOCALAPPDATA"):
            base = os.environ.get(var)
            if not base: continue
            for rel in ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe"):
                exe = Path(base) / rel
                if exe.is_file(): return str(exe)
    else:
        for exe in ("microsoft-edge","google-chrome","chromium","chromium-browser"):
            if path:=shutil.which(exe): return path
    return None

def browser_args(exe, url, data):
    return [exe, "--user-data-dir="+str(data/"browser-profile"), "--app="+url,
            "--no-first-run","--no-default-browser-check","--disable-sync","--disable-background-networking",
            "--disable-component-update","--disable-extensions","--window-size=1280,850"]

def main(argv=None):
    if sys.version_info < (3,11):
        raise SystemExit("Gift Lab requires Python 3.11+ (included in the Windows portable package).")
    if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
    argv=sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["catalog"]:
        from catalog.__main__ import main as catalog_main
        return catalog_main(argv[1:])
    parser=argparse.ArgumentParser(description=BRAND)
    parser.add_argument("--no-browser",action="store_true",help="start only the local API and static UI")
    parser.add_argument("--port",default=PORT,type=int,help=f"127.0.0.1 TCP port; default {PORT}, 0 chooses a free port")
    parser.add_argument("--data-dir",type=Path,default=default_dir(),help="sandbox directory; final component must be tdata-lab")
    parser.add_argument("--qt-shell",type=Path,help="optional locally built GiftLabDesktop Qt target")
    opt=parser.parse_args(argv)
    if opt.qt_shell:
        opt.qt_shell=opt.qt_shell.expanduser().resolve()
        if opt.qt_shell.name.casefold() not in {"giftlabdesktop","giftlabdesktop.exe"} or not opt.qt_shell.is_file():
            parser.error("--qt-shell expects the compiled GiftLabDesktop executable")
        if opt.no_browser: parser.error("--qt-shell cannot be combined with --no-browser")
    if not 0<=opt.port<=65535: parser.error("port outside 0..65535")
    # The Windows embeddable distribution runs in isolated mode; insert only our own folder.
    if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
    from server.app import create_server
    try:
        data=safe_data_dir(opt.data_dir)
        server=create_server(data_dir=data,client_dir=ROOT/"client",port=opt.port)
    except (OSError,ValueError) as e:
        print(f"Gift Lab cannot start: {e}",file=sys.stderr)
        print("If another copy is running, return to its window. Use --port 0 to select a free port.",file=sys.stderr)
        return 2
    with server:
        server.daemon_threads=True
        url=f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"{BRAND}\nGIFT_LAB_URL={url}\nData: {data}",flush=True)
        if opt.qt_shell:
            subprocess.Popen([str(opt.qt_shell),"--port",str(server.server_address[1]),"--data-dir",str(data)],close_fds=True)
        elif not opt.no_browser:
            browser=locate_browser()
            if browser:
                try:subprocess.Popen(browser_args(browser,url,data),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
                except OSError as e: print(f"Window not opened: {e}",file=sys.stderr)
            else:
                print("No Edge/Chrome found; manually open the local URL above in a separate browser profile.")
        print("Keep this window open. Press Ctrl+C here to stop Gift Lab.",flush=True)
        def stop(*unused):
            threading.Thread(target=server.shutdown,daemon=True).start()
        for sig in (signal.SIGINT,signal.SIGTERM): signal.signal(sig,stop)
        server.serve_forever(poll_interval=0.15)
    return 0
if __name__=="__main__":
    raise SystemExit(main())
