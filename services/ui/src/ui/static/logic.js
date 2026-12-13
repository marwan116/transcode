// Browser logic with no DOM: status labels, the polling schedule and email-link sign-in.
// Tested with node (evals/ui/logic.test.mjs); app.js does the rendering.

export const POLL_FAST_MS = 2000;
export const POLL_SLOW_MS = 10000;
const SLOW_AFTER_MS = 60000; // poll fast for the first minute on a job, then back off

export const STAGES = ["AWAITING_UPLOAD", "SPLITTING", "TRANSCODING", "FINALIZING", "DONE"];

// One label per job status in contracts.status; a Python eval checks the keys match.
export const STATUS_LABELS = {
  AWAITING_UPLOAD: () => "Waiting for your upload",
  SPLITTING: () => "Preparing your video",
  TRANSCODING: (job) => `Transcoding: ${job.progress.tasks_done} of ${job.progress.tasks_total} steps`,
  FINALIZING: () => "Packaging outputs",
  DONE: () => "Ready",
  FAILED: (job) => `Failed: ${job.error?.message ?? "unknown error"}`,
};

export function label(job) {
  return STATUS_LABELS[job.status](job);
}

export function isFinished(status) {
  return status === "DONE" || status === "FAILED";
}

// Milliseconds until the next poll: fast at first, slower after a minute, never sooner than Retry-After.
export function nextPollDelay(elapsedMs, retryAfterS = 0) {
  const scheduled = elapsedMs < SLOW_AFTER_MS ? POLL_FAST_MS : POLL_SLOW_MS;
  return Math.max(scheduled, retryAfterS * 1000);
}

// Query parameters an email sign-in link carries. They are one-time, so the page drops them once used.
const SIGN_IN_PARAMS = ["apiKey", "oobCode", "mode", "continueUrl", "lang", "tenantId"];

// Where a sign-in link returns (the UI's root), and that this page, not Firebase's handler, finishes sign-in.
export function emailLinkSettings(origin) {
  return { url: `${origin}/`, handleCodeInApp: true };
}

export function withoutSignInParams(href) {
  const url = new URL(href);
  for (const key of SIGN_IN_PARAMS) url.searchParams.delete(key);
  return url.toString();
}
