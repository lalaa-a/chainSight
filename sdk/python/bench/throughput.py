"""Exporter throughput (testing-strategy §6): are events lost when calls wait, as real ones do?

``overhead.py`` calls in a loop that never waits, so the exporter thread is starved of the GIL and the queue
overflows. Here ``--threads`` callers share the process and the tool takes ``--wait-ms`` per call, during which
the GIL is free. Reports the event rate, the events dropped and the longest queue seen (bound: 10 000).

    uv run python bench/throughput.py [--threads 8] [--wait-ms 2] [--n 12000]
"""

import argparse
import sys
import threading
import time

import httpx
from overhead import TOKEN, ingest, instrumented_tool

import chainsight as cs
import chainsight.tool as cst


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--wait-ms", type=float, default=2.0)
    ap.add_argument("--n", type=int, default=12_000, help="calls in all")
    args = ap.parse_args()

    def tool(request: httpx.Request) -> httpx.Response:
        if args.wait_ms:
            time.sleep(args.wait_ms / 1000)
        return instrumented_tool(request)

    transport = ingest("ok")
    cs.init(api_key="csk_agent_bench", agent="bench-agent", ingest_url="http://ingest", transport=transport)
    cst.init(api_key="csk_tool_bench", tool="noop-tool", ingest_url="http://ingest", transport=transport)
    exporter = cs.agent._client.exporter
    longest = [0] * args.threads

    def caller(index: int) -> None:
        client = cs.http_client(transport=httpx.MockTransport(tool), base_url="http://tool",
                                headers={"Authorization": f"Bearer {TOKEN}"})  # fmt: skip
        with cs.start_run(principal="bench", entry_operation="noop.get", credential=TOKEN):
            for i in range(args.n // args.threads):
                with cs.step("noop-tool", "noop.get"):
                    client.get("/noop").raise_for_status()
                if i % 20 == 0:
                    longest[index] = max(longest[index], len(exporter._queue))

    threads = [threading.Thread(target=caller, args=(i,)) for i in range(args.threads)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - start
    dropped = exporter.dropped
    cs.shutdown()
    cst.shutdown()
    print(f"{args.threads} threads, {args.wait_ms:g} ms per call: {2 * args.n / elapsed:.0f} agent events/s for "
          f"{elapsed:.1f} s, {dropped} dropped, longest queue {max(longest)}")  # fmt: skip
    return 1 if dropped else 0


if __name__ == "__main__":
    sys.exit(main())
