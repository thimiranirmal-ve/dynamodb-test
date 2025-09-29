import argparse
import os
import sys
from typing import Optional

import boto3
from botocore.exceptions import ClientError, ProfileNotFound


def build_session(explicit_profile: Optional[str], explicit_region: Optional[str]) -> boto3.session.Session:
    profile_name = explicit_profile if explicit_profile is not None else os.getenv("AWS_PROFILE")
    region_name = explicit_region if explicit_region is not None else (os.getenv("AWS_REGION") or "eu-west-2")

    try:
        return boto3.Session(profile_name=profile_name, region_name=region_name)
    except ProfileNotFound as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


def list_tables(dynamodb_client) -> None:
    paginator = dynamodb_client.get_paginator('list_tables')
    table_names = []
    for page in paginator.paginate():
        table_names.extend(page.get('TableNames', []))
    if not table_names:
        print("No tables found.")
    else:
        for name in table_names:
            print(name)


def describe_table(dynamodb_client, table_name: str) -> None:
    try:
        resp = dynamodb_client.describe_table(TableName=table_name)
        table = resp.get('Table', {})
        print({
            'TableName': table.get('TableName'),
            'TableStatus': table.get('TableStatus'),
            'ItemCount': table.get('ItemCount'),
            'CreationDateTime': str(table.get('CreationDateTime')),
            'BillingModeSummary': table.get('BillingModeSummary'),
            'ProvisionedThroughput': table.get('ProvisionedThroughput'),
            'TableSizeBytes': table.get('TableSizeBytes'),
            'KeySchema': table.get('KeySchema'),
            'GlobalSecondaryIndexes': table.get('GlobalSecondaryIndexes'),
            'StreamSpecification': table.get('StreamSpecification'),
        })
    except ClientError as e:
        print(f"Failed to describe table '{table_name}': {e}", file=sys.stderr)
        sys.exit(3)


def main() -> None:
    parser = argparse.ArgumentParser(description="DynamoDB connectivity helper")
    parser.add_argument('--profile', help='AWS profile (defaults to $AWS_PROFILE)')
    parser.add_argument('--region', help='AWS region (defaults to $AWS_REGION or eu-west-2)')
    parser.add_argument('--table', help='DynamoDB table name')
    parser.add_argument('--describe', action='store_true', help='Describe the table')
    parser.add_argument('--list', action='store_true', help='List tables in the account/region')

    args = parser.parse_args()

    session = build_session(args.profile, args.region)
    dynamodb_client = session.client('dynamodb', region_name=session.region_name)

    if args.list:
        list_tables(dynamodb_client)
        return

    if args.describe:
        if not args.table:
            print("--describe requires --table TABLE_NAME", file=sys.stderr)
            sys.exit(1)
        describe_table(dynamodb_client, args.table)
        return

    # Default action: simple connectivity check to the provided or default table name
    default_table = args.table or "dev-copilot-chat-test"
    try:
        dynamodb_client.describe_table(TableName=default_table)
        print(f"Connected OK. Table '{default_table}' is accessible in region '{session.region_name}'.")
    except ClientError as e:
        print(f"Connectivity failed for table '{default_table}': {e}", file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    main()


