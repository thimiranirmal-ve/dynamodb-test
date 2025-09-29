## PynamoDB Read Operations Benchmark (10 runs each)


| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |
|---|---:|---:|---:|---:|---:|
| get_messages | 191 | 204.5 | 396.0 | 240 | 2107 |
| get_last | 191 | 204.0 | 203.8 | 212 | 215 |
| get_paged | 182 | 202.5 | 200.3 | 210 | 217 |
| list_by_user | 192 | 203.0 | 206.3 | 217 | 232 |
| list_by_tenant | 189 | 205.5 | 206.7 | 217 | 226 |
| filter_conversations | 194 | 221.5 | 231.0 | 269 | 310 |

### Raw runs (ms)

#### get_messages

Runs: 2107, 202, 203, 198, 240, 206, 194, 211, 191, 208

#### get_last

Runs: 211, 212, 203, 191, 196, 215, 205, 200, 200, 205

#### get_paged

Runs: 205, 205, 210, 190, 182, 192, 201, 217, 197, 204

#### list_by_user

Runs: 232, 199, 209, 207, 196, 199, 192, 213, 199, 217

#### list_by_tenant

Runs: 206, 205, 214, 226, 203, 210, 189, 197, 200, 217

#### filter_conversations

Runs: 230, 225, 209, 218, 310, 244, 269, 207, 194, 204
