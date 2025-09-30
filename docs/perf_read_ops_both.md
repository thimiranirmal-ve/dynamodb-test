## Read Ops Benchmark (boto3 vs PynamoDB)


| Operation | impl | min (ms) | p50 (ms) | avg (ms) | p95 (ms) | max (ms) |
|---|---|---:|---:|---:|---:|---:|
| get_messages | boto3 | 232 | 242.5 | 351.2 | 261 | 2396 |
| get_messages | pynamodb | 219 | 240.5 | 240.65 | 259 | 281 |
| get_last | boto3 | 214 | 234.5 | 233.15 | 248 | 254 |
| get_last | pynamodb | 214 | 240.0 | 245.25 | 287 | 356 |
| get_paged | boto3 | 218 | 234.5 | 239.6 | 277 | 284 |
| get_paged | pynamodb | 215 | 236.0 | 236.45 | 248 | 310 |
| list_by_user | boto3 | 220 | 232.5 | 242.3 | 304 | 313 |
| list_by_user | pynamodb | 215 | 234.5 | 243.5 | 309 | 336 |
| list_by_tenant | boto3 | 211 | 232.0 | 241.85 | 269 | 430 |
| list_by_tenant | pynamodb | 210 | 238.5 | 238.75 | 280 | 281 |
| filter_conversations | boto3 | 215 | 233.5 | 232.25 | 245 | 253 |
| filter_conversations | pynamodb | 208 | 224.0 | 225.25 | 245 | 249 |
![](docs/plots/both_get_messages.png)
![](docs/plots/both_get_last.png)
![](docs/plots/both_get_paged.png)
![](docs/plots/both_list_by_user.png)
![](docs/plots/both_list_by_tenant.png)
![](docs/plots/both_filter_conversations.png)
