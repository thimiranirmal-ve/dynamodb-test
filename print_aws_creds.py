import argparse
import os
import sys

import boto3
from botocore.exceptions import ClientError


def mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2:
        return "*" * len(value)
    return f"{value[:keep]}...{value[-keep:]}"


def get_credential_method(session: boto3.session.Session) -> str:
    try:
        # botocore internals to identify provider method (e.g., env, shared-credentials-file, iam-role)
        provider = session._session.get_component("credential_provider")  # type: ignore[attr-defined]
        resolved = provider.load_credentials()
        method = getattr(resolved, "method", None)
        return str(method) if method else "unknown"
    except Exception:
        return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description="Print current AWS credentials (masked by default)")
    parser.add_argument("--reveal", action="store_true", help="Reveal full secret values (dangerous)")
    args = parser.parse_args()

    session = boto3.Session(profile_name=os.getenv("AWS_PROFILE"), region_name=os.getenv("AWS_REGION") or "eu-west-2")
    creds = session.get_credentials()
    if creds is None:
        print("No AWS credentials resolved. Set env vars, profile, or instance role.", file=sys.stderr)
        sys.exit(1)

    frozen = creds.get_frozen_credentials()
    method = get_credential_method(session)

    access_key = frozen.access_key
    secret_key = frozen.secret_key
    session_token = frozen.token

    if args.reveal:
        print({
            "access_key_id": access_key,
            "secret_access_key": secret_key,
            "session_token": session_token,
            "region": session.region_name,
            "method": method,
        })
    else:
        print({
            "access_key_id": mask(access_key),
            "secret_access_key": mask(secret_key),
            "session_token": mask(session_token) if session_token else None,
            "region": session.region_name,
            "method": method,
        })

    try:
        sts = session.client("sts", region_name=session.region_name)
        ident = sts.get_caller_identity()
        print({
            "account": ident.get("Account"),
            "user_id": ident.get("UserId"),
            "arn": ident.get("Arn"),
        })
    except ClientError as e:
        print({"sts_error": str(e)}, file=sys.stderr)


if __name__ == "__main__":
    main()
