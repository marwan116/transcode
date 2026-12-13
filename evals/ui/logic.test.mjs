// Browser logic of the UI, without a browser: labels, the polling schedule and email-link sign-in.
// Run with: node --test 'evals/ui/*.test.mjs' (part of make test)

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  POLL_FAST_MS, POLL_SLOW_MS, emailLinkSettings, isFinished, label, nextPollDelay, withoutSignInParams,
} from "../../services/ui/src/ui/static/logic.js";

const UI = "https://transcode-ui-123.us-central1.run.app";

const job = (status, tasksDone = 0, tasksTotal = 0, error = null) => ({
  status,
  progress: { tasks_done: tasksDone, tasks_total: tasksTotal },
  error,
});

test("polling starts every 2 s and slows to every 10 s after a minute", () => {
  assert.equal(POLL_FAST_MS, 2000);
  assert.equal(POLL_SLOW_MS, 10000);
  assert.equal(nextPollDelay(0), POLL_FAST_MS);
  assert.equal(nextPollDelay(59_000), POLL_FAST_MS);
  assert.equal(nextPollDelay(60_000), POLL_SLOW_MS);
});

test("a 429 waits at least Retry-After before the next poll", () => {
  assert.equal(nextPollDelay(0, 30), 30_000);
  assert.equal(nextPollDelay(120_000, 1), POLL_SLOW_MS); // never faster than the schedule
});

test("polling stops only at DONE or FAILED", () => {
  assert.ok(isFinished("DONE"));
  assert.ok(isFinished("FAILED"));
  for (const s of ["AWAITING_UPLOAD", "SPLITTING", "TRANSCODING", "FINALIZING"]) {
    assert.ok(!isFinished(s), s);
  }
});

test("transcoding shows how many steps are done", () => {
  assert.equal(label(job("TRANSCODING", 4, 9)), "Transcoding: 4 of 9 steps");
});

test("a failed job shows its error message", () => {
  assert.equal(label(job("FAILED", 0, 0, { code: "not_video", message: "not a video file" })), "Failed: not a video file");
});

test("every other status has a plain text label", () => {
  assert.equal(label(job("AWAITING_UPLOAD")), "Waiting for your upload");
  assert.equal(label(job("SPLITTING")), "Preparing your video");
  assert.equal(label(job("FINALIZING")), "Packaging outputs");
  assert.equal(label(job("DONE")), "Ready");
});

test("a sign-in link returns to the UI's root, and the page completes it", () => {
  assert.deepEqual(emailLinkSettings(UI), { url: `${UI}/`, handleCodeInApp: true });
});

test("after sign-in, the address loses the one-time link parameters and keeps the rest", () => {
  // The shape Identity Platform's action handler redirects back with.
  const link = `${UI}/?apiKey=AIza-key&oobCode=one-time-code&mode=signIn&lang=en&tab=jobs`;

  assert.equal(withoutSignInParams(link), `${UI}/?tab=jobs`);
  assert.equal(withoutSignInParams(`${UI}/?mode=signIn&oobCode=x&apiKey=k`), `${UI}/`);
});
