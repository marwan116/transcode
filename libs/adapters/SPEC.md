# Adapters

The services' connection to the outside world: object storage, Pub/Sub, the job database and URL signing. Each comes as a small interface with two implementations, a real one for Cloud Run and an in-memory one for tests. Services take them as arguments, so all their logic runs in the local evals.

## Object store (`adapters.store`)

Download, upload, check, list, and read or write small text files, by key. `GcsStore` maps keys to objects in one bucket. `LocalStore` maps them to files under a directory. A missing key raises `ObjectMissing`.

## Publisher (`adapters.pubsub`)

`publish(topic, data)` returns once Pub/Sub has accepted the message, and raises otherwise, so a caller never assumes a send that didn't happen. `decode_push` unwraps a Pub/Sub push request. `PubSubPublisher` is the real one; `MemoryPublisher` records messages for tests.

## Job store (`adapters.jobs`)

The only way a service touches job state.

- `create`: a new job at `AWAITING_UPLOAD`, with its owner. Given limits, it first checks the owner's recent jobs, and refuses with `LimitExceeded` without writing anything.
- `get`: the job, or `None`.
- `list_for`: an owner's jobs, newest first.
- `advance`: move the job forward and set fields. A step the job has already taken changes nothing, and so does any move once the job is finished. Skipping a step is an error.
- `record_task`: count a task the first time its ID is seen, and return the job.

`FirestoreJobStore` keeps one document per job, and one per counted task under it. Each `advance` and `record_task` is a single transaction, so concurrent workers never lose or double a count. A limited `create` is one transaction too. It reads and writes a per-person document, so two creates for the same person run one after the other. Listing and the limit check query jobs by owner and creation time, which needs a composite index. `MemoryJobStore` is for tests, with a settable clock.

## Signer (`adapters.signing`)

Issues a signed upload policy for one exact key in the raw bucket, with size and content-type limits, and signed download URLs for the work bucket. A signed request acts with the signer's permissions. `GcsSigner` signs through IAM as the service's own account, since Cloud Run has no key file. `FakeSigner` is for tests.

## Startup

`required_env` reads a required setting, so a misconfigured service fails at startup rather than on its first request.

## Tests

`evals/test_jobs_store.py` checks the job-store rules, limits included. The service evals cover the in-memory implementations. The real ones run only against a deployed stack.
