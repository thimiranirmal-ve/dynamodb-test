## Read Ops Benchmark on Seeded Dataset (20 runs/op)


| Operation | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |
|---|---:|---:|---:|---:|---:|
| get_messages | 596 | 1002.5 | 1514.4 | 3575 | 5809 |
![](docs/plots/get_messages.png)
| get_last | 529 | 1237.0 | 1455.15 | 2598 | 3363 |
![](docs/plots/get_last.png)
| get_paged | 186 | 205.0 | 212.05 | 246 | 272 |
![](docs/plots/get_paged.png)
| list_by_user | 175 | 194.0 | 288.15 | 209 | 2105 |
![](docs/plots/list_by_user.png)
| list_by_tenant | 174 | 201.5 | 256.05 | 396 | 926 |
![](docs/plots/list_by_tenant.png)
| filter_conversations | 181 | 214.5 | 282.05 | 867 | 939 |
![](docs/plots/filter_conversations.png)

### Raw runs (ms)

#### get_messages

Runs: 5809, 735, 900, 757, 666, 1815, 1766, 3575, 3170, 909, 1023, 596, 607, 1083, 982, 641, 954, 1577, 1416, 1307

#### get_last

Runs: 2054, 2278, 1097, 1280, 769, 2598, 1181, 1093, 1755, 1194, 1454, 808, 1353, 622, 529, 946, 2443, 965, 3363, 1321

#### get_paged

Runs: 197, 204, 211, 214, 206, 235, 213, 195, 197, 272, 230, 246, 196, 186, 201, 213, 194, 201, 190, 240

#### list_by_user

Runs: 198, 2105, 197, 189, 187, 196, 192, 184, 201, 184, 186, 209, 200, 200, 188, 178, 201, 186, 175, 207

#### list_by_tenant

Runs: 309, 222, 201, 189, 187, 199, 192, 213, 189, 202, 208, 203, 324, 926, 244, 396, 188, 174, 175, 180

#### filter_conversations

Runs: 215, 181, 200, 197, 204, 290, 230, 939, 214, 218, 219, 191, 207, 217, 226, 213, 867, 205, 218, 190
