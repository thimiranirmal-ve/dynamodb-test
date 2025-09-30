# DynamoDB Tools: EC2 Setup, Seeding, and Benchmarks

This repo provides a minimal toolkit to create/seed a DynamoDB table and run performance benchmarks via both raw boto3 and the PynamoDB ORM.

## Requirements
- Python 3.9+
- An EC2 instance role or AWS credentials with DynamoDB permissions
- Region default is `eu-west-2` (override with `AWS_REGION`)

## Quick Start on EC2
```bash
# 1) Install basics
# Ubuntu (22.04/24.04):
sudo apt update && sudo apt install -y git python3 python3-venv python3-pip

# Amazon Linux 2023:
# sudo dnf install -y git python3 python3-venv

# 2) Clone and enter repo
git clone https://github.com/your-org/dynamodb_tools.git
cd dynamodb_tools

# 3) Python env and dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 4) (If needed) configure AWS creds/region
# Prefer EC2 Instance Profile IAM role. Otherwise set env:
# export AWS_REGION=eu-west-2
# export AWS_PROFILE=your-profile
```

## Table bootstrap (optional)
If the target table doesn’t exist yet:
```bash
# Create table with PK=PK, SK=SK, on-demand billing; enable Streams and PITR
python manage_dynamodb.py create-table --table chat-runtime-dev

# Add GSIs (GSI1, GSI2) with Include projection attributes
python manage_dynamodb.py add-gsis --table chat-runtime-dev
```

## Safe table clear (ONLY this table)
```bash
# Prints progress every 100 deletions
python manage_dynamodb.py clear-data --table chat-runtime-dev --yes --progress 100
```

## Seed + Insert Benchmark (boto3 vs PynamoDB)
Seeds exactly 10 tenants × 5 users × 1 conversation per user × 20 messages (1000 messages total). First 5 tenants via boto3, next 5 via PynamoDB, while timing inserts.
```bash
python manage_dynamodb.py bench-insert-dataset \
  --table chat-runtime-dev \
  --tenants 10 --users-per-tenant 5 --convs-per-user 1 --messages-per-conv 20 \
  --start 2025-09-29T00:00:00.000Z --end 2025-09-30T00:00:00.000Z \
  --out docs/perf_insert_ops_dataset.md
```
Artifacts:
- docs/perf_insert_ops_dataset.md: stats and raw per-run timings

## Read Benchmarks (boto3)
Runs each read operation 20× on the seeded dataset and writes plots + stats.
```bash
python manage_dynamodb.py bench-read-dataset \
  --table chat-runtime-dev \
  --tenants 10 --users-per-tenant 5 --convs-per-user 1 \
  --start 2025-09-29T00:00:00.000Z --end 2025-09-30T00:00:00.000Z \
  --iterations 20 \
  --out docs/perf_read_ops_dataset.md \
  --plots-dir docs/plots
```
Artifacts:
- docs/perf_read_ops_dataset.md
- docs/plots/*.png

## Read Benchmarks (PynamoDB only)
```bash
# Uses the same table; customize via env variables if needed
python bench_pynamodb_read.py
# Output written to: docs/perf_read_ops_pynamodb.md
```

## Side-by-side (boto3 vs PynamoDB) with overlay plots
Runs all read ops 20× on two tables and overlays both series in the same plots (blue=boto3, orange=PynamoDB). For quick comparison using the same table for both, pass the same name to both flags.
```bash
python manage_dynamodb.py bench-read-both \
  --table-boto chat-runtime-dev \
  --table-orm chat-runtime-dev \
  --tenants 10 --users-per-tenant 5 --convs-per-user 1 \
  --start 2025-09-29T00:00:00.000Z --end 2025-09-30T00:00:00.000Z \
  --iterations 20 \
  --out docs/perf_read_ops_both.md \
  --plots-dir docs/plots
```
Artifacts:
- docs/perf_read_ops_both.md
- docs/plots/both_*.png

## Notes
- Timings measure only the DynamoDB API calls (parameters are built first; the timer starts immediately before the API call).
- Default region is `eu-west-2`. Set `AWS_REGION` to override.
- All scripts only operate on the table you specify; they do not touch any other tables.

## Commands Reference
```bash
# Clear table
activate && python manage_dynamodb.py clear-data --table <table> --yes --progress 100
# Seed dataset with inserts benchmark
activate && python manage_dynamodb.py bench-insert-dataset --table <table> ...
# Read benchmarks (boto3)
activate && python manage_dynamodb.py bench-read-dataset --table <table> ...
# Read benchmarks (ORM)
activate && python bench_pynamodb_read.py
# Side-by-side combined (boto3 vs ORM)
activate && python manage_dynamodb.py bench-read-both --table-boto <table> --table-orm <table> ...
```
Replace `activate` with `source .venv/bin/activate`.
