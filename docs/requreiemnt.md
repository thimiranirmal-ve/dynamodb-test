Got you. Here’s a crisp, no-nonsense walkthrough to build the single-table layout **entirely in the AWS Console GUI**.

# 0) Prep (names & attributes)

* **Primary keys**

  * **Partition key**: `PK` (String)
  * **Sort key**: `SK` (String)
* **GSIs**

  * **GSI1**:

    * Partition key: `GSI1PK` (String)
    * Sort key: `GSI1SK` (String)
    * Projection: **Include** → include attributes: `title,status,archived,created_at,last_activity_ts,conversation_id`
  * **GSI2**:

    * Partition key: `GSI2PK` (String)
    * Sort key: `GSI2SK` (String)
    * Projection: **Include** → include attributes: `title,status,archived,created_at,last_activity_ts,conversation_id,creator_user_id`

> Tip: We only write `GSI1* / GSI2*` on the **META** item (sparse index). Messages won’t appear in these GSIs.

---

# 1) Create the table (Console)

1. **AWS Console → DynamoDB → Tables → Create table**.
2. **Table name**: `chat-runtime-dev` (or `-stage` / `-prod`).
3. **Partition key**: `PK` (String).
4. **Sort key**: `SK` (String).
5. **Table settings**:

   * **Capacity mode**: **On-demand** (recommended to start).
     *(If you need provisioned + autoscaling, set later.)*
   * **Point-in-time recovery (PITR)**: **On**.
   * **Encryption**: AWS owned (default) is fine.
   * **Time to Live (TTL)**: you can enable **later**; use attribute `ttl_epoch` (Number, epoch seconds) if you plan auto-purge soft deletes.
   * **Streams**: **Enable** with **New and old images** if you plan to feed OpenSearch/vector store pipelines.
6. Click **Create table**. Wait until **Active**.

---

# 2) Add the GSIs (Console)

1. Open your new table → **Indexes** tab → **Create index**.
2. **GSI1**:

   * Partition key: `GSI1PK` (String)
   * Sort key: `GSI1SK` (String)
   * **Projection**: **Include**
   * **Included attributes** (comma separated): `title,status,archived,created_at,last_activity_ts,conversation_id`
   * Capacity: **On-demand** (inherits).
   * Create.
3. **GSI2**: repeat with:

   * Partition key: `GSI2PK` (String)
   * Sort key: `GSI2SK` (String)
   * **Projection**: **Include**
   * **Included attributes**: `title,status,archived,created_at,last_activity_ts,conversation_id,creator_user_id`
4. Wait for both GSIs to become **Active**.

---

---

# 4) Insert a Conversation META item (GUI)

1. Table → **Explore table items** → **Create item** → switch to **JSON view**.
2. Paste this sample (edit IDs/timestamps):

```json
{
  "PK": "TENANT::t1::CONV::c1",
  "SK": "META",

  "tenant_id": "t1",
  "conversation_id": "c1",
  "title": "Onboarding chat",
  "status": "open",
  "archived": 0,
  "created_at": "2025-09-29T10:00:00.000Z",
  "created_by": 123,
  "modified_at": "2025-09-29T10:00:00.000Z",
  "modified_by": 123,
  "last_activity_ts": "2025-09-29T10:00:00.000Z",
  "metadata": { "topic": "welcome" },

  "creator_user_id": "u1",

  "GSI1PK": "TENANT::t1::USER::u1",
  "GSI1SK": "2025-09-29T10:00:00.000Z::CONV::c1",

  "GSI2PK": "TENANT::t1",
  "GSI2SK": "2025-09-29T10:00:00.000Z::CONV::c1::USER::u1"
}
```

3. Click **Create item**.

---

# 5) Insert Message items (GUI)

1. **Create item** → **JSON view**.
2. Paste (edit timestamps/ULIDs):

```json
{
  "PK": "TENANT::t1::CONV::c1",
  "SK": "MSG::2025-09-29T10:01:12.345Z::01J9W2X7S5GJ6H8K9MNPQRTUVW",

  "tenant_id": "t1",
  "conversation_id": "c1",
  "message_id": "01J9W2X7S5GJ6H8K9MNPQRTUVW",
  "role": "user",
  "author_user_id": "u1",
  "content": { "text": "Hi, I need help." },
  "created_at": "2025-09-29T10:01:12.345Z",
  "created_by": 123,
  "modified_at": null,
  "modified_by": null,
  "feedback": null,
  "like": 0,
  "archived": 0,
  "metadata": { "ip": "203.0.113.10" }
}
```

> Note: Do **not** include `GSI1*` or `GSI2*` on messages (keeps indexes sparse and cheap).

---

# 6) Quick sanity checks in Console

* **Query messages in a conversation**

  * Table → **Explore table items** → **Query**
  * **PK** = `TENANT::t1::CONV::c1`
  * **Sort key** condition: `begins_with` → `MSG::`
  * **ScanIndexForward** = true (old→new) or false (newest first)
* **List conversations for a user (GSI1)**

  * Items view → **Query** → **Index** = GSI1
  * **GSI1PK** = `TENANT::t1::USER::u1`
  * Sort **descending** to see newest first.
* **List conversations for a tenant (GSI2)**

  * **Index** = GSI2
  * **GSI2PK** = `TENANT::t1`
  * Sort **descending**.

---

# 7) What you **can’t** do well in GUI (and how to handle)

* **Conditional writes / idempotency** (e.g., “only insert if message_id not exists”, atomic bump of `last_activity_ts`) aren’t supported in the GUI.

  * For production: use SDK/CLI with `ConditionExpression` or `TransactWriteItems`.
* **Bulk loads**: prefer a small script (Python/Go) or AWS Glue/SDK.

---

# 8) Naming & consistency tips

* Always write timestamps as **ISO-8601 with milliseconds**, e.g., `2025-09-29T10:01:12.345Z`.
* **SK format**: `MSG::<created_at>::<ulid>` (ULID breaks ties and sorts roughly by time).
* Keep `status` as the canonical state (`open|archived|soft_delete`) and mirror `archived` (0/1) for UI filters.
* If you plan TTL, set `ttl_epoch` only on items to be auto-deleted (e.g., after soft delete).

---

# 9) Minimal “create another conversation” checklist (GUI)

1. Create META item with the right `PK/SK` + `GSI1*` + `GSI2*` + timestamps.
2. Append messages as separate items under same `PK` with `SK` starting `MSG::…`.
3. Verify queries on base table and GSIs.

That’s it—your table, GSIs, and first items are ready using just the Console. If you want, I can also give you a tiny Python/ boto3 snippet to do the **idempotent** message append + **atomic** last_activity bump when you move off the GUI.
