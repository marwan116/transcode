# Adapters

I/O shared by the services: object storage and Pub/Sub. Each has a real implementation for Cloud Run and a local one for the evals, so a service's `create_app` takes them as arguments.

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

## `adapters.env`

`required_env(name)`: the variable's value, or `RuntimeError` so a service fails at startup instead of on its first request.

## Evals

Covered through the service evals (`evals/test_*_app.py`), which run every `LocalStore` and `MemoryPublisher` path. `GcsStore` and `PubSubPublisher` run only in the cloud evals.
