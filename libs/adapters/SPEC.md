# Adapters

I/O shared by the services: object storage, Pub/Sub, job state and signed storage access. Each has a real implementation for Cloud Run and a local one for the evals, so a service's `create_app` takes them as arguments.

## `adapters.store`

`ObjectStore` protocol, by key:

| Method | Does |
|---|---|
| `download(key, dst)` | copy the object to a local file |
| `upload(src, key)` | write a local file to the key |
| `exists(key)` | `True` if the object exists |
| `list(prefix)` | every key that starts with `prefix`, sorted |
| `read_text(key)`, `write_text(key, text)` | small text objects such as the manifest and markers |

A missing key raises `ObjectMissing` from `download` and `read_text`.

- `LocalStore(root)`: keys are paths under `root`. Used by the evals.
- `GcsStore(bucket_name)`: keys are object names in one bucket. Credentials come from the Cloud Run service account. Cloud Storage lists are strongly consistent, so `list` sees every upload that finished before the call.

## `adapters.pubsub`

- `decode_push(envelope)`: returns the message data of a Pub/Sub push body as text, or raises `BadPush`.
- `Publisher` protocol: `publish(topic, data)` returns once Pub/Sub has accepted the message and raises otherwise.
- `MemoryPublisher`: records `messages` as `(topic, data)`. Used by the evals.
- `PubSubPublisher`: `topic` is the full path, `projects/{project}/topics/{name}`. Waits up to 60 s per message.

## `adapters.jobs`

`JobStore` protocol, by job ID:

| Method | Does |
|---|---|
| `create(job_id)` | a new job at `AWAITING_UPLOAD`; `JobExists` if the ID is taken |
| `get(job_id)` | the `Job`, or `None` |
| `advance(job_id, status, *, tasks_total, outputs, error)` | moves the job and sets the given fields; returns `False` and changes nothing if the job is terminal or has reached `status`; `ValueError` on a skipped step; `JobMissing` if there's no job |
| `record_task(job_id, task_id)` | adds 1 to `tasks_done` the first time a task ID is seen, and returns the job; `JobMissing` if there's no job |

- `MemoryJobStore`: a dict. Used by the evals.
- `FirestoreJobStore(database)`: `jobs/{job_id}` holds `Job.to_dict()`, and `jobs/{job_id}/tasks/{task_id}` marks a counted task. `advance` and `record_task` are each one transaction, retried up to 10 times on contention.

## `adapters.signing`

`Signer` protocol:

- `upload_policy(key, *, max_bytes, content_type_prefix, ttl)`: a V4 POST policy, `UploadPolicy(url, fields, expires_at)`, for exactly `key` in the raw bucket, 1 byte to `max_bytes`, with a `Content-Type` starting with the prefix.
- `download_url(key, *, ttl)`: a V4 signed GET URL for `key` in the work bucket.

A signed request acts with the signer's permissions.

- `FakeSigner`: records each policy request in `policies` and returns predictable URLs. Used by the evals.
- `GcsSigner(raw_bucket, work_bucket)`: signs as the ambient service account through the IAM `signBlob` API (no key file), so that account needs `iam.serviceAccountTokenCreator` on itself.

## `adapters.env`

`required_env(name)`: the variable's value, or `RuntimeError` so a service fails at startup instead of on its first request.

## Evals

`evals/test_jobs_store.py` checks the `JobStore` contract on `MemoryJobStore`. The service evals (`evals/test_*_app.py`) run every `LocalStore`, `MemoryPublisher`, `MemoryJobStore` and `FakeSigner` path. `GcsStore`, `PubSubPublisher`, `FirestoreJobStore` and `GcsSigner` run only in the cloud evals.
