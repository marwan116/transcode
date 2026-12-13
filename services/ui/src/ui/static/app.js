// The web UI: email-link sign-in, upload with the signed policy, then a list of your jobs and live progress.
// Config comes from /config.js (window.TRANSCODE_CONFIG). Every API call carries the user's ID token.

import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import {
  getAuth, isSignInWithEmailLink, onAuthStateChanged, sendSignInLinkToEmail, signInWithEmailLink, signOut,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";

import {
  STAGES, emailLinkSettings, isFinished, label, nextPollDelay, withoutSignInParams,
} from "./logic.js";

const config = window.TRANSCODE_CONFIG;
const auth = getAuth(initializeApp(config.firebase));
const $ = (id) => document.getElementById(id);
const MAX_BYTES = 2 * 1024 ** 3;
const EMAIL_KEY = "transcode.signInEmail"; // kept from asking for a link until it's opened

let watching = null; // { jobId, etag, startedAt, timer } for the job shown in detail

// ---------------------------------------------------------------- API

async function api(path, { method = "GET", etag } = {}) {
  const headers = { Authorization: `Bearer ${await auth.currentUser.getIdToken()}` };
  if (etag) headers["If-None-Match"] = etag;
  return fetch(config.gatewayUrl + path, { method, headers, cache: "no-store" });
}

async function failure(response) {
  const body = await response.json().catch(() => ({}));
  return body.message ?? body.detail ?? `request failed (${response.status})`;
}

// ---------------------------------------------------------------- sign-in

// Two visits: the form asks Identity Platform to email a link, and opening the link signs in.
const openedFromLink = isSignInWithEmailLink(auth, location.href);

$("sign-in").addEventListener("submit", async (e) => {
  e.preventDefault();
  showError("");
  const email = $("sign-in-email").value.trim();
  try {
    if (openedFromLink) return await finishSignIn(email);
    await sendSignInLinkToEmail(auth, email, emailLinkSettings(location.origin));
    localStorage.setItem(EMAIL_KEY, email);
    $("sign-in-status").textContent = `Check ${email} for a sign-in link, and open it in this browser.`;
  } catch (err) {
    showError(err.message);
  }
});
$("sign-out").addEventListener("click", () => signOut(auth));

async function finishSignIn(email) {
  await signInWithEmailLink(auth, email, location.href);
  localStorage.removeItem(EMAIL_KEY);
  history.replaceState(null, "", withoutSignInParams(location.href));
}

// The link proves the inbox, and the address must match it. Asked again if the link opens in another browser.
if (openedFromLink) {
  const email = localStorage.getItem(EMAIL_KEY);
  if (email) {
    finishSignIn(email).catch((e) => showError(e.message));
  } else {
    $("sign-in-button").textContent = "Finish signing in";
    $("sign-in-status").textContent = "Enter the email address the link was sent to.";
  }
}

onAuthStateChanged(auth, (user) => {
  $("signed-out").hidden = !!user;
  $("signed-in").hidden = !user;
  $("who").hidden = !user;
  stopWatching();
  if (user) {
    $("email").textContent = user.email ?? "";
    refreshList();
  }
});

// ---------------------------------------------------------------- new job

const form = $("new-job");
$("file").addEventListener("change", (e) => e.target.files[0] && startJob(e.target.files[0]));
form.addEventListener("dragover", (e) => { e.preventDefault(); form.classList.add("over"); });
form.addEventListener("dragleave", () => form.classList.remove("over"));
form.addEventListener("drop", (e) => {
  e.preventDefault();
  form.classList.remove("over");
  if (e.dataTransfer.files[0]) startJob(e.dataTransfer.files[0]);
});

async function startJob(file) {
  showError("");
  // A courtesy check; Cloud Storage enforces the same limits through the signed policy.
  if (!file.type.startsWith("video/")) return showError("That file isn't a video.");
  if (file.size > MAX_BYTES) return showError("Videos can be at most 2 GiB.");

  $("upload-status").textContent = "Starting…";
  const response = await api("/v1/jobs", { method: "POST" });
  if (response.status === 429) {
    const wait = response.headers.get("Retry-After");
    $("upload-status").textContent = "";
    return showError((await failure(response)) + (wait ? ` Try again in ${Math.ceil(wait / 60)} min.` : ""));
  }
  if (!response.ok) return showError(await failure(response));
  const job = await response.json();

  try {
    await upload(job.upload, file);
    $("upload-status").textContent = `Uploaded ${file.name}.`;
  } catch (e) {
    $("upload-status").textContent = "";
    return showError(e.message);
  }
  await refreshList();
  watch(job.job_id);
}

// Post the file straight to Cloud Storage: every policy field, then Content-Type, then the file.
function upload(policy, file) {
  const form = new FormData();
  for (const [k, v] of Object.entries(policy.fields)) form.append(k, v);
  form.append("Content-Type", file.type);
  form.append("file", file);
  const bar = $("upload-progress");
  bar.hidden = false;
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", policy.url);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) bar.value = (100 * e.loaded) / e.total; };
    xhr.onload = () => { bar.hidden = true; xhr.status < 300 ? resolve() : reject(new Error(`Upload refused (${xhr.status}).`)); };
    xhr.onerror = () => { bar.hidden = true; reject(new Error("Upload failed. Check your connection and try again.")); };
    xhr.send(form);
  });
}

