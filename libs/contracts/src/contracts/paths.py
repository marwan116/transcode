"""Object-storage key layout shared by splitter, worker and finalizer.

Keys are relative to a bucket or a local work root:
    {job}/segments/{index}.ts         source segments
    {job}/{rendition}/{index}.ts      transcoded segments
    {job}/final/{rendition}.mp4       finalized output

Indices are five digits, so lexical order matches numeric order.
"""


def segment_key(job_id: str, index: int) -> str:
    return f"{job_id}/segments/{index:05d}.ts"


def rendition_segment_key(job_id: str, rendition: str, index: int) -> str:
    return f"{job_id}/{rendition}/{index:05d}.ts"


def final_key(job_id: str, rendition: str) -> str:
    return f"{job_id}/final/{rendition}.mp4"
