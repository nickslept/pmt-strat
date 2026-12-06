"""Live recorder: Polymarket market channel + Alpaca IEX stream -> hourly raw JSONL.

    uv run python scripts/record_live.py                    # records into data/raw, logs to data/logs
    uv run python scripts/record_live.py --root data/raw_check --duration-s 300   # short check run

Ctrl+C stops it cleanly. A crash in one client never stops the other: each runs under a supervisor that
restarts it. The laptop is kept awake while it runs (Windows).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path

from pmedge.config import REPO_ROOT, load_settings
from pmedge.record import keepawake
from pmedge.record.alpaca import AlpacaClient
from pmedge.record.polymarket import PolymarketClient
from pmedge.record.writer import Clock, RawWriter
from pmedge.timeutil import ET

log = logging.getLogger("pmedge.record")

ALREADY_RUNNING = 3  # exit code: another recorder holds the lock (start_recorder.ps1 does not restart)


class AlreadyRunning(Exception):
    pass


def take_lock(raw_dir: Path):
    """One recorder per raw folder: two would interleave lines and fight over Alpaca's single connection."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    f = open(raw_dir / "recorder.lock", "a+")  # noqa: SIM115
    try:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise AlreadyRunning(str(raw_dir)) from None
    return f


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    fh = logging.FileHandler(log_dir / "recorder.log", encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(ch)
    root.addHandler(fh)
    for noisy in ("httpx", "httpcore", "websockets"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def supervise(name: str, factory) -> None:
    """Run factory() forever; log and restart after any unexpected exception."""
    while True:
        try:
            await factory()
            log.warning("%s: task ended; restarting in 5 s", name)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s: crashed; restarting in 5 s", name)
        await asyncio.sleep(5)


async def flush_loop(writer: RawWriter) -> None:
    while True:
        await asyncio.sleep(1.0)
        writer.flush()


async def status_loop(
    clock: Clock, pm: PolymarketClient | None, al: AlpacaClient | None, every_s: float
) -> None:
    while True:
        await asyncio.sleep(every_s)
        now = clock.now()
        et = datetime.now(ET).strftime("%H:%M:%S ET")
        parts = []
        if pm is not None:
            parts.append(pm.status(now))
            pm.msg_count = 0
        if al is not None:
            parts.append(al.status(now))
            al.msg_count = 0
        log.info("STATUS %s | %s", et, " | ".join(parts))


async def main_async(args) -> None:
    cfg = load_settings(args.config)
    root = Path(args.root) if args.root else cfg.data.root_path
    if not root.is_absolute():
        root = REPO_ROOT / root
    raw_dir = root / "raw"
    lock = take_lock(raw_dir)  # noqa: F841 (held until the process exits)
    setup_logging(root / "logs")
    keepawake.acquire()
    writer = RawWriter(raw_dir)
    clock = Clock()
    log.info("recorder starting: raw files -> %s", raw_dir)

    pm = (
        None
        if args.no_polymarket
        else PolymarketClient(
            cfg.market.yes_token,
            cfg.market.no_token,
            writer,
            clock,
            rest_every_s=args.rest_every_s,
            resub_every_s=args.resub_every_s,
        )
    )
    al = None if args.no_alpaca else AlpacaClient(cfg.symbols, writer, clock)

    tasks = [asyncio.create_task(flush_loop(writer), name="flush")]
    tasks.append(asyncio.create_task(status_loop(clock, pm, al, args.status_every_s), name="status"))
    if pm is not None:
        tasks.append(asyncio.create_task(supervise("polymarket ws", pm.run), name="pm"))
        tasks.append(asyncio.create_task(supervise("polymarket rest", pm.rest_loop), name="pm_rest"))
    if al is not None:
        tasks.append(asyncio.create_task(supervise("alpaca", al.run), name="alpaca"))
    try:
        if args.duration_s:
            await asyncio.sleep(args.duration_s)
            log.info("duration reached (%s s); stopping", args.duration_s)
        else:
            await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        writer.close()
        log.info("recorder stopped; files closed")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=None, help="settings YAML (default config/default.yaml)")
    p.add_argument(
        "--root", default=None, help="data root (default: data). Raw goes to <root>/raw, logs to <root>/logs"
    )
    p.add_argument(
        "--duration-s", type=float, default=0, help="stop after this many seconds (0 = run forever)"
    )
    p.add_argument("--rest-every-s", type=float, default=300)
    p.add_argument("--resub-every-s", type=float, default=3600, help="re-subscribe for fresh book snapshots")
    p.add_argument("--status-every-s", type=float, default=60)
    p.add_argument("--no-alpaca", action="store_true")
    p.add_argument("--no-polymarket", action="store_true")
    args = p.parse_args()
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        print("stopped by Ctrl+C")
    except AlreadyRunning as e:
        print(f"ANOTHER RECORDER IS ALREADY RUNNING for {e} - not starting a second one.")
        return ALREADY_RUNNING
    finally:
        keepawake.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