// ---------------------------------------------------------------- your jobs

async function refreshList() {
  const response = await api("/v1/jobs");
  if (!response.ok) return showError(await failure(response));
  const { jobs } = await response.json();
  $("jobs-empty").hidden = jobs.length > 0;
  $("jobs").replaceChildren(...jobs.map(listItem));
}

function listItem(job) {
  const button = document.createElement("button");
  button.dataset.job = job.job_id;
  button.setAttribute("aria-current", String(watching?.jobId === job.job_id));
  const text = document.createElement("span");
  text.textContent = label(job);
  const when = document.createElement("span");
  when.className = "when";
  when.textContent = new Date(job.created_at).toLocaleString();
  button.append(text, when);
  button.addEventListener("click", () => watch(job.job_id));
  const li = document.createElement("li");
  li.append(button);
  return li;
}

// ---------------------------------------------------------------- one job, polled

function watch(jobId) {
  stopWatching();
  watching = { jobId, etag: null, startedAt: Date.now(), lastStatus: null, timer: null };
  for (const b of document.querySelectorAll("#jobs button")) b.setAttribute("aria-current", String(b.dataset.job === jobId));
  $("detail").hidden = false;
  poll();
}

function stopWatching() {
  if (watching?.timer) clearTimeout(watching.timer);
  watching = null;
}

async function poll() {
  const w = watching;
  if (!w || document.hidden) return; // resumes on visibilitychange
  let retryAfter = 0;
  try {
    const response = await api(`/v1/jobs/${w.jobId}`, { etag: w.etag });
    if (response.status === 429) retryAfter = Number(response.headers.get("Retry-After") ?? 10);
    else if (response.status === 200) {
      w.etag = response.headers.get("ETag");
      const job = await response.json();
      render(job);
      if (isFinished(job.status)) return refreshList();
    } else if (response.status !== 304) return showError(await failure(response));
  } catch {
    // Network blip: keep the last state and try again on the normal schedule.
  }
  if (watching === w) w.timer = setTimeout(poll, nextPollDelay(Date.now() - w.startedAt, retryAfter));
}

document.addEventListener("visibilitychange", () => { if (!document.hidden && watching) poll(); });

function render(job) {
  const now = job.status === "FAILED" ? -1 : STAGES.indexOf(job.status);
  $("stages").replaceChildren(...STAGES.map((stage, i) => {
    const li = document.createElement("li");
    li.textContent = stage.replace("_", " ").toLowerCase();
    li.className = i < now || job.status === "DONE" ? "done" : i === now ? "now" : "";
    return li;
  }));
  $("detail-label").textContent = label(job);
  $("detail-bar").setAttribute("aria-valuenow", job.progress.percent);
  $("detail-bar").firstElementChild.style.width = `${job.progress.percent}%`;
  $("outputs").replaceChildren(...Object.entries(job.outputs ?? {}).map(([rendition, url]) => {
    const a = document.createElement("a");
    a.href = url;
    a.textContent = `Download ${rendition}`;
    const li = document.createElement("li");
    li.append(a);
    return li;
  }));
  if (watching && job.status !== watching.lastStatus) {
    $("announce").textContent = label(job); // stage changes only, not every percent
    watching.lastStatus = job.status;
  }
}

function showError(message) {
  $("error").hidden = !message;
  $("error").textContent = message;
}
