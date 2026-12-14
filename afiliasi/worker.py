"""One background thread that makes videos one at a time."""
from __future__ import annotations

import queue
import shutil
import threading
import traceback
from pathlib import Path

from . import db, video
from .config import load

_q: queue.Queue = queue.Queue()


def submit(video_id: int, clips: list[Path]) -> None:
    _q.put((video_id, clips))


def busy() -> bool:
    return not _q.empty() or bool(db.one("SELECT id FROM videos WHERE status IN ('antri','proses')"))


def _loop() -> None:
    while True:
        vid, clips = _q.get()
        cfg = load()
        work = cfg["general"]["data_dir"] / "work" / str(vid)
        try:
            db.update("videos", vid, status="proses", stage="Mulai")
            dest = video.make(cfg, vid, clips, work)
            db.update("videos", vid, status="siap", stage="Selesai", path=str(dest), folder=str(dest.parent))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            db.update("videos", vid, status="gagal", error=str(e)[:600])
        finally:
            shutil.rmtree(work, ignore_errors=True)


def start() -> None:
    threading.Thread(target=_loop, daemon=True).start()
