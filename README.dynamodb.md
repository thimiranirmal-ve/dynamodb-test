## DynamoDB tools

Simple utilities to connect to DynamoDB using your shell's `AWS_PROFILE` and `AWS_REGION` (falls back to `eu-west-2`).

### Requirements
- Python 3.13+
- `boto3` (already in this project's dependencies)

### Quick start
Run a one-off validation against table `dev-copilot-chat-test`:

```bash
python dynamodb_tools/connect.py --table dev-copilot-chat-test --describe
```

List tables to verify connectivity:

```bash
python dynamodb_tools/connect.py --list
```

Override profile/region for a single run:

```bash
AWS_PROFILE=stage AWS_REGION=eu-west-2 python dynamodb_tools/connect.py --table dev-copilot-chat-test --describe
```

### Usage

```bash
python dynamodb_tools/connect.py [--profile PROFILE] [--region REGION] [--table TABLE_NAME] [--describe] [--list]
```

- `--profile`: Optional, defaults to `$AWS_PROFILE`
- `--region`: Optional, defaults to `$AWS_REGION` or `eu-west-2`
- `--table`: Target table name for describe/scan
- `--describe`: Shows table description and item count
- `--list`: Lists all tables in the account/region


