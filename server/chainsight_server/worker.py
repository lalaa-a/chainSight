"""Worker process: `python -m chainsight_server.worker` (backend-design §2)."""

import asyncio
import logging
import os
import signal
import socket

from .db.engine import create_engine
from .jobs.runner import Runner
from .settings import get_settings


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    engine = create_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    runner = Runner(engine, settings, f"{socket.gethostname()}-{os.getpid()}")
    logging.getLogger(__name__).info("worker %s started", runner.worker_id)
    try:
        await runner.run_forever(stop)  # a job in progress finishes before the loop exits
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
