"""python -m afiliasi web   -> dashboard at http://127.0.0.1:8010"""
from __future__ import annotations

import argparse


def main() -> None:
    ap = argparse.ArgumentParser(prog="afiliasi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("web")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8010)
    w.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    import uvicorn
    uvicorn.run("afiliasi.web:app", host=a.host, port=a.port)


if __name__ == "__main__":
    main()
