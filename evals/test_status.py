"""L1: job status transitions and progress percent follow the contract."""

import pytest

from contracts.status import TERMINAL, JobStatus, check_transition, percent, reached


def test_forward_transitions_are_allowed():
    """Each stage may move to the next stage in the pipeline."""
    chain = [
        JobStatus.AWAITING_UPLOAD,
        JobStatus.SPLITTING,
        JobStatus.TRANSCODING,
        JobStatus.FINALIZING,
        JobStatus.DONE,
    ]
    for src, dst in zip(chain, chain[1:]):
        check_transition(src, dst)


def test_any_non_terminal_stage_may_fail():
    """A job that is still running can move to FAILED from any stage."""
    for status in set(JobStatus) - TERMINAL:
        check_transition(status, JobStatus.FAILED)


def test_skipping_a_stage_is_rejected():
    """A job cannot jump from upload straight to transcoding."""
    with pytest.raises(ValueError):
        check_transition(JobStatus.AWAITING_UPLOAD, JobStatus.TRANSCODING)


def test_terminal_states_have_no_exits():
    """DONE and FAILED cannot change again."""
    for status in TERMINAL:
        for dst in JobStatus:
            with pytest.raises(ValueError):
                check_transition(status, dst)


def test_percent_is_zero_with_no_tasks():
    """A job with no tasks yet shows 0 percent, not a division error."""
    assert percent(0, 0) == 0


def test_percent_never_reaches_100_before_done():
    """Even when every task is counted, percent stops at 99 until the job is DONE."""
    assert percent(60, 60) == 99


def test_percent_rounds_down_mid_job():
    """Mid-job percent is the floor of done over total, so 12 of 60 shows 20."""
    assert percent(12, 60) == 20


def test_reached_includes_the_status_itself_and_earlier_ones():
    """A TRANSCODING job has reached SPLITTING and TRANSCODING, but not FINALIZING."""
    assert reached(JobStatus.TRANSCODING, JobStatus.SPLITTING)
    assert reached(JobStatus.TRANSCODING, JobStatus.TRANSCODING)
    assert not reached(JobStatus.TRANSCODING, JobStatus.FINALIZING)


def test_failed_reaches_only_itself():
    """FAILED is off the forward path: it hasn't reached DONE, and no running job has reached FAILED."""
    assert reached(JobStatus.FAILED, JobStatus.FAILED)
    assert not reached(JobStatus.FAILED, JobStatus.DONE)
    assert not reached(JobStatus.DONE, JobStatus.FAILED)
