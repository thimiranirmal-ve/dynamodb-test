import argparse
import os
import sys

import boto3


def main() -> None:
    parser = argparse.ArgumentParser(description="Print export lines for current AWS creds (exact values)")
    parser.add_argument("--profile", help="AWS profile name (overrides $AWS_PROFILE)")
    parser.add_argument("--region", help="AWS region (overrides $AWS_REGION)")
    args = parser.parse_args()

    profile = args.profile if args.profile else os.getenv("AWS_PROFILE")
    region = args.region if args.region else (os.getenv("AWS_REGION") or "eu-west-2")

    session = boto3.Session(profile_name=profile, region_name=region)
    creds = session.get_credentials()
    if creds is None:
        print("# No AWS credentials resolved (set env vars or profile)", file=sys.stderr)
        sys.exit(1)

    frozen = creds.get_frozen_credentials()

    print(f"export AWS_ACCESS_KEY_ID={frozen.access_key}")
    print(f"export AWS_SECRET_ACCESS_KEY={frozen.secret_key}")
    if frozen.token:
        print(f"export AWS_SESSION_TOKEN={frozen.token}")
    print(f"export AWS_REGION={session.region_name}")


if __name__ == "__main__":
    main()


