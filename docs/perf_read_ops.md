## Read Operations Benchmark (10 runs each)


| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |
|---|---:|---:|---:|---:|---:|
| get_messages | 174 | 201.0 | 364.6 | 215 | 1894 |
| get_last | 175 | 188.0 | 188.9 | 202 | 202 |
| get_paged | 171 | 189.0 | 189.6 | 202 | 205 |
| list_by_user | 183 | 190.0 | 192.5 | 200 | 214 |
| list_by_tenant | 175 | 194.0 | 194.9 | 213 | 215 |
| filter_conversations | 176 | 189.5 | 191.5 | 208 | 219 |

### Raw runs (ms)

#### get_messages

Runs: 1894, 174, 183, 201, 215, 203, 201, 210, 182, 183

#### get_last

Runs: 175, 188, 202, 186, 195, 197, 202, 188, 178, 178

#### get_paged

Runs: 185, 205, 193, 189, 189, 190, 171, 187, 185, 202

#### list_by_user

Runs: 186, 183, 190, 194, 190, 189, 214, 193, 186, 200

#### list_by_tenant

Runs: 180, 215, 213, 209, 198, 187, 202, 175, 190, 180

#### filter_conversations

Runs: 219, 176, 191, 190, 195, 181, 189, 184, 182, 208
