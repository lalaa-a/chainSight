"""Overhead benchmark (testing-strategy §6): what instrumentation adds to one agent-to-tool call.

One call is a GET from the agent to a local no-op tool, both in this process over an in-memory transport:

- plain: a bare ``httpx.Client`` and a bare handler;
- instrumented: ``cs.step`` + ``cs.http_client`` on the agent side, ``cst.invocation`` on the tool side, with both
  exporters flushing in the background to a local ingest (``--ingest ok``) or to one that refuses connections
  (``--ingest down``).

Plain and instrumented calls alternate, so drift (CPU frequency, GC, other load) hits both alike. The delta
percentiles are of instrumented minus plain, pair by pair. Pass: p95 delta < 1 ms.

What the delta covers: the work on the calling thread (context, fingerprint lookup, event build, enqueue). The
exporter thread's encoding and gzip compete for the GIL with both arms alike, so they show in the spread and the
maxima rather than in the delta. With ``--ingest down`` the config never loads, so no event is encoded at all.

    uv run python bench/overhead.py [--n 10000] [--warmup 1000] [--ingest ok|down] [--json] [--samples FILE]
"""

import argparse
import base64
import json
import os
import platform
import statistics
import subprocess
import sys
import time

import httpx

import chainsight as cs
import chainsight.tool as cst

TOKEN = "eyJhbGciOiJub25lIn0.eyJzY29wZSI6Im5vb3A6cmVhZCJ9."  # {"scope": "noop:read"}, unsigned
CONFIG = {"project": "bench", "fingerprint_salt": base64.b64encode(b"s" * 32).decode(), "salt_epoch": 1,
          "limits": {"max_batch_events": 500, "max_batch_bytes_gzip": 524288, "max_event_bytes": 16384}}  # fmt: skip


def ingest(mode: str) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if mode == "down":
            raise httpx.ConnectError("connection refused")
        if request.url.path == "/v1/sdk/config":
            return httpx.Response(200, json=CONFIG)
        if request.method == "PUT":  # the tool manifest
            return httpx.Response(200, json={})
        return httpx.Response(202, json={"accepted": 0, "duplicates": 0, "rejected": []})

    return httpx.MockTransport(handle)


@cst.operation("noop.get", requires=["noop:read"], effect="none", idempotent=True)
def noop() -> dict:
    return {"ok": True}


def plain_tool(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=noop())


def instrumented_tool(request: httpx.Request) -> httpx.Response:
    with cst.invocation(request.headers, operation="noop.get") as call:
        call.status = 200
        return httpx.Response(200, json=noop())


def machine() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                timeout=5).stdout.strip() or None  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        commit = None
    try:
        memory_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (AttributeError, ValueError, OSError):
        memory_gb = None
    load = round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None
    return {"python": platform.python_version(), "impl": platform.python_implementation(),
            "os": f"{platform.system()} {platform.release()}", "cpu": platform.processor() or platform.machine(),
            "cpus": os.cpu_count(), "memory_gb": memory_gb, "load_1m": load,
            "sdk": cs.__version__, "commit": commit}  # fmt: skip


def percentile(sorted_values: list[float], q: float) -> float:
    return sorted_values[min(len(sorted_values) - 1, round(q * (len(sorted_values) - 1)))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--n", type=int, default=10_000)
    ap.add_argument("--warmup", type=int, default=1_000)
    ap.add_argument("--ingest", choices=["ok", "down"], default="ok")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--samples", help="write the raw per-call pairs (plain_ms,instrumented_ms) to this CSV")
    args = ap.parse_args()

    transport = ingest(args.ingest)
    cs.init(api_key="csk_agent_bench", agent="bench-agent", ingest_url="http://ingest", transport=transport)
    cst.init(api_key="csk_tool_bench", tool="noop-tool", ingest_url="http://ingest", transport=transport)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    plain = httpx.Client(transport=httpx.MockTransport(plain_tool), base_url="http://tool", headers=auth)
    instrumented = cs.http_client(transport=httpx.MockTransport(instrumented_tool), base_url="http://tool",
                                  headers=auth)  # fmt: skip

    def call_plain() -> float:
        t0 = time.perf_counter()
        plain.get("/noop").raise_for_status()
        return time.perf_counter() - t0

    def call_instrumented() -> float:
        t0 = time.perf_counter()
        with cs.step("noop-tool", "noop.get"):
            instrumented.get("/noop").raise_for_status()
        return time.perf_counter() - t0

    deltas: list[float] = []
    base: list[float] = []
    pairs: list[tuple[float, float]] = []
    with cs.start_run(principal="bench", entry_operation="noop.get", credential=TOKEN):
        for i in range(args.warmup + args.n):
            # Alternate which goes first, so neither always runs on a warm cache.
            if i % 2:
                p, s = call_plain(), call_instrumented()
            else:
                s, p = call_instrumented(), call_plain()
            if i >= args.warmup:
                deltas.append((s - p) * 1000)
                base.append(p * 1000)
                pairs.append((p * 1000, s * 1000))
        cs.claim("completed")
    # Events lost to a full queue. Calls in a tight loop make events faster than one exporter ships them, so a
    # few drop even with ingest up; with ingest down every event past the queue drops (and none is encoded).
    dropped = {"agent": cs.agent._client.exporter.dropped if cs.agent._client else None,
               "tool": cst._client.exporter.dropped if cst._client and cst._client.exporter else None}  # fmt: skip
    cs.shutdown()
    cst.shutdown()

    deltas.sort()
    result = {
        "n": args.n, "warmup": args.warmup, "ingest": args.ingest,
        "delta_ms": {"p50": percentile(deltas, 0.50), "p95": percentile(deltas, 0.95),
                     "p99": percentile(deltas, 0.99), "max": deltas[-1], "std": statistics.pstdev(deltas)},
        "plain_ms_p50": statistics.median(base),
        "events_dropped": dropped,
        "machine": machine(),
    }  # fmt: skip
    result["pass"] = result["delta_ms"]["p95"] < 1.0
    if args.samples:
        with open(args.samples, "w") as f:
            f.write("plain_ms,instrumented_ms\n")
            f.writelines(f"{p:.6f},{i:.6f}\n" for p, i in pairs)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        d = result["delta_ms"]
        print(f"overhead per call, ingest {args.ingest}, n={args.n} after {args.warmup} warm-up")
        print(f"  delta ms  p50 {d['p50']:.3f}  p95 {d['p95']:.3f}  p99 {d['p99']:.3f}  max {d['max']:.3f}"
              f"  std {d['std']:.3f}")  # fmt: skip
        print(f"  plain call p50 {result['plain_ms_p50']:.3f} ms; events dropped {dropped}")
        m = result["machine"]
        print(f"  {m['impl']} {m['python']} on {m['os']}, {m['cpu']}, {m['cpus']} CPUs, {m['memory_gb']} GB,"
              f" load {m['load_1m']}; chainsight {m['sdk']} at {m['commit']}")  # fmt: skip
        print("  PASS (p95 < 1 ms)" if result["pass"] else "  FAIL (p95 >= 1 ms)")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
