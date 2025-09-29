import os
import time
import statistics
from typing import List

from pynamo_models import ConversationItem


def millis() -> int:
    return int(time.time() * 1000)


def run_and_collect(fn, iterations: int = 10) -> List[int]:
    times = []
    for _ in range(iterations):
        t0 = millis()
        fn()
        times.append(millis() - t0)
    return times


def stats(arr: List[int]) -> dict:
    return {
        "min": min(arr),
        "p50": statistics.median(arr),
        "avg": round(sum(arr) / len(arr), 2),
        "p95": sorted(arr)[max(0, int(len(arr) * 0.95) - 1)],
        "max": max(arr),
    }


def bench(table: str, tenant: str, conv: str, user: str, start_iso: str, end_iso: str, out_path: str) -> None:
    # PynamoDB uses model Meta.table_name; ensure it matches desired table
    ConversationItem.Meta.table_name = table

    def get_messages():
        pk = f"TENANT::{tenant}::CONV::{conv}"
        # Oldest first
        list(ConversationItem.query(pk, ConversationItem.SK.startswith("MSG::"), scan_index_forward=True))

    def get_last():
        pk = f"TENANT::{tenant}::CONV::{conv}"
        list(ConversationItem.query(pk, ConversationItem.SK.startswith("MSG::"), scan_index_forward=False, limit=10))

    def get_paged():
        pk = f"TENANT::{tenant}::CONV::{conv}"
        it = ConversationItem.query(pk, ConversationItem.SK.startswith("MSG::"), scan_index_forward=True, limit=10)
        # consume one page
        list(it)

    def list_by_user():
        gpk = f"TENANT::{tenant}::USER::{user}"
        list(ConversationItem.gsi1.query(gpk, ConversationItem.GSI1SK.between(start_iso, end_iso), scan_index_forward=False))

    def list_by_tenant():
        gpk = f"TENANT::{tenant}"
        list(ConversationItem.gsi2.query(gpk, ConversationItem.GSI2SK.between(start_iso, end_iso), scan_index_forward=False))

    def filter_conversations():
        # Scan META items, filter status and archived
        list(ConversationItem.scan((ConversationItem.SK == "META") & (ConversationItem.status == "open") & (ConversationItem.archived == 0), limit=50))

    ops = {
        "get_messages": get_messages,
        "get_last": get_last,
        "get_paged": get_paged,
        "list_by_user": list_by_user,
        "list_by_tenant": list_by_tenant,
        "filter_conversations": filter_conversations,
    }

    results = {name: run_and_collect(fn) for name, fn in ops.items()}

    lines = []
    lines.append("## PynamoDB Read Operations Benchmark (10 runs each)\n")
    lines.append("")
    lines.append("| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for op, arr in results.items():
        st = stats(arr)
        lines.append(f"| {op} | {st['min']} | {st['p50']} | {st['avg']} | {st['p95']} | {st['max']} |")
    lines.append("")
    lines.append("### Raw runs (ms)")
    for op, arr in results.items():
        lines.append("")
        lines.append(f"#### {op}")
        lines.append("")
        lines.append("Runs: " + ", ".join(str(x) for x in arr))

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    bench(
        table=os.getenv("BENCH_TABLE", "chat-runtime-dev"),
        tenant=os.getenv("BENCH_TENANT", "t2"),
        conv=os.getenv("BENCH_CONV", "c2"),
        user=os.getenv("BENCH_USER", "u2"),
        start_iso=os.getenv("BENCH_START", "2025-09-29T00:00:00.000Z"),
        end_iso=os.getenv("BENCH_END", "2025-09-30T00:00:00.000Z"),
        out_path=os.getenv("BENCH_OUT", "docs/perf_read_ops_pynamodb.md"),
    )
