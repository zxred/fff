"""Run python -m server --data-dir ... from the source distribution."""
import argparse
import os
from pathlib import Path
from .app import create_server

def main():
    parser=argparse.ArgumentParser(description="Gift Lab — только локальная песочница, без SMS и реальных платежей.")
    base=Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
    parser.add_argument("--data-dir",type=Path,default=base/"GiftLab"/"tdata-lab")
    parser.add_argument("--client-dir",type=Path,default=Path(__file__).resolve().parents[1]/"client")
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    with create_server(args.data_dir,args.client_dir,args.port) as srv:
        print(f"Gift Lab (sandbox): http://127.0.0.1:{srv.server_port}/",flush=True)
        try: srv.serve_forever()
        except KeyboardInterrupt: pass
if __name__=="__main__":
    main()
