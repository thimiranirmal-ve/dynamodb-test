import argparse
import os
import sys
import time
import uuid
import random
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Tuple

import boto3
from botocore.exceptions import ClientError

from connect import build_session


def wait_for_table_active(dynamodb_client, table_name: str, poll_seconds: float = 2.0, timeout_seconds: int = 600) -> None:
    """Wait until the DynamoDB table is ACTIVE or raise on timeout."""
    deadline = time.time() + timeout_seconds
    last_status = None
    while time.time() < deadline:
        try:
            resp = dynamodb_client.describe_table(TableName=table_name)
            status = resp.get("Table", {}).get("TableStatus")
            if status != last_status:
                print(f"Table '{table_name}' status: {status}")
                last_status = status
            if status == "ACTIVE":
                return
        except ClientError as e:
            err = e.response.get("Error", {})
            code = err.get("Code")
            if code in {"ResourceNotFoundException"}:
                # Table not yet created
                pass
            else:
                raise
        time.sleep(poll_seconds)
    raise TimeoutError(f"Timed out waiting for table '{table_name}' to become ACTIVE")


def create_table(
    dynamodb_client,
    table_name: str,
    enable_streams: bool = True,
    stream_view_type: str = "NEW_AND_OLD_IMAGES",
    enable_pitr: bool = True,
    enable_ttl: bool = False,
    ttl_attribute: str = "ttl_epoch",
) -> None:
    """Create the DynamoDB table with PK/SK, on-demand billing, optional streams, PITR, TTL."""

    print(f"Creating table '{table_name}' (on-demand, PK=PK, SK=SK)...")
    params = {
        "TableName": table_name,
        "AttributeDefinitions": [
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ],
        "KeySchema": [
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        "BillingMode": "PAY_PER_REQUEST",
    }
    if enable_streams:
        params["StreamSpecification"] = {
            "StreamEnabled": True,
            "StreamViewType": stream_view_type,
        }

    try:
        dynamodb_client.create_table(**params)
    except ClientError as e:
        err = e.response.get("Error", {})
        if err.get("Code") == "ResourceInUseException":
            print(f"Table '{table_name}' already exists. Skipping create.")
        else:
            raise

    wait_for_table_active(dynamodb_client, table_name)

    if enable_pitr:
        print("Enabling Point-in-time recovery (PITR)...")
        ensure_pitr_enabled(dynamodb_client, table_name)

    if enable_ttl:
        print(f"Enabling TTL on attribute '{ttl_attribute}'...")
        try:
            dynamodb_client.update_time_to_live(
                TableName=table_name,
                TimeToLiveSpecification={"Enabled": True, "AttributeName": ttl_attribute},
            )
        except ClientError as e:
            err = e.response.get("Error", {})
            # If TTL is already enabled or enabling in-progress, continue
            if err.get("Code") not in {"ValidationException"}:
                # Let other errors bubble up
                raise


def ensure_pitr_enabled(dynamodb_client, table_name: str, timeout_seconds: int = 600, poll_seconds: float = 3.0) -> None:
    """Enable PITR and wait until status is ENABLED, handling transient enabling states."""
    deadline = time.time() + timeout_seconds
    def try_enable() -> None:
        try:
            dynamodb_client.update_continuous_backups(
                TableName=table_name, PointInTimeRecoverySpecification={"PointInTimeRecoveryEnabled": True}
            )
        except ClientError as e:
            err = e.response.get("Error", {})
            code = err.get("Code")
            # If backups are currently being enabled, we'll just wait below
            if code not in {"ContinuousBackupsUnavailableException", "ValidationException"}:
                raise

    try_enable()
    last_status = None
    while time.time() < deadline:
        try:
            desc = dynamodb_client.describe_continuous_backups(TableName=table_name)
            cbd = desc.get("ContinuousBackupsDescription", {})
            pitr = cbd.get("PointInTimeRecoveryDescription", {})
            status = pitr.get("PointInTimeRecoveryStatus")
            if status != last_status:
                print(f"PITR status: {status}")
                last_status = status
            if status == "ENABLED":
                return
            if status in {"DISABLED", None}:
                # Try enabling again
                try_enable()
        except ClientError:
            # If describe fails transiently, keep trying
            pass
        time.sleep(poll_seconds)
    raise TimeoutError(f"Timed out enabling PITR on table '{table_name}'")


def random_iso_between(start_iso: str, end_iso: str) -> str:
    start_dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
    end_dt = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
    delta = end_dt - start_dt
    rnd = random.random()
    ts = start_dt + timedelta(seconds=rnd * delta.total_seconds())
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def seed_data(
    dynamodb_client,
    table_name: str,
    num_tenants: int,
    users_per_tenant: int,
    convs_per_user: int,
    messages_per_conv: int,
    start_iso: str,
    end_iso: str,
    title_prefix: str,
) -> None:
    print(
        {
            "seeding": {
                "tenants": num_tenants,
                "users_per_tenant": users_per_tenant,
                "convs_per_user": convs_per_user,
                "messages_per_conv": messages_per_conv,
            }
        }
    )
    for t_idx in range(1, num_tenants + 1):
        tenant_id = f"t{t_idx}"
        for u_idx in range(1, users_per_tenant + 1):
            user_id = f"u{u_idx}"
            for c_idx in range(1, convs_per_user + 1):
                # Make conversation id unique per user to avoid collisions within a tenant
                conv_id = f"{user_id}-c{c_idx}"
                created_at = random_iso_between(start_iso, end_iso)
                # META
                try:
                    insert_meta(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        creator_user_id=user_id,
                        title=f"{title_prefix} {tenant_id}-{user_id}-{conv_id}",
                        status="open",
                        archived=0,
                        force=False,
                        created_at_iso=created_at,
                    )
                except ClientError as e:
                    err = e.response.get("Error", {})
                    if err.get("Code") != "ConditionalCheckFailedException":
                        raise
                # messages
                for m_idx in range(messages_per_conv):
                    msg_time = random_iso_between(start_iso, end_iso)
                    insert_message(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        author_user_id=user_id,
                        role="user" if m_idx % 2 == 0 else "assistant",
                        content_text=f"Msg {m_idx} from {tenant_id}/{user_id}/{conv_id}",
                        created_at_iso=msg_time,
                    )


def seed_random(
    dynamodb_client,
    table_name: str,
    num_tenants: int,
    users_per_tenant: int,
    target_messages: int,
    min_convs_per_user: int,
    max_convs_per_user: int,
    min_pairs_per_conv: int,
    max_pairs_per_conv: int,
    start_iso: str,
    end_iso: str,
    title_prefix: str,
) -> None:
    print({
        "seed_random": {
            "tenants": num_tenants,
            "users_per_tenant": users_per_tenant,
            "target_messages": target_messages,
        }
    })
    total_messages = 0
    for t_idx in range(1, num_tenants + 1):
        tenant_id = f"t{t_idx}"
        for u_idx in range(1, users_per_tenant + 1):
            user_id = f"u{u_idx}"
            if total_messages >= target_messages:
                break
            conv_count = random.randint(min_convs_per_user, max_convs_per_user)
            for c_idx in range(1, conv_count + 1):
                if total_messages >= target_messages:
                    break
                conv_id = f"{user_id}-c{c_idx}"
                created_at = random_iso_between(start_iso, end_iso)
                try:
                    insert_meta(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        creator_user_id=user_id,
                        title=f"{title_prefix} {tenant_id}-{user_id}-{conv_id}",
                        status="open",
                        archived=0,
                        force=False,
                        created_at_iso=created_at,
                    )
                except ClientError as e:
                    err = e.response.get("Error", {})
                    if err.get("Code") != "ConditionalCheckFailedException":
                        raise
                pairs = random.randint(min_pairs_per_conv, max_pairs_per_conv)
                for p in range(pairs):
                    if total_messages >= target_messages:
                        break
                    # user message
                    msg_time_u = random_iso_between(start_iso, end_iso)
                    insert_message(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        author_user_id=user_id,
                        role="user",
                        content_text=f"u:{p}",
                        created_at_iso=msg_time_u,
                    )
                    total_messages += 1
                    if total_messages >= target_messages:
                        break
                    # assistant reply
                    msg_time_a = random_iso_between(start_iso, end_iso)
                    insert_message(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        author_user_id="ai",
                        role="assistant",
                        content_text=f"a:{p}",
                        created_at_iso=msg_time_a,
                    )
                    total_messages += 1
        if total_messages >= target_messages:
            break
    print({"seeded_messages": total_messages})

def bench_read_dataset(
    dynamodb_client,
    table_name: str,
    num_tenants: int,
    users_per_tenant: int,
    convs_per_user: int,
    start_iso: str,
    end_iso: str,
    iterations: int,
    out_path: str,
    plots_dir: str,
) -> None:
    import statistics
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def run_and_collect(fn, iters: int) -> list:
        vals = []
        for _ in range(iters):
            t0 = millis()
            fn()
            vals.append(millis() - t0)
        return vals

    # Sampling helpers
    def sample_tenant() -> str:
        return f"t{random.randint(1, num_tenants)}"

    def sample_user() -> str:
        return f"u{random.randint(1, users_per_tenant)}"

    def sample_conv_for_user(user_id: str) -> str:
        # Conversations were seeded as "<user>-c<idx>"
        return f"{user_id}-c{random.randint(1, convs_per_user)}"

    # Define callable ops selecting random keys each run
    def op_get_messages():
        tenant = sample_tenant()
        user = sample_user()
        conv = sample_conv_for_user(user)
        query_messages(dynamodb_client, table_name, tenant, conv, limit=None, scan_forward=True)

    def op_get_last():
        tenant = sample_tenant()
        user = sample_user()
        conv = sample_conv_for_user(user)
        query_messages(dynamodb_client, table_name, tenant, conv, limit=10, scan_forward=False)

    def op_get_paged():
        tenant = sample_tenant()
        user = sample_user()
        conv = sample_conv_for_user(user)
        query_messages(dynamodb_client, table_name, tenant, conv, limit=10, scan_forward=True)

    def op_list_by_user():
        tenant = sample_tenant()
        user = sample_user()
        list_conversations_by_user_with_timing(
            dynamodb_client, table_name, tenant, user, start_iso, end_iso
        )

    def op_list_by_tenant():
        tenant = sample_tenant()
        list_conversations_by_tenant_with_timing(
            dynamodb_client, table_name, tenant, start_iso, end_iso
        )

    def op_filter_conversations():
        filter_conversations_with_timing(
            dynamodb_client, table_name, tenant_id=sample_tenant(), status="open", archived=0, contains_title=None, limit=50
        )

    ops = {
        "get_messages": op_get_messages,
        "get_last": op_get_last,
        "get_paged": op_get_paged,
        "list_by_user": op_list_by_user,
        "list_by_tenant": op_list_by_tenant,
        "filter_conversations": op_filter_conversations,
    }

    results = {name: run_and_collect(fn, iterations) for name, fn in ops.items()}

    # Write markdown and save plots
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    os.makedirs(plots_dir, exist_ok=True)

    def statline(arr: list) -> Tuple[int, float, float, int, int]:
        p50 = statistics.median(arr)
        avg = round(sum(arr) / len(arr), 2)
        p95 = sorted(arr)[max(0, int(len(arr) * 0.95) - 1)]
        return min(arr), p50, avg, p95, max(arr)

    lines = []
    lines.append("## Read Ops Benchmark on Seeded Dataset (20 runs/op)\n")
    lines.append("")
    lines.append("| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for op, arr in results.items():
        mn, p50, avg, p95, mx = statline(arr)
        lines.append(f"| {op} | {mn} | {p50} | {avg} | {p95} | {mx} |")
        # Plot
        plt.figure(figsize=(6, 3))
        plt.plot(arr, marker='o', linestyle='-')
        plt.title(f"{op} (ms)")
        plt.xlabel("run")
        plt.ylabel("ms")
        plot_path = os.path.join(plots_dir, f"{op}.png")
        plt.tight_layout()
        plt.savefig(plot_path)
        plt.close()
        lines.append(f"![]({plot_path})")

    lines.append("")
    lines.append("### Raw runs (ms)")
    for op, arr in results.items():
        lines.append("")
        lines.append(f"#### {op}")
        lines.append("")
        lines.append("Runs: " + ", ".join(str(x) for x in arr))

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def bench_read_both(
    dynamodb_client,
    table_boto: str,
    table_orm: str,
    num_tenants: int,
    users_per_tenant: int,
    convs_per_user: int,
    start_iso: str,
    end_iso: str,
    iterations: int,
    out_path: str,
    plots_dir: str,
) -> None:
    import statistics
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def sample_tenant() -> str:
        return f"t{random.randint(1, num_tenants)}"

    def sample_user() -> str:
        return f"u{random.randint(1, users_per_tenant)}"

    def sample_conv_for_user(user_id: str) -> str:
        return f"{user_id}-c{random.randint(1, convs_per_user)}"

    def run_read_ops(table_name: str) -> dict[str, list[int]]:
        def run_and_collect(fn, iters: int) -> list:
            vals = []
            for _ in range(iters):
                t0 = millis()
                fn()
                vals.append(millis() - t0)
            return vals

        def op_get_messages():
            tenant = sample_tenant()
            user = sample_user()
            conv = sample_conv_for_user(user)
            query_messages(dynamodb_client, table_name, tenant, conv, limit=None, scan_forward=True)

        def op_get_last():
            tenant = sample_tenant()
            user = sample_user()
            conv = sample_conv_for_user(user)
            query_messages(dynamodb_client, table_name, tenant, conv, limit=10, scan_forward=False)

        def op_get_paged():
            tenant = sample_tenant()
            user = sample_user()
            conv = sample_conv_for_user(user)
            query_messages(dynamodb_client, table_name, tenant, conv, limit=10, scan_forward=True)

        def op_list_by_user():
            tenant = sample_tenant()
            user = sample_user()
            list_conversations_by_user_with_timing(
                dynamodb_client, table_name, tenant, user, start_iso, end_iso
            )

        def op_list_by_tenant():
            tenant = sample_tenant()
            list_conversations_by_tenant_with_timing(
                dynamodb_client, table_name, tenant, start_iso, end_iso
            )

        def op_filter_conversations():
            filter_conversations_with_timing(
                dynamodb_client, table_name, tenant_id=sample_tenant(), status="open", archived=0, contains_title=None, limit=50
            )

        ops = {
            "get_messages": op_get_messages,
            "get_last": op_get_last,
            "get_paged": op_get_paged,
            "list_by_user": op_list_by_user,
            "list_by_tenant": op_list_by_tenant,
            "filter_conversations": op_filter_conversations,
        }
        return {name: run_and_collect(fn, iterations) for name, fn in ops.items()}

    results_boto = run_read_ops(table_boto)
    results_orm = run_read_ops(table_orm)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    os.makedirs(plots_dir, exist_ok=True)

    def statline(arr: list) -> tuple[int, float, float, int, int]:
        p50 = statistics.median(arr)
        avg = round(sum(arr) / len(arr), 2)
        p95 = sorted(arr)[max(0, int(len(arr) * 0.95) - 1)]
        return min(arr), p50, avg, p95, max(arr)

    lines = []
    lines.append("## Read Ops Benchmark (boto3 vs PynamoDB)\n")
    lines.append("")
    lines.append("| Operation | impl | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for op in results_boto.keys():
        mn, p50, avg, p95, mx = statline(results_boto[op])
        lines.append(f"| {op} | boto3 | {mn} | {p50} | {avg} | {p95} | {mx} |")
        mn, p50, avg, p95, mx = statline(results_orm[op])
        lines.append(f"| {op} | pynamodb | {mn} | {p50} | {avg} | {p95} | {mx} |")

    # Overlay plots per op
    for op in results_boto.keys():
        plt.figure(figsize=(6, 3))
        plt.plot(results_boto[op], marker='o', linestyle='-', color='tab:blue', label='boto3')
        plt.plot(results_orm[op], marker='x', linestyle='--', color='tab:orange', label='pynamodb')
        plt.title(f"{op} (ms)")
        plt.xlabel("run")
        plt.ylabel("ms")
        plt.legend()
        plot_path = os.path.join(plots_dir, f"both_{op}.png")
        plt.tight_layout()
        plt.savefig(plot_path)
        plt.close()
        lines.append(f"![]({plot_path})")

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def clear_data(dynamodb_client, table_name: str, confirm: bool, progress_interval: int = 200) -> None:
    if not confirm:
        print("Refusing to clear data without --yes confirmation.", file=sys.stderr)
        sys.exit(10)
    print({"clearing_table": table_name})
    paginator = dynamodb_client.get_paginator("scan")
    deleted = 0
    scanned = 0
    for page in paginator.paginate(TableName=table_name, ProjectionExpression="PK, SK"):
        items = page.get("Items", [])
        scanned += len(items)
        for it in items:
            key = {"PK": it["PK"], "SK": it["SK"]}
            dynamodb_client.delete_item(TableName=table_name, Key=key)
            deleted += 1
            if deleted % progress_interval == 0:
                print({"deleted": deleted, "scanned": scanned})
    print({"deleted_total": deleted, "scanned_total": scanned})


def bench_insert_dataset(
    dynamodb_client,
    table_name: str,
    num_tenants: int,
    users_per_tenant: int,
    convs_per_user: int,
    messages_per_conv: int,
    start_iso: str,
    end_iso: str,
    out_path: str,
) -> None:
    import statistics
    from pynamo_models import ConversationItem

    ConversationItem.Meta.table_name = table_name

    def record(times: list, fn) -> None:
        t0 = millis()
        fn()
        times.append(millis() - t0)

    boto_meta_ms: list[int] = []
    boto_msg_ms: list[int] = []
    orm_meta_ms: list[int] = []
    orm_msg_ms: list[int] = []

    half = num_tenants // 2

    # Boto3 half
    for t_idx in range(1, half + 1):
        tenant_id = f"t{t_idx}"
        for u_idx in range(1, users_per_tenant + 1):
            user_id = f"u{u_idx}"
            for c_idx in range(1, convs_per_user + 1):
                conv_id = f"{user_id}-c{c_idx}"
                created_at = random_iso_between(start_iso, end_iso)
                record(
                    boto_meta_ms,
                    lambda: insert_meta(
                        dynamodb_client,
                        table_name=table_name,
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        creator_user_id=user_id,
                        title=f"Chat {tenant_id}-{user_id}-{conv_id}",
                        status="open",
                        archived=0,
                        force=False,
                        created_at_iso=created_at,
                    ),
                )
                for m_idx in range(messages_per_conv):
                    msg_time = random_iso_between(start_iso, end_iso)
                    record(
                        boto_msg_ms,
                        lambda: insert_message(
                            dynamodb_client,
                            table_name=table_name,
                            tenant_id=tenant_id,
                            conversation_id=conv_id,
                            author_user_id=user_id if m_idx % 2 == 0 else "ai",
                            role="user" if m_idx % 2 == 0 else "assistant",
                            content_text=f"Msg {m_idx}",
                            created_at_iso=msg_time,
                        ),
                    )

    # ORM half
    for t_idx in range(half + 1, num_tenants + 1):
        tenant_id = f"t{t_idx}"
        for u_idx in range(1, users_per_tenant + 1):
            user_id = f"u{u_idx}"
            for c_idx in range(1, convs_per_user + 1):
                conv_id = f"{user_id}-c{c_idx}"
                created_at = random_iso_between(start_iso, end_iso)
                meta_item = ConversationItem(
                    PK=f"TENANT::{tenant_id}::CONV::{conv_id}",
                    SK="META",
                    tenant_id=tenant_id,
                    conversation_id=conv_id,
                    title=f"Chat {tenant_id}-{user_id}-{conv_id}",
                    status="open",
                    archived=0,
                    created_at=created_at,
                    modified_at=created_at,
                    last_activity_ts=created_at,
                    creator_user_id=user_id,
                    GSI1PK=f"TENANT::{tenant_id}::USER::{user_id}",
                    GSI1SK=f"{created_at}::CONV::{conv_id}",
                    GSI2PK=f"TENANT::{tenant_id}",
                    GSI2SK=f"{created_at}::CONV::{conv_id}::USER::{user_id}",
                )
                record(orm_meta_ms, lambda: meta_item.save())
                for m_idx in range(messages_per_conv):
                    msg_time = random_iso_between(start_iso, end_iso)
                    msg = ConversationItem(
                        PK=f"TENANT::{tenant_id}::CONV::{conv_id}",
                        SK=f"MSG::{msg_time}::{uuid.uuid4().hex.upper()}",
                        tenant_id=tenant_id,
                        conversation_id=conv_id,
                        message_id=str(m_idx),
                        role="user" if m_idx % 2 == 0 else "assistant",
                        author_user_id=user_id if m_idx % 2 == 0 else "ai",
                        content=ConversationItem.ContentMap(text=f"Msg {m_idx}"),
                        created_at=msg_time,
                        archived=0,
                    )
                    record(orm_msg_ms, lambda: msg.save())

    def stat(arr: list[int]) -> dict:
        return {
            "count": len(arr),
            "min": min(arr) if arr else None,
            "p50": statistics.median(arr) if arr else None,
            "avg": round(sum(arr) / len(arr), 2) if arr else None,
            "p95": sorted(arr)[max(0, int(len(arr) * 0.95) - 1)] if arr else None,
            "max": max(arr) if arr else None,
        }

    lines = []
    lines.append("## Insert Benchmark on Dataset (half boto3, half PynamoDB)\n")
    lines.append("")
    lines.append("### Boto3")
    lines.append(f"- META inserts: {stat(boto_meta_ms)}")
    lines.append(f"- MESSAGE inserts: {stat(boto_msg_ms)}")
    lines.append("")
    lines.append("### PynamoDB")
    lines.append(f"- META inserts: {stat(orm_meta_ms)}")
    lines.append(f"- MESSAGE inserts: {stat(orm_msg_ms)}")
    lines.append("")
    lines.append("### Raw (ms)")
    lines.append(f"- boto3_meta: {', '.join(str(x) for x in boto_meta_ms)}")
    lines.append(f"- boto3_msg: {', '.join(str(x) for x in boto_msg_ms)}")
    lines.append(f"- orm_meta: {', '.join(str(x) for x in orm_meta_ms)}")
    lines.append(f"- orm_msg: {', '.join(str(x) for x in orm_msg_ms)}")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def add_gsis(dynamodb_client, table_name: str) -> None:
    """Add GSI1 and GSI2 sequentially with Include projection and wait for ACTIVE."""
    include_attrs_gsi1: List[str] = [
        "title",
        "status",
        "archived",
        "created_at",
        "last_activity_ts",
        "conversation_id",
    ]
    include_attrs_gsi2: List[str] = include_attrs_gsi1 + ["creator_user_id"]

    def gsi_exists(index_name: str) -> bool:
        desc = dynamodb_client.describe_table(TableName=table_name)
        for g in (desc.get("Table", {}).get("GlobalSecondaryIndexes", []) or []):
            if g.get("IndexName") == index_name:
                return True
        return False

    def wait_for_gsi_active(index_name: str, timeout_seconds: int = 1800, poll_seconds: float = 5.0) -> None:
        deadline = time.time() + timeout_seconds
        last_status = None
        while time.time() < deadline:
            desc = dynamodb_client.describe_table(TableName=table_name)
            gsi_map = {g.get("IndexName"): g for g in (desc.get("Table", {}).get("GlobalSecondaryIndexes", []) or [])}
            g = gsi_map.get(index_name)
            status = g.get("IndexStatus") if g else None
            if status != last_status:
                print(f"{index_name} status: {status}")
                last_status = status
            if status == "ACTIVE":
                return
            time.sleep(poll_seconds)
        raise TimeoutError(f"Timed out waiting for {index_name} to become ACTIVE")

    def create_single_gsi(index_name: str, pk_attr: str, sk_attr: str, include_attrs: List[str]) -> None:
        print(f"Ensuring {index_name} exists...")
        if gsi_exists(index_name):
            print(f"{index_name} already exists. Skipping create.")
            return
        backoff = 2.0
        while True:
            try:
                dynamodb_client.update_table(
                    TableName=table_name,
                    AttributeDefinitions=[
                        {"AttributeName": pk_attr, "AttributeType": "S"},
                        {"AttributeName": sk_attr, "AttributeType": "S"},
                    ],
                    GlobalSecondaryIndexUpdates=[
                        {
                            "Create": {
                                "IndexName": index_name,
                                "KeySchema": [
                                    {"AttributeName": pk_attr, "KeyType": "HASH"},
                                    {"AttributeName": sk_attr, "KeyType": "RANGE"},
                                ],
                                "Projection": {
                                    "ProjectionType": "INCLUDE",
                                    "NonKeyAttributes": include_attrs,
                                },
                            }
                        }
                    ],
                )
                break
            except ClientError as e:
                err = e.response.get("Error", {})
                code = err.get("Code")
                if code in {"ResourceInUseException"}:
                    # Possibly already exists or table/index being updated
                    print(f"{index_name}: ResourceInUseException, rechecking existence...")
                    if gsi_exists(index_name):
                        return
                if code in {"LimitExceededException"}:
                    print(f"{index_name}: LimitExceeded, retrying in {backoff:.1f}s...")
                    time.sleep(backoff)
                    backoff = min(backoff * 1.7, 30.0)
                    continue
                raise
        wait_for_gsi_active(index_name)

    # Create GSIs sequentially
    create_single_gsi("GSI1", "GSI1PK", "GSI1SK", include_attrs_gsi1)
    create_single_gsi("GSI2", "GSI2PK", "GSI2SK", include_attrs_gsi2)
    print("All GSIs ensured and ACTIVE.")


def iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def insert_meta(
    dynamodb_client,
    table_name: str,
    tenant_id: str = "t1",
    conversation_id: str = "c1",
    creator_user_id: str = "u1",
    title: str = "Onboarding chat",
    status: str = "open",
    archived: int = 0,
    force: bool = False,
    created_at_iso: Optional[str] = None,
) -> None:
    created_at = created_at_iso or iso_now()
    item = {
        "PK": {"S": f"TENANT::{tenant_id}::CONV::{conversation_id}"},
        "SK": {"S": "META"},
        "tenant_id": {"S": tenant_id},
        "conversation_id": {"S": conversation_id},
        "title": {"S": title},
        "status": {"S": status},
        "archived": {"N": str(archived)},
        "created_at": {"S": created_at},
        "created_by": {"N": "123"},
        "modified_at": {"S": created_at},
        "modified_by": {"N": "123"},
        "last_activity_ts": {"S": created_at},
        "metadata": {"M": {"topic": {"S": "welcome"}}},
        "creator_user_id": {"S": creator_user_id},
        "GSI1PK": {"S": f"TENANT::{tenant_id}::USER::{creator_user_id}"},
        "GSI1SK": {"S": f"{created_at}::CONV::{conversation_id}"},
        "GSI2PK": {"S": f"TENANT::{tenant_id}"},
        "GSI2SK": {"S": f"{created_at}::CONV::{conversation_id}::USER::{creator_user_id}"},
    }

    kwargs = {
        "TableName": table_name,
        "Item": item,
    }
    if not force:
        kwargs["ConditionExpression"] = "attribute_not_exists(PK) AND attribute_not_exists(SK)"

    print(f"Inserting META item for conversation '{conversation_id}' (tenant '{tenant_id}')...")
    try:
        dynamodb_client.put_item(**kwargs)
    except ClientError as e:
        err = e.response.get("Error", {})
        if err.get("Code") == "ConditionalCheckFailedException":
            print("META item already exists. Skipping (use --force to overwrite).")
        else:
            raise


def insert_message(
    dynamodb_client,
    table_name: str,
    tenant_id: str = "t1",
    conversation_id: str = "c1",
    author_user_id: str = "u1",
    role: str = "user",
    content_text: str = "Hi, I need help.",
    created_at_iso: Optional[str] = None,
    message_id: Optional[str] = None,
) -> None:
    created_at = created_at_iso or iso_now()
    generated_message_id = message_id or uuid.uuid4().hex.upper()
    item = {
        "PK": {"S": f"TENANT::{tenant_id}::CONV::{conversation_id}"},
        "SK": {"S": f"MSG::{created_at}::{generated_message_id}"},
        "tenant_id": {"S": tenant_id},
        "conversation_id": {"S": conversation_id},
        "message_id": {"S": generated_message_id},
        "role": {"S": role},
        "author_user_id": {"S": author_user_id},
        "content": {"M": {"text": {"S": content_text}}},
        "created_at": {"S": created_at},
        "created_by": {"N": "123"},
        "modified_at": {"NULL": True},
        "modified_by": {"NULL": True},
        "feedback": {"NULL": True},
        "like": {"N": "0"},
        "archived": {"N": "0"},
        "metadata": {"M": {"ip": {"S": "203.0.113.10"}}},
    }

    print(f"Inserting MESSAGE item into conversation '{conversation_id}'...")
    dynamodb_client.put_item(TableName=table_name, Item=item)


def build_client(explicit_profile: Optional[str], explicit_region: Optional[str]):
    session = build_session(explicit_profile, explicit_region)
    return session.client("dynamodb", region_name=session.region_name)


def millis() -> int:
    return int(time.time() * 1000)


def create_conversation_with_timing(dynamodb_client, table_name: str, tenant_id: str, conv_id: str, creator_user_id: str, title: str) -> None:
    start = millis()
    insert_meta(
        dynamodb_client,
        table_name=table_name,
        tenant_id=tenant_id,
        conversation_id=conv_id,
        creator_user_id=creator_user_id,
        title=title,
    )
    print({"op": "create_conversation", "ms": millis() - start})


def append_message_with_timing(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    conv_id: str,
    author_user_id: str,
    role: str,
    text: str,
) -> None:
    start = millis()
    insert_message(
        dynamodb_client,
        table_name=table_name,
        tenant_id=tenant_id,
        conversation_id=conv_id,
        author_user_id=author_user_id,
        role=role,
        content_text=text,
    )
    print({"op": "append_message", "ms": millis() - start})


def query_messages(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    conv_id: str,
    limit: Optional[int] = None,
    scan_forward: bool = True,
    exclusive_start_key: Optional[dict] = None,
):
    pk = f"TENANT::{tenant_id}::CONV::{conv_id}"
    key_cond = "PK = :pk AND begins_with(SK, :prefix)"
    expr_vals = {":pk": {"S": pk}, ":prefix": {"S": "MSG::"}}
    params = {
        "TableName": table_name,
        "KeyConditionExpression": key_cond,
        "ExpressionAttributeValues": expr_vals,
        "ScanIndexForward": scan_forward,
    }
    if limit is not None:
        params["Limit"] = int(limit)
    if exclusive_start_key is not None:
        params["ExclusiveStartKey"] = exclusive_start_key
    return dynamodb_client.query(**params)


def build_messages_query_params(
    table_name: str,
    tenant_id: str,
    conv_id: str,
    limit: Optional[int] = None,
    scan_forward: bool = True,
    exclusive_start_key: Optional[dict] = None,
) -> dict:
    pk = f"TENANT::{tenant_id}::CONV::{conv_id}"
    key_cond = "PK = :pk AND begins_with(SK, :prefix)"
    expr_vals = {":pk": {"S": pk}, ":prefix": {"S": "MSG::"}}
    params = {
        "TableName": table_name,
        "KeyConditionExpression": key_cond,
        "ExpressionAttributeValues": expr_vals,
        "ScanIndexForward": scan_forward,
    }
    if limit is not None:
        params["Limit"] = int(limit)
    if exclusive_start_key is not None:
        params["ExclusiveStartKey"] = exclusive_start_key
    return params


def get_messages_with_timing(dynamodb_client, table_name: str, tenant_id: str, conv_id: str, limit: Optional[int], scan_forward: bool) -> None:
    params = build_messages_query_params(table_name, tenant_id, conv_id, limit=limit, scan_forward=scan_forward)
    start = millis()
    resp = dynamodb_client.query(**params)
    ms = millis() - start
    items = resp.get("Items", [])
    print({"op": "get_messages", "count": len(items), "ms": ms})


def get_last_n_with_timing(dynamodb_client, table_name: str, tenant_id: str, conv_id: str, n: int) -> None:
    # newest first => ScanIndexForward=False
    params = build_messages_query_params(table_name, tenant_id, conv_id, limit=n, scan_forward=False)
    start = millis()
    resp = dynamodb_client.query(**params)
    ms = millis() - start
    items = resp.get("Items", [])
    print({"op": "get_last_n", "count": len(items), "ms": ms})


def get_paged_with_timing(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    conv_id: str,
    page_size: int,
    pages: int,
    scan_forward: bool,
) -> None:
    ms_total = 0
    last_evaluated_key = None
    total = 0
    for _ in range(max(1, pages)):
        params = build_messages_query_params(
            table_name,
            tenant_id,
            conv_id,
            limit=page_size,
            scan_forward=scan_forward,
            exclusive_start_key=last_evaluated_key,
        )
        start = millis()
        resp = dynamodb_client.query(**params)
        ms_total += millis() - start
        total += len(resp.get("Items", []))
        last_evaluated_key = resp.get("LastEvaluatedKey")
        if not last_evaluated_key:
            break
    print({"op": "get_paged", "pages": pages, "page_size": page_size, "returned": total, "ms": ms_total})


def list_conversations_by_user_with_timing(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    user_id: str,
    start_iso: str,
    end_iso: str,
) -> None:
    gsi = "GSI1"
    pk = f"TENANT::{tenant_id}::USER::{user_id}"
    key_cond = "GSI1PK = :pk AND GSI1SK BETWEEN :start AND :end"
    params = {
        "TableName": table_name,
        "IndexName": gsi,
        "KeyConditionExpression": key_cond,
        "ExpressionAttributeValues": {
            ":pk": {"S": pk},
            ":start": {"S": f"{start_iso}"},
            ":end": {"S": f"{end_iso}"},
        },
        "ScanIndexForward": False,
        "ProjectionExpression": "PK, SK, title, #st, archived, created_at, last_activity_ts, conversation_id",
        "ExpressionAttributeNames": {"#st": "status"},
    }
    start = millis()
    resp = dynamodb_client.query(**params)
    ms = millis() - start
    print({"op": "list_by_user", "count": len(resp.get("Items", [])), "ms": ms})


def list_conversations_by_tenant_with_timing(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    start_iso: str,
    end_iso: str,
) -> None:
    gsi = "GSI2"
    pk = f"TENANT::{tenant_id}"
    key_cond = "GSI2PK = :pk AND GSI2SK BETWEEN :start AND :end"
    params = {
        "TableName": table_name,
        "IndexName": gsi,
        "KeyConditionExpression": key_cond,
        "ExpressionAttributeValues": {
            ":pk": {"S": pk},
            ":start": {"S": f"{start_iso}"},
            ":end": {"S": f"{end_iso}"},
        },
        "ScanIndexForward": False,
        "ProjectionExpression": "PK, SK, title, #st, archived, created_at, last_activity_ts, conversation_id, creator_user_id",
        "ExpressionAttributeNames": {"#st": "status"},
    }
    start = millis()
    resp = dynamodb_client.query(**params)
    ms = millis() - start
    print({"op": "list_by_tenant", "count": len(resp.get("Items", [])), "ms": ms})


def filter_conversations_with_timing(
    dynamodb_client,
    table_name: str,
    tenant_id: str,
    status: Optional[str],
    archived: Optional[int],
    contains_title: Optional[str],
    limit: int,
) -> None:
    # Note: This is a Scan with FilterExpression on base table META items (SK = 'META').
    # For production, prefer modeled query patterns or secondary indexes for heavy filters.
    filter_expr = "SK = :meta"
    expr_vals = {":meta": {"S": "META"}}
    if status is not None:
        filter_expr += " AND #st = :status"
        expr_vals[":status"] = {"S": status}
    if archived is not None:
        filter_expr += " AND archived = :arch"
        expr_vals[":arch"] = {"N": str(archived)}
    if contains_title is not None:
        filter_expr += " AND contains(title, :title)"
        expr_vals[":title"] = {"S": contains_title}

    params = {
        "TableName": table_name,
        "FilterExpression": filter_expr,
        "ExpressionAttributeValues": expr_vals,
        "ExpressionAttributeNames": {"#st": "status"},
        "Limit": limit,
    }
    start = millis()
    resp = dynamodb_client.scan(**params)
    ms = millis() - start
    print({"op": "filter_conversations", "count": len(resp.get("Items", [])), "ms": ms})


def main() -> None:
    parser = argparse.ArgumentParser(description="DynamoDB table manager for chat-runtime single-table design")
    parser.add_argument("--profile", help="AWS profile (defaults to $AWS_PROFILE)")
    parser.add_argument("--region", help="AWS region (defaults to $AWS_REGION or eu-west-2)")

    sub = parser.add_subparsers(dest="command", required=True)

    # create-table
    p_create = sub.add_parser("create-table", help="Create table with PK/SK, on-demand, streams, PITR, optional TTL")
    p_create.add_argument("--table", required=True, help="Table name")
    p_create.add_argument("--no-streams", action="store_true", help="Do not enable streams")
    p_create.add_argument("--no-pitr", action="store_true", help="Do not enable PITR")
    p_create.add_argument("--enable-ttl", action="store_true", help="Enable TTL on ttl_epoch attribute")

    # add-gsis
    p_gsis = sub.add_parser("add-gsis", help="Add GSI1 and GSI2 with Include projection")
    p_gsis.add_argument("--table", required=True, help="Table name")

    # insert-meta
    p_meta = sub.add_parser("insert-meta", help="Insert a Conversation META item")
    p_meta.add_argument("--table", required=True, help="Table name")
    p_meta.add_argument("--tenant", default="t1", help="Tenant id")
    p_meta.add_argument("--conv", default="c1", help="Conversation id")
    p_meta.add_argument("--creator", default="u1", help="Creator user id")
    p_meta.add_argument("--title", default="Onboarding chat", help="Title")
    p_meta.add_argument("--status", default="open", help="Status")
    p_meta.add_argument("--archived", type=int, default=0, help="Archived flag 0/1")
    p_meta.add_argument("--force", action="store_true", help="Overwrite if exists (disable conditional write)")

    # insert-message
    p_msg = sub.add_parser("insert-message", help="Insert a Message item into a conversation")
    p_msg.add_argument("--table", required=True, help="Table name")
    p_msg.add_argument("--tenant", default="t1", help="Tenant id")
    p_msg.add_argument("--conv", default="c1", help="Conversation id")
    p_msg.add_argument("--author", default="u1", help="Author user id")
    p_msg.add_argument("--role", default="user", help="Role (user/assistant/system)")
    p_msg.add_argument("--text", default="Hi, I need help.", help="Message text")
    p_msg.add_argument("--message-id", help="Optional message id (ULID preferred)")
    p_msg.add_argument("--created-at", dest="created_at", help="ISO timestamp (default: now)")

    # create-conversation (timed)
    p_cc = sub.add_parser("create-conversation", help="Create META for conversation and report time")
    p_cc.add_argument("--table", required=True)
    p_cc.add_argument("--tenant", required=True)
    p_cc.add_argument("--conv", required=True)
    p_cc.add_argument("--creator", required=True)
    p_cc.add_argument("--title", default="Untitled")

    # append-message (timed)
    p_am = sub.add_parser("append-message", help="Append a message and report time")
    p_am.add_argument("--table", required=True)
    p_am.add_argument("--tenant", required=True)
    p_am.add_argument("--conv", required=True)
    p_am.add_argument("--author", required=True)
    p_am.add_argument("--role", default="user")
    p_am.add_argument("--text", required=True)

    # get-messages (timed)
    p_gm = sub.add_parser("get-messages", help="Get all/limited messages with ordering and timing")
    p_gm.add_argument("--table", required=True)
    p_gm.add_argument("--tenant", required=True)
    p_gm.add_argument("--conv", required=True)
    p_gm.add_argument("--limit", type=int)
    p_gm.add_argument("--desc", action="store_true", help="Newest first")

    # get-last (timed)
    p_gl = sub.add_parser("get-last", help="Get last N messages with timing")
    p_gl.add_argument("--table", required=True)
    p_gl.add_argument("--tenant", required=True)
    p_gl.add_argument("--conv", required=True)
    p_gl.add_argument("--n", type=int, required=True)

    # get-paged (timed)
    p_gp = sub.add_parser("get-paged", help="Paged access to conversation with timing")
    p_gp.add_argument("--table", required=True)
    p_gp.add_argument("--tenant", required=True)
    p_gp.add_argument("--conv", required=True)
    p_gp.add_argument("--page-size", type=int, default=20)
    p_gp.add_argument("--pages", type=int, default=1)
    p_gp.add_argument("--desc", action="store_true", help="Newest first")

    # list-by-user (timed)
    p_lbu = sub.add_parser("list-by-user", help="List conversations by user in time range (GSI1)")
    p_lbu.add_argument("--table", required=True)
    p_lbu.add_argument("--tenant", required=True)
    p_lbu.add_argument("--user", required=True)
    p_lbu.add_argument("--start", required=True, help="ISO start")
    p_lbu.add_argument("--end", required=True, help="ISO end")

    # list-by-tenant (timed)
    p_lbt = sub.add_parser("list-by-tenant", help="List conversations by tenant in time range (GSI2)")
    p_lbt.add_argument("--table", required=True)
    p_lbt.add_argument("--tenant", required=True)
    p_lbt.add_argument("--start", required=True, help="ISO start")
    p_lbt.add_argument("--end", required=True, help="ISO end")

    # filter-conversations (timed, scan)
    p_fc = sub.add_parser("filter-conversations", help="Filter conversations by attributes (scan) with timing")
    p_fc.add_argument("--table", required=True)
    p_fc.add_argument("--tenant", required=False)  # placeholder for future partitioned scans
    p_fc.add_argument("--status")
    p_fc.add_argument("--archived", type=int)
    p_fc.add_argument("--title-contains")
    p_fc.add_argument("--limit", type=int, default=50)

    # seed-data (generate dataset)
    p_seed = sub.add_parser("seed-data", help="Seed tenants/users/conversations/messages dataset")
    p_seed.add_argument("--table", required=True)
    p_seed.add_argument("--tenants", type=int, default=10)
    p_seed.add_argument("--users-per-tenant", type=int, default=5)
    p_seed.add_argument("--convs-per-user", type=int, default=10)
    p_seed.add_argument("--messages-per-conv", type=int, default=10)
    p_seed.add_argument("--start", default="2025-09-29T00:00:00.000Z")
    p_seed.add_argument("--end", default="2025-09-30T00:00:00.000Z")
    p_seed.add_argument("--title-prefix", default="Chat")

    # seed-random (generate random conversations and message pairs up to a target message count)
    p_seedr = sub.add_parser("seed-random", help="Seed random conversations/messages until target messages reached")
    p_seedr.add_argument("--table", required=True)
    p_seedr.add_argument("--tenants", type=int, default=10)
    p_seedr.add_argument("--users-per-tenant", type=int, default=40)
    p_seedr.add_argument("--target-messages", type=int, default=50000, help="Total messages to create (user+assistant count)")
    p_seedr.add_argument("--min-convs-per-user", type=int, default=1)
    p_seedr.add_argument("--max-convs-per-user", type=int, default=5)
    p_seedr.add_argument("--min-pairs-per-conv", type=int, default=3, help="Each pair is 2 messages")
    p_seedr.add_argument("--max-pairs-per-conv", type=int, default=12)
    p_seedr.add_argument("--start", default="2025-09-29T00:00:00.000Z")
    p_seedr.add_argument("--end", default="2025-09-30T00:00:00.000Z")
    p_seedr.add_argument("--title-prefix", default="Chat")
    # clear-data (dangerous) - requires --yes to proceed
    p_clear = sub.add_parser("clear-data", help="Delete ALL items from the specified table (DANGEROUS)")
    p_clear.add_argument("--table", required=True)
    p_clear.add_argument("--yes", action="store_true", help="Confirm deletion of ALL items in the table")
    p_clear.add_argument("--progress", type=int, default=200, help="Print progress every N deletions")

    # bench-read-dataset (20x per op across dataset) with plots
    p_brd = sub.add_parser("bench-read-dataset", help="Run 20x per op across seeded dataset and write report with plots")
    p_brd.add_argument("--table", required=True)
    p_brd.add_argument("--tenants", type=int, default=10)
    p_brd.add_argument("--users-per-tenant", type=int, default=5)
    p_brd.add_argument("--convs-per-user", type=int, default=10)
    p_brd.add_argument("--start", default="2025-09-29T00:00:00.000Z")
    p_brd.add_argument("--end", default="2025-09-30T00:00:00.000Z")
    p_brd.add_argument("--iterations", type=int, default=20)
    p_brd.add_argument("--out", default="docs/perf_read_ops_dataset.md")
    p_brd.add_argument("--plots-dir", default="docs/plots")

    # bench-read-both (boto3 vs pynamodb side-by-side on separate tables)
    p_both = sub.add_parser("bench-read-both", help="Run read ops 20x on two tables (boto3 vs pynamodb) and write combined report with overlay plots")
    p_both.add_argument("--table-boto", required=True)
    p_both.add_argument("--table-orm", required=True)
    p_both.add_argument("--tenants", type=int, default=10)
    p_both.add_argument("--users-per-tenant", type=int, default=5)
    p_both.add_argument("--convs-per-user", type=int, default=1)
    p_both.add_argument("--start", default="2025-09-29T00:00:00.000Z")
    p_both.add_argument("--end", default="2025-09-30T00:00:00.000Z")
    p_both.add_argument("--iterations", type=int, default=20)
    p_both.add_argument("--out", default="docs/perf_read_ops_both.md")
    p_both.add_argument("--plots-dir", default="docs/plots")
    # bench-insert-dataset (seed exact dataset with timing; half boto3, half pynamodb)
    p_bid = sub.add_parser("bench-insert-dataset", help="Insert dataset with boto3 (half tenants) and PynamoDB (half) and write report")
    p_bid.add_argument("--table", required=True)
    p_bid.add_argument("--tenants", type=int, default=10)
    p_bid.add_argument("--users-per-tenant", type=int, default=5)
    p_bid.add_argument("--convs-per-user", type=int, default=1)
    p_bid.add_argument("--messages-per-conv", type=int, default=20)
    p_bid.add_argument("--start", default="2025-09-29T00:00:00.000Z")
    p_bid.add_argument("--end", default="2025-09-30T00:00:00.000Z")
    p_bid.add_argument("--out", default="docs/perf_insert_ops_dataset.md")

    # bench-read (timed batch runs)
    p_br = sub.add_parser("bench-read", help="Run each read op 10x and write markdown report")
    p_br.add_argument("--table", required=True)
    p_br.add_argument("--tenant", required=True)
    p_br.add_argument("--conv", required=True)
    p_br.add_argument("--user", required=True)
    p_br.add_argument("--start", required=True)
    p_br.add_argument("--end", required=True)
    p_br.add_argument("--out", default="docs/perf_read_ops.md")

    # bootstrap end-to-end
    p_boot = sub.add_parser("bootstrap", help="Create table, add GSIs, insert sample META and MESSAGE")
    p_boot.add_argument("--table", required=True, help="Table name")
    p_boot.add_argument("--no-streams", action="store_true", help="Do not enable streams")
    p_boot.add_argument("--no-pitr", action="store_true", help="Do not enable PITR")
    p_boot.add_argument("--enable-ttl", action="store_true", help="Enable TTL on ttl_epoch attribute")
    p_boot.add_argument("--tenant", default="t1", help="Tenant id")
    p_boot.add_argument("--conv", default="c1", help="Conversation id")
    p_boot.add_argument("--creator", default="u1", help="Creator user id")

    args = parser.parse_args()

    dynamodb_client = build_client(args.profile, args.region)

    if args.command == "create-table":
        create_table(
            dynamodb_client,
            table_name=args.table,
            enable_streams=not args.no_streams,
            enable_pitr=not args.no_pitr,
            enable_ttl=args.enable_ttl,
        )
        return

    if args.command == "add-gsis":
        add_gsis(dynamodb_client, table_name=args.table)
        return

    if args.command == "insert-meta":
        insert_meta(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conversation_id=args.conv,
            creator_user_id=args.creator,
            title=args.title,
            status=args.status,
            archived=args.archived,
            force=args.force,
        )
        return

    if args.command == "insert-message":
        insert_message(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conversation_id=args.conv,
            author_user_id=args.author,
            role=args.role,
            content_text=args.text,
            created_at_iso=args.created_at,
            message_id=args.message_id,
        )
        return

    if args.command == "create-conversation":
        create_conversation_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conv_id=args.conv,
            creator_user_id=args.creator,
            title=args.title,
        )
        return

    if args.command == "append-message":
        append_message_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conv_id=args.conv,
            author_user_id=args.author,
            role=args.role,
            text=args.text,
        )
        return

    if args.command == "get-messages":
        get_messages_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conv_id=args.conv,
            limit=args.limit,
            scan_forward=not args.desc,
        )
        return

    if args.command == "get-last":
        get_last_n_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conv_id=args.conv,
            n=args.n,
        )
        return

    if args.command == "get-paged":
        get_paged_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conv_id=args.conv,
            page_size=args.page_size,
            pages=args.pages,
            scan_forward=not args.desc,
        )
        return

    if args.command == "list-by-user":
        list_conversations_by_user_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            user_id=args.user,
            start_iso=args.start,
            end_iso=args.end,
        )
        return

    if args.command == "list-by-tenant":
        list_conversations_by_tenant_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            start_iso=args.start,
            end_iso=args.end,
        )
        return

    if args.command == "filter-conversations":
        filter_conversations_with_timing(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant or "t1",
            status=args.status,
            archived=args.archived,
            contains_title=args.title_contains,
            limit=args.limit,
        )
        return

    if args.command == "bench-read":
        # Ensure output directory exists
        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        import statistics

        def run_and_collect(fn, iterations: int = 10) -> list:
            times = []
            for _ in range(iterations):
                t0 = millis()
                fn()
                times.append(millis() - t0)
            return times

        results = {}

        results["get_messages"] = run_and_collect(
            lambda: query_messages(
                dynamodb_client, args.table, args.tenant, args.conv, limit=None, scan_forward=True
            )
        )

        results["get_last"] = run_and_collect(
            lambda: query_messages(
                dynamodb_client, args.table, args.tenant, args.conv, limit=10, scan_forward=False
            )
        )

        def page_once():
            query_messages(
                dynamodb_client, args.table, args.tenant, args.conv, limit=10, scan_forward=True
            )

        results["get_paged"] = run_and_collect(page_once)

        def lbu_once():
            list_conversations_by_user_with_timing(
                dynamodb_client, args.table, args.tenant, args.user, args.start, args.end
            )

        results["list_by_user"] = run_and_collect(lbu_once)

        def lbt_once():
            list_conversations_by_tenant_with_timing(
                dynamodb_client, args.table, args.tenant, args.start, args.end
            )

        results["list_by_tenant"] = run_and_collect(lbt_once)

        def filt_once():
            filter_conversations_with_timing(
                dynamodb_client, args.table, args.tenant, status="open", archived=0, contains_title=None, limit=50
            )

        results["filter_conversations"] = run_and_collect(filt_once)

        def stats(arr: list) -> dict:
            return {
                "min": min(arr),
                "p50": statistics.median(arr),
                "avg": round(sum(arr) / len(arr), 2),
                "p95": sorted(arr)[max(0, int(len(arr) * 0.95) - 1)],
                "max": max(arr),
            }

        lines = []
        lines.append("## Read Operations Benchmark (10 runs each)\n")
        lines.append("")
        lines.append("| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for op, arr in results.items():
            st = stats(arr)
            lines.append(
                f"| {op} | {st['min']} | {st['p50']} | {st['avg']} | {st['p95']} | {st['max']} |"
            )

        # Raw runs per operation
        lines.append("")
        lines.append("### Raw runs (ms)")
        for op, arr in results.items():
            lines.append("")
            lines.append(f"#### {op}")
            lines.append("")
            # Show as a comma-separated list on one line
            runs_str = ", ".join(str(x) for x in arr)
            lines.append(f"Runs: {runs_str}")

        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print({"written": args.out})
        return

    if args.command == "seed-data":
        seed_data(
            dynamodb_client,
            table_name=args.table,
            num_tenants=args.tenants,
            users_per_tenant=args.users_per_tenant,
            convs_per_user=args.convs_per_user,
            messages_per_conv=args.messages_per_conv,
            start_iso=args.start,
            end_iso=args.end,
            title_prefix=args.title_prefix,
        )
        return

    if args.command == "seed-random":
        seed_random(
            dynamodb_client,
            table_name=args.table,
            num_tenants=args.tenants,
            users_per_tenant=args.users_per_tenant,
            target_messages=args.target_messages,
            min_convs_per_user=args.min_convs_per_user,
            max_convs_per_user=args.max_convs_per_user,
            min_pairs_per_conv=args.min_pairs_per_conv,
            max_pairs_per_conv=args.max_pairs_per_conv,
            start_iso=args.start,
            end_iso=args.end,
            title_prefix=args.title_prefix,
        )
        return

    if args.command == "clear-data":
        clear_data(dynamodb_client, table_name=args.table, confirm=args.yes, progress_interval=args.progress)
        return

    if args.command == "bench-read-dataset":
        bench_read_dataset(
            dynamodb_client,
            table_name=args.table,
            num_tenants=args.tenants,
            users_per_tenant=args.users_per_tenant,
            convs_per_user=args.convs_per_user,
            start_iso=args.start,
            end_iso=args.end,
            iterations=args.iterations,
            out_path=args.out,
            plots_dir=args.plots_dir,
        )
        return

    if args.command == "bench-insert-dataset":
        bench_insert_dataset(
            dynamodb_client,
            table_name=args.table,
            num_tenants=args.tenants,
            users_per_tenant=args.users_per_tenant,
            convs_per_user=args.convs_per_user,
            messages_per_conv=args.messages_per_conv,
            start_iso=args.start,
            end_iso=args.end,
            out_path=args.out,
        )
        return

    if args.command == "bench-read-both":
        bench_read_both(
            dynamodb_client,
            table_boto=args.table_boto,
            table_orm=args.table_orm,
            num_tenants=args.tenants,
            users_per_tenant=args.users_per_tenant,
            convs_per_user=args.convs_per_user,
            start_iso=args.start,
            end_iso=args.end,
            iterations=args.iterations,
            out_path=args.out,
            plots_dir=args.plots_dir,
        )
        return

    if args.command == "bootstrap":
        create_table(
            dynamodb_client,
            table_name=args.table,
            enable_streams=not args.no_streams,
            enable_pitr=not args.no_pitr,
            enable_ttl=args.enable_ttl,
        )
        add_gsis(dynamodb_client, table_name=args.table)
        insert_meta(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conversation_id=args.conv,
            creator_user_id=args.creator,
        )
        insert_message(
            dynamodb_client,
            table_name=args.table,
            tenant_id=args.tenant,
            conversation_id=args.conv,
            author_user_id=args.creator,
            role="user",
            content_text="Hi, I need help.",
        )
        return


if __name__ == "__main__":
    main()


