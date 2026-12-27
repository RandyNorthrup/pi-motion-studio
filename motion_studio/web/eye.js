"use strict";

/* What is on the projection right now, as a video on the page that is open. It comes as pieces of an
   MP4 file, one for each picture. They go into the player as they arrive, and it stays close to the
   newest one. Where there is no video, everything stays as it is without: a small picture of the visual. */

const Source = self.ManagedMediaSource || self.MediaSource;
const FAR = 0.35, LOST = 1.5, OLD = 20;       // seconds behind the newest picture: play faster, jump, and throw away
const STUCK = 5000, AGAIN = 4000;             // milliseconds without a picture until the video begins again, and until the next try after that
const eye = { video: $("eye"), stop: null, run: 0, news: 0, next: 0 };

/** The place for the video on the page that is open. */
function eyePlace() {
  if (document.hidden || !csrf || !status.eye || !Source) return null;
  return all("[data-eye]").find((place) => place.closest("[data-page]").getClientRects().length) || null;
}

/** Begin, go on or stop, whatever fits the page that is open. This is called again and again. */
function showEye() {
  const place = eyePlace(), now = Date.now();
  document.body.classList.toggle("eyes", Boolean(status.eye && Source));      // its place is there before the picture is, so that nothing jumps when that comes and goes
  if (place && eye.video.parentElement !== place) place.prepend(eye.video);
  if (!place || eye.stop && now - eye.news > STUCK) closeEye();
  if (place && !eye.stop && now >= eye.next) openEye();
}

function closeEye() {
  if (!eye.stop) return;
  eye.stop();
  eye.stop = null;
  document.body.classList.remove("seeing");
}

async function openEye() {
  const cancel = new AbortController(), mine = eye.run += 1, key = csrf, { video } = eye;
  eye.news = Date.now() + 15000;              // the first picture may take longer
  eye.stop = () => { eye.run += 1; cancel.abort(); video.removeAttribute("src"); video.srcObject = null; video.load(); };
  try {
    const answer = await fetch("/live.mp4", { cache: "no-store", signal: cancel.signal });
    if (answer.ok) await feedEye(answer, mine); else if (answer.status === 401) refused(key);
  } catch (reason) {
    if (mine === eye.run) console.info("no video of the projection:", reason);
  }
  if (mine !== eye.run) return;
  eye.next = Date.now() + AGAIN;
  closeEye();
}

async function feedEye(answer, mine) {
  const kind = answer.headers.get("Content-Type"), source = new Source(), reader = answer.body.getReader(), { video } = eye;
  if (!Source.isTypeSupported(kind)) throw new Error(`cannot play ${kind}`);
  const ready = new Promise((done) => { source.addEventListener("sourceopen", done, { once: true }); });
  video.disableRemotePlayback = true;
  if (self.ManagedMediaSource) video.srcObject = source; else video.src = URL.createObjectURL(source);
  await ready;
  if (video.src) URL.revokeObjectURL(video.src);
  const buffer = source.addSourceBuffer(kind);
  source.duration = Infinity;
  for (;;) {
    const { done: over, value } = await reader.read();
    if (over || mine !== eye.run) return;
    await settled(buffer, () => buffer.appendBuffer(value));
    if (video.error) throw video.error;
    await keepUp(buffer, mine);
  }
}

/** The player does one thing after the other, and complains if somebody does not wait for that. */
function settled(buffer, work) {
  return new Promise((finished, failed) => {
    buffer.addEventListener("updateend", finished, { once: true });
    try { work(); } catch (reason) { failed(reason); }
  });
}

/** Stay close to the newest picture, and forget the old ones. */
async function keepUp(buffer, mine) {
  const { video } = eye, parts = video.buffered;
  if (!parts.length || mine !== eye.run) return;
  const begin = parts.start(parts.length - 1), end = parts.end(parts.length - 1), behind = end - video.currentTime;
  if (video.currentTime < begin || behind > LOST) video.currentTime = Math.max(begin, end - 0.1);
  else video.playbackRate = behind > FAR ? 1.15 : 1;
  if (video.paused && !document.hidden) video.play().catch(() => { /* the next picture tries again */ });
  if (video.readyState > 2 && !video.paused) {
    eye.news = Date.now();
    document.body.classList.add("seeing");
  }
  if (parts.start(0) < video.currentTime - OLD) await settled(buffer, () => buffer.remove(0, video.currentTime - OLD / 2));
}

document.addEventListener("visibilitychange", showEye);
