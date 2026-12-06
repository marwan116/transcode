"""Object-storage key layout shared by splitter, worker and finalizer.

Keys are relative to a bucket or a local work root:
    {job}/source.mp4                  upload (raw bucket)
    {job}/segments/{index}.ts         source segments
    {job}/manifest.json               segment count and renditions
    {job}/tasks.published             the splitter published every task
    {job}/{rendition}/{index}.ts      transcoded segments
    {job}/final/{rendition}.mp4       finalized output
    {job}/final/done.json             the finalizer finished the job

Indices are five digits, so lexical order matches numeric order.
"""

SOURCE_NAME = "source.mp4"


def source_key(job_id: str) -> str:
    return f"{job_id}/{SOURCE_NAME}"


def job_from_source_key(name: str) -> str | None:
    """Return the job ID if name is exactly {job}/source.mp4, else None."""
    parts = name.split("/")
    if len(parts) == 2 and parts[0] and parts[1] == SOURCE_NAME:
        return parts[0]
    return None


def segment_key(job_id: str, index: int) -> str:
    return f"{job_id}/segments/{index:05d}.ts"


def manifest_key(job_id: str) -> str:
    return f"{job_id}/manifest.json"


def tasks_published_key(job_id: str) -> str:
    return f"{job_id}/tasks.published"


def rendition_prefix(job_id: str, rendition: str) -> str:
    return f"{job_id}/{rendition}/"


def rendition_segment_key(job_id: str, rendition: str, index: int) -> str:
    return f"{rendition_prefix(job_id, rendition)}{index:05d}.ts"


def final_key(job_id: str, rendition: str) -> str:
    return f"{job_id}/final/{rendition}.mp4"


def done_key(job_id: str) -> str:
    return f"{job_id}/final/done.json"
