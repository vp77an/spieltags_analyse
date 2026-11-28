"use strict";

const $ = id => document.getElementById(id);
let data, index = 0, pending = null, draft = [], dirty = false, revision = 0, serverRevision = 0, request = 0;
let playing = false, playbackTimer = null, playbackAnimationFrame = null, nativeActive = false;
let scoreProgression = null, keyChord = null, interactionPending = false;
let pendingInteractionPosition = null, wasPlayingBeforeInteraction = false;
let ballMarkPending = false, wasPlayingBeforeBall = false;
let imageUrl = null, seekInProgress = false;
let playbackOperationId = 0, customSlowPlayback = false, customSlowLastTimestamp = null;
let saveInProgress = false, saveQueued = false, localBackupKey = null;
const svgNS = "http://www.w3.org/2000/svg";

function message(text) { $("status").textContent = text; }
function localBackupKeyForCurrentVideo() {
  if (!data || !data.video) return null;
  const identity = data.video;
  return `spieltags_analyse:unsaved:${identity.filename}:${identity.sample_sha256}`;
}
function backupUnsavedAnnotations() {
  if (!dirty || !data) return;
  localBackupKey = localBackupKeyForCurrentVideo();
  if (!localBackupKey) return;
  try {
    localStorage.setItem(localBackupKey, JSON.stringify({
      saved_at: new Date().toISOString(),
      server_revision: serverRevision,
      data,
    }));
  } catch (_error) {
    // The browser may deny storage; the in-memory document remains dirty.
  }
}
function clearUnsavedBackup() {
  if (!localBackupKey) localBackupKey = localBackupKeyForCurrentVideo();
  if (!localBackupKey) return;
  try { localStorage.removeItem(localBackupKey); } catch (_error) {}
}
function restoreUnsavedBackup(state) {
  localBackupKey = `spieltags_analyse:unsaved:${state.data.video.filename}:${state.data.video.sample_sha256}`;
  try {
    const raw = localStorage.getItem(localBackupKey);
    if (!raw) return false;
    const backup = JSON.parse(raw);
    if (!backup || !backup.data || backup.data.video !== undefined &&
        backup.data.video.sample_sha256 !== state.data.video.sample_sha256) return false;
    if (JSON.stringify(backup.data) === JSON.stringify(state.data)) {
      clearUnsavedBackup();
      return false;
    }
    if (backup.data.landmarks && typeof backup.data.landmarks === "object") {
      const validLandmarks = new Set([
        "near_left", "near_right", "far_left", "far_right",
        "net_top_left", "net_top_right", "antenna_top_left", "antenna_top_right"
      ]);
      for (const name of Object.keys(backup.data.landmarks)) {
        if (!validLandmarks.has(name)) delete backup.data.landmarks[name];
      }
    }
    data = backup.data;
    dirty = true;
    revision = Math.max(1, revision + 1);
    return true;
  } catch (_error) {
    return false;
  }
}
function changed(text) {
  dirty = true;
  revision++;
  message(`${text} — unsaved`);
  if (saveInProgress) saveQueued = true;
  backupUnsavedAnnotations();
}
function ensureRallyAnnotation(label = $("rally").value.trim()) {
  if (!label) return null;
  if (!data.rally_annotations) data.rally_annotations = {};
  if (!data.rally_annotations[label]) {
    data.rally_annotations[label] = {
      set_number: Number.isInteger(Number($("rally-set").value)) ? Number($("rally-set").value) : null,
      serving_team: scoreProgression && scoreProgression.rally_serving_teams
        ? scoreProgression.rally_serving_teams[label] || ""
        : "",
      start_frame: null,
      split: $("split").value,
      outcome: "",
      tracking_status: "unknown",
      serve: {status: "unknown", interval_start_frame: null, strike_frame: null, position: null, confidence: null},
      interactions: []
    };
  }
  return data.rally_annotations[label];
}
function syncRallyControls() {
  const label = $("rally").value.trim();
  const rally = label && data.rally_annotations ? data.rally_annotations[label] : null;
  const match = /^(\d+)-(\d+)$/.exec(label);
  if (match) {
    $("rally-set").value = Number(match[1]);
    $("rally-number").value = Number(match[2]);
  } else if (rally && rally.set_number != null) {
    $("rally-set").value = rally.set_number;
  }
  $("rally-outcome").value = rally ? rally.outcome || "" : "";
  $("tracking-status").value = rally ? rally.tracking_status || "unknown" : "unknown";
  if (rally) $("split").value = rally.split || "unassigned";
}
function rallyLabelForFrame(frame) {
  const explicit = [];
  for (const [label, rally] of Object.entries(data.rally_annotations || {})) {
    if (rally && Number.isInteger(rally.start_frame) &&
        rally.start_frame >= 0) {
      explicit.push({frame: rally.start_frame, label});
    }
  }
  explicit.sort((a, b) => a.frame - b.frame);

  let latest = null;
  for (const boundary of explicit) {
    if (boundary.frame <= frame) latest = boundary;
    else break;
  }
  if (latest) {
    const laterCsvStarts = (scoreProgression?.rally_windows || [])
      .map(window => window.start_frame)
      .filter(start => Number.isInteger(start) && start > latest.frame);
    const nextCsvStart = laterCsvStarts.length
      ? Math.min(...laterCsvStarts)
      : null;
    if (nextCsvStart === null || frame < nextCsvStart) return latest.label;
  }

  for (const window of scoreProgression?.rally_windows || []) {
    if (Number.isInteger(window.start_frame) &&
        Number.isInteger(window.end_frame) &&
        window.start_frame <= frame && frame <= window.end_frame) {
      return window.label;
    }
  }

  const frameLabel = data.frames[String(frame)];
  if (frameLabel && typeof frameLabel.rally === "string" && frameLabel.rally.trim()) {
    return frameLabel.rally;
  }
  return null;
}
function applyRallyAssignmentForFrame(frame) {
  const label = rallyLabelForFrame(frame);
  if (!label) return null;
  $("rally").value = label;
  ensureRallyAnnotation(label);
  syncRallyControls();
  const frameLabel = data.frames[String(frame)];
  if (frameLabel) {
    if (frameLabel.rally !== label) {
      frameLabel.rally = label;
      changed(`Frame ${frame}: rally normalized to ${label}`);
    }
    $("split").value = frameLabel.split;
  }
  return label;
}
function rallyLabelFromControls() {
  const setNumber = Number($("rally-set").value);
  const rallyNumber = Number($("rally-number").value);
  if (!Number.isInteger(setNumber) || setNumber < 1 ||
      !Number.isInteger(rallyNumber) || rallyNumber < 0) return "";
  return `${setNumber}-${String(rallyNumber).padStart(2, "0")}`;
}
function updateRallyLabelFromControls(updateFrame = false) {
  const derived = !updateFrame ? rallyLabelForFrame(index) : null;
  const label = derived || rallyLabelFromControls();
  $("rally").value = label;
  if (updateFrame) {
    const frameLabel = data.frames[String(index)];
    if (frameLabel) {
      frameLabel.rally = label;
      changed("Frame rally label updated");
    }
  }
  const rally = ensureRallyAnnotation(label);
  if (rally) {
    rally.set_number = Number($("rally-set").value);
    if (updateFrame) rally.start_frame = index;
  }
  syncRallyControls();
  draw();
  return label;
}
function nextRally() {
  const setNumber = Number($("rally-set").value);
  const current = Number($("rally-number").value);
  if (!Number.isInteger(setNumber) || setNumber < 1 ||
      !Number.isInteger(current) || current < 0) {
    message("Set and rally numbers must be valid.");
    return;
  }
  $("rally-number").value = current + 1;
  updateRallyLabelFromControls(true);
  const rally = ensureRallyAnnotation($("rally").value);
  if (rally) {
    rally.start_frame = index;
  }
  draw();
  changed(`Moved to rally ${$("rally").value}; start frame marked at ${index}`);
}
function replaySpeed() {
  const value = Number($("playback-speed").value);
  if (!Number.isFinite(value) || value < 0.01 || value > 4) {
    return null;
  }
  return value;
}
function pausePlayback(updateStatus = true) {
  playbackOperationId += 1;
  if (playbackTimer !== null) clearTimeout(playbackTimer);
  if (playbackAnimationFrame !== null) cancelAnimationFrame(playbackAnimationFrame);
  playbackTimer = null;
  playbackAnimationFrame = null;
  playing = false;
  customSlowPlayback = false;
  customSlowLastTimestamp = null;
  if ($("video")) $("video").pause();
  if ($("play")) $("play").disabled = false;
  if ($("pause")) $("pause").disabled = true;
  if (updateStatus) message(`Paused at frame ${index}`);
}
function updateFrameFromVideo() {
  const video = $("video");
  if (!Number.isFinite(video.currentTime)) return;
  const frame = Math.max(0, Math.min(
    data.video.frame_count - 1,
    Math.round(video.currentTime * data.video.fps)
  ));
  if (frame !== index) {
    index = frame;
    pending = null;
    draft = [];
    $("frame").value = index;
    $("time").value = (index / data.video.fps).toFixed(3);
    applyRallyAssignmentForFrame(index);
    draw();
  }
}
function playbackFrameLoop() {
  if (!playing) return;
  updateFrameFromVideo();
  if ($("video").ended || index >= data.video.frame_count - 1) {
    pausePlayback(false);
    message(`Playback ended at frame ${index}`);
    return;
  }
  playbackAnimationFrame = requestAnimationFrame(playbackFrameLoop);
}
function customSlowFrameLoop(timestamp) {
  if (!playing || !customSlowPlayback) return;
  const video = $("video");
  if (customSlowLastTimestamp === null) {
    customSlowLastTimestamp = timestamp;
  } else {
    const elapsedSeconds = (timestamp - customSlowLastTimestamp) / 1000;
    customSlowLastTimestamp = timestamp;
    const speed = replaySpeed() || 1;
    if (Number.isFinite(video.duration)) {
      video.currentTime = Math.min(
        video.duration,
        video.currentTime + elapsedSeconds * speed
      );
      updateFrameFromVideo();
    }
  }
  if (video.ended || index >= data.video.frame_count - 1) {
    pausePlayback(false);
    message(`Playback ended at frame ${index}`);
    return;
  }
  playbackAnimationFrame = requestAnimationFrame(customSlowFrameLoop);
}
function waitForNativeVideoReady(video, timeoutMs = 2000) {
  if (video.readyState >= 2) return Promise.resolve();
  return new Promise(resolve => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      video.removeEventListener("loadeddata", finish);
      video.removeEventListener("canplay", finish);
      resolve();
    };
    video.addEventListener("loadeddata", finish, {once: true});
    video.addEventListener("canplay", finish, {once: true});
    setTimeout(finish, timeoutMs);
  });
}
async function startPlayback() {
  const speed = replaySpeed();
  if (speed === null) {
    message("Replay speed must be between 0.01× and 4×.");
    return;
  }
  if (index >= data.video.frame_count - 1) {
    message("At the final frame; seek before playback.");
    return;
  }
  const operationId = ++playbackOperationId;
  const video = $("video");
  nativeActive = true;
  $("video").style.display = "block";
  // Keep the frame image as the layout holder for the absolutely positioned
  // native video element. Removing it collapsed the image wrapper to zero height.
  $("image").style.display = "block";
  if (!video.getAttribute("src")) video.src = "video";
  video.muted = true;
  video.playsInline = true;
  video.setAttribute("playsinline", "");
  video.disablePictureInPicture = true;
  const seekToFrame = () => {
    video.currentTime = Math.min(
      video.duration || (data.video.frame_count / data.video.fps),
      index / data.video.fps
    );
  };
  if (video.readyState >= 1) seekToFrame();
  else video.addEventListener("loadedmetadata", seekToFrame, {once: true});
  customSlowPlayback = false;
  customSlowLastTimestamp = null;
  try {
    video.playbackRate = speed;
  } catch (_error) {
    video.playbackRate = 1;
    customSlowPlayback = true;
  }
  playing = true;
  $("play").disabled = true;
  $("pause").disabled = false;
  message(`Playing at ${speed}×`);
  if (customSlowPlayback) {
    video.pause();
    customSlowLastTimestamp = null;
    playbackAnimationFrame = requestAnimationFrame(customSlowFrameLoop);
    return;
  }
  await waitForNativeVideoReady(video);
  if (operationId !== playbackOperationId || !playing) return;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      await video.play();
      if (operationId === playbackOperationId && playing) {
        playbackFrameLoop();
      }
      return;
    } catch (error) {
      if (operationId !== playbackOperationId || !playing) return;
      if (attempt === 0) {
        await new Promise(resolve => setTimeout(resolve, 120));
      } else {
        pausePlayback(false);
        message(`Playback failed: ${error.message}`);
      }
    }
  }
}
function element(name, attributes) {
  const node = document.createElementNS(svgNS, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  return node;
}
function orderedCorners(points) {
  if ($("polygon-order").value === "drawn" || points.length < 3) return points.slice();
  const cx = points.reduce((sum, p) => sum + p[0], 0) / points.length;
  const cy = points.reduce((sum, p) => sum + p[1], 0) / points.length;
  return points.slice().sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
}
function polygonValid(points) {
  if (points.length < 3 || new Set(points.map(p => p.join(","))).size !== points.length) return false;
  const cross = (a, b, c) => (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]);
  let area = 0;
  for (let i = 0; i < points.length; i++) {
    const a = points[i], b = points[(i+1) % points.length];
    area += a[0]*b[1] - b[0]*a[1];
    for (let j = i+1; j < points.length; j++) {
      if (j === i+1 || (i === 0 && j === points.length-1)) continue;
      const c = points[j], d = points[(j+1) % points.length];
      if (cross(a,b,c)*cross(a,b,d) <= 0 && cross(c,d,a)*cross(c,d,b) <= 0 &&
          Math.max(Math.min(a[0],b[0]),Math.min(c[0],d[0])) <= Math.min(Math.max(a[0],b[0]),Math.max(c[0],d[0])) &&
          Math.max(Math.min(a[1],b[1]),Math.min(c[1],d[1])) <= Math.min(Math.max(a[1],b[1]),Math.max(c[1],d[1]))) return false;
    }
  }
  return Math.abs(area) >= 1e-9;
}
function draw() {
  const overlay = $("overlay");
  overlay.replaceChildren();
  for (const [name, landmark] of Object.entries(data.landmarks)) {
    const [x, y] = landmark.point;
    overlay.append(element("circle", {
      cx: x, cy: y, r: 0.006, fill: landmark.uncertain ? "orange" : "cyan",
      stroke: "black", "stroke-width": "1", "vector-effect": "non-scaling-stroke"
    }));
    const text = element("text", {x: x + 0.008, y: y, fill: "white", "font-size": "0.015"});
    text.textContent = name;
    overlay.append(text);
  }
  for (const [side, region] of Object.entries(data.service_regions || {})) {
    const points = region.polygon || [[region.box[0], region.box[1]], [region.box[2], region.box[1]],
      [region.box[2], region.box[3]], [region.box[0], region.box[3]]];
    const color = side === "near" ? "magenta" : "cyan";
    overlay.append(element("polygon", {points: points.map(p => p.join(",")).join(" "),
      fill: "none", stroke: color, "stroke-width": "2", "stroke-dasharray": "6 4",
      "vector-effect": "non-scaling-stroke"}));
    const text = element("text", {x: points[0][0], y: points[0][1] + 0.02, fill: color, "font-size": "0.018"});
    text.textContent = `${side} service${region.uncertain ? " (uncertain)" : ""}`;
    overlay.append(text);
  }
  const label = data.frames[String(index)];
  if (label && label.visibility === "visible") {
    if (Array.isArray(label.point)) {
      const [x, y] = label.point;
      overlay.append(element("circle", {
        cx: x, cy: y, r: 0.006, fill: "lime", fillOpacity: "0.35",
        stroke: "lime", "stroke-width": "2", "vector-effect": "non-scaling-stroke"
      }));
    }
    if (Array.isArray(label.box)) {
      const [x1, y1, x2, y2] = label.box;
      overlay.append(element("rect", {x: x1, y: y1, width: x2-x1, height: y2-y1,
        fill: "none", stroke: "lime", "stroke-width": "2", "vector-effect": "non-scaling-stroke"}));
    }
  }
  const rallyLabel = $("rally").value.trim();
  const rally = rallyLabel && data.rally_annotations ? data.rally_annotations[rallyLabel] : null;
  if (rally) {
    for (const interaction of rally.interactions || []) {
      if (interaction.frame !== index || !interaction.position) continue;
      const [x, y] = interaction.position;
      const kind = interaction.type;
      const color = kind === "player" ? "#36b5ff" : kind === "floor" ? "#7bd38b"
        : kind === "net" ? "#ff9f43" : kind === "wall" ? "#c879ff"
        : kind === "ceiling" ? "#ff69b4" : "#d0d0d0";
      overlay.append(element("circle", {cx: x, cy: y, r: 0.008, fill: color,
        fillOpacity: "0.35", stroke: color, "stroke-width": "2",
        "vector-effect": "non-scaling-stroke"}));
      const text = element("text", {x: x + 0.01, y: y, fill: "white", "font-size": "0.014"});
      text.textContent = `${kind}/${interaction.phase}${interaction.ends_rally ? "/end" : ""}`;
      overlay.append(text);
    }
  }
  if (pending) overlay.append(element("circle", {cx: pending[0], cy: pending[1], r: 0.004, fill: "yellow"}));
  if (pendingInteractionPosition) {
    overlay.append(element("circle", {
      cx: pendingInteractionPosition[0], cy: pendingInteractionPosition[1],
      r: 0.009, fill: "yellow", fillOpacity: "0.35", stroke: "yellow",
      "stroke-width": "2", "vector-effect": "non-scaling-stroke"
    }));
  }
  if (draft.length) {
    const points = $("mode").value.startsWith("service_") ? orderedCorners(draft) : draft;
    if (points.length > 1) overlay.append(element("polyline", {
      points: [...points, ...(points.length > 2 ? [points[0]] : [])].map(p => p.join(",")).join(" "),
      fill: "none", stroke: "yellow", "stroke-width": "2", "vector-effect": "non-scaling-stroke"
    }));
    for (const [x, y] of draft) overlay.append(element("circle", {cx: x, cy: y, r: 0.004, fill: "yellow"}));
  }
}
async function showFrame(next) {
  if (!Number.isInteger(next) || next < 0 || next >= data.video.frame_count) {
    message("Frame is outside the video.");
    return false;
  }
  const thisRequest = ++request;
  try {
    const response = await fetch(`frame/${next}`);
    if (!response.ok) throw new Error(await response.text());
    const blob = await response.blob();
    if (thisRequest !== request) return false;
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = URL.createObjectURL(blob);
    $("image").src = imageUrl;
    index = next;
    if (nativeActive) {
      $("video").pause();
      $("video").currentTime = index / data.video.fps;
    }
    pending = null;
    draft = [];
    $("frame").value = index;
    $("time").value = (index / data.video.fps).toFixed(3);
    const label = data.frames[String(index)];
    applyRallyAssignmentForFrame(index);
    draw();
    message(`Frame ${index}: ${label ? label.visibility : "unlabeled"}${dirty ? " — unsaved changes" : ""}`);
    return true;
  } catch (error) {
    message(`Cannot load frame: ${error.message}`);
    return false;
  }
}
function setLabel(visibility, box = null) {
  data.frames[String(index)] = {
    visibility,
    box,
    point: null,
    rally: $("rally").value.trim(),
    split: $("split").value,
  };
  pending = null;
  draw();
  changed(`Frame ${index}: ${visibility}`);
}
function setBallPoint(point) {
  data.frames[String(index)] = {
    visibility: "visible",
    box: null,
    point,
    rally: $("rally").value.trim(),
    split: $("split").value,
  };
  ballMarkPending = false;
  pending = null;
  draft = [];
  draw();
  changed(`Ball point marked at frame ${index}`);
  if (wasPlayingBeforeBall) startPlayback();
  wasPlayingBeforeBall = false;
}
$("overlay").addEventListener("click", event => {
  const bounds = $("overlay").getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
  const y = Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height));
  if (ballMarkPending) {
    setBallPoint([x, y]);
    return;
  }
  if (interactionPending) {
    pendingInteractionPosition = [x, y];
    draw();
    message("Interaction position marked. Press p/n/f/w/c/u to save.");
    return;
  }
  const mode = $("mode").value;
  if (mode.startsWith("service_") || mode === "court_auto") {
    if (draft.length >= (mode === "court_auto" ? 4 : 32)) { message("Maximum corners reached."); return; }
    draft.push([x, y]);
    if (mode === "court_auto" && draft.length === 4) {
      const sorted = draft.slice().sort((a, b) => a[1] - b[1]);
      const far = sorted.slice(0, 2).sort((a, b) => a[0] - b[0]);
      const near = sorted.slice(2).sort((a, b) => a[0] - b[0]);
      if (sorted[2][1] - sorted[1][1] < 0.005 || far[1][0] - far[0][0] < 0.005 ||
          near[1][0] - near[0][0] < 0.005 || !polygonValid([far[0], far[1], near[1], near[0]])) {
        draft = []; draw(); message("Ambiguous court corners; mark individually instead."); return;
      }
      for (const [name, point] of [["far_left", far[0]], ["far_right", far[1]],
                                   ["near_left", near[0]], ["near_right", near[1]]]) {
        data.landmarks[name] = {point, frame: index, uncertain: $("uncertain").checked};
      }
      draft = []; draw(); changed("Marked four court corners; check the labels");
    } else {
      draw(); message(`${draft.length} corner(s) marked. ${mode === "court_auto" ? "Click four court corners." : "Click more corners or finish the polygon."}`);
    }
  } else if (mode.startsWith("interaction_")) {
    const kind = mode.slice("interaction_".length);
    const rally = ensureRallyAnnotation();
    if (!rally) { message("Enter a rally label before marking an interaction."); return; }
    rally.interactions = rally.interactions || [];
    rally.interactions = rally.interactions.filter(item =>
      !(item.frame === index && item.type === kind && item.phase === $("interaction-phase").value));
    rally.interactions.push({
      index: rally.interactions.length + 1,
      frame: index,
      time_seconds: index / data.video.fps,
      type: kind,
      phase: $("interaction-phase").value,
      position: [x, y],
      evidence: "manual",
      confidence: null,
      ends_rally: ["floor", "wall", "ceiling", "unknown"].includes(kind),
      note: ""
    });
    draw();
    changed(`Marked ${kind} interaction at frame ${index}`);
  } else if (mode === "ball_point") {
    setBallPoint([x, y]);
  } else if (mode !== "ball") {
    data.landmarks[mode] = {point: [x, y], frame: index, uncertain: $("uncertain").checked};
    draw();
    changed(`Marked ${mode}`);
  } else if (!pending) {
    pending = [x, y];
    draw();
    message("Click the opposite corner of the ball box.");
  } else {
    const box = [Math.min(x, pending[0]), Math.min(y, pending[1]), Math.max(x, pending[0]), Math.max(y, pending[1])];
    if (box[0] === box[2] || box[1] === box[3]) {
      message("Box must have nonzero width and height.");
      return;
    }
    setLabel("visible", box);
  }
});
$("mode").addEventListener("change", () => { pending = null; draft = []; draw(); });
$("polygon-order").addEventListener("change", draw);
$("cancel-draft").addEventListener("click", () => { pending = null; draft = []; draw(); message("Current marking cancelled."); });
$("finish-polygon").addEventListener("click", () => {
  const mode = $("mode").value;
  if (!mode.startsWith("service_")) { message("Select a serving region first."); return; }
  const polygon = orderedCorners(draft);
  if (!polygonValid(polygon)) { message("Polygon needs at least three distinct corners without intersections."); return; }
  const side = mode.slice("service_".length);
  if (!data.service_regions) data.service_regions = {};
  data.service_regions[side] = {polygon, frame: index, uncertain: $("uncertain").checked};
  draft = []; draw(); changed(`Marked ${side} serving region`);
});
$("remove-landmark").addEventListener("click", () => {
  const name = $("mode").value;
  if (name.startsWith("service_")) {
    const side = name.slice("service_".length);
    if (!data.service_regions || !data.service_regions[side]) {
      message("Select an existing serving region first."); return;
    }
    delete data.service_regions[side];
    pending = null; draw(); changed(`Removed ${side} serving region`); return;
  }
  if (name === "ball" || name === "court_auto" || !data.landmarks[name]) { message("Select an existing landmark first."); return; }
  delete data.landmarks[name];
  draw(); changed(`Removed ${name}`);
});
$("occluded").addEventListener("click", () => setLabel("occluded"));
$("absent").addEventListener("click", () => setLabel("absent"));
$("clear").addEventListener("click", () => {
  if (!data.frames[String(index)]) { message("Frame is already unlabeled."); return; }
  delete data.frames[String(index)];
  pending = null; draw(); changed("Frame label cleared");
});
$("rally-set").addEventListener("change", () => {
  updateRallyLabelFromControls(true);
});
$("rally-number").addEventListener("change", () => {
  updateRallyLabelFromControls(true);
});
$("next-rally").addEventListener("click", nextRally);
$("rally-outcome").addEventListener("change", () => {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  rally.outcome = $("rally-outcome").value;
  changed("Rally outcome updated");
});
$("tracking-status").addEventListener("change", () => {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  rally.tracking_status = $("tracking-status").value;
  changed("Tracking status updated");
});
$("split").addEventListener("change", () => {
  const label = data.frames[String(index)];
  if (label) { label.split = $("split").value; }
  const rally = ensureRallyAnnotation();
  if (rally) {
    rally.split = $("split").value;
    changed("Rally split updated");
  }
});
$("serve-start").addEventListener("click", markServeStart);
$("serve-strike").addEventListener("click", markServeStrike);
$("serve-clear").addEventListener("click", () => {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  rally.serve = {status: "unknown", interval_start_frame: null, strike_frame: null, position: null, confidence: null};
  changed("Serve record cleared");
});
$("remove-interaction").addEventListener("click", () => {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  const before = (rally.interactions || []).length;
  rally.interactions = (rally.interactions || []).filter(item => item.frame !== index);
  if (rally.interactions.length === before) { message("No interaction is marked at this frame."); return; }
  draw();
  changed(`Removed interaction(s) at frame ${index}`);
});

function markServeStart() {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  rally.serve.interval_start_frame = index;
  if (rally.serve.interval) delete rally.serve.interval;
  if (rally.serve.status === "unknown") rally.serve.status = "unverified";
  changed(`Serve interval start marked at frame ${index}`);
}
function markServeStrike() {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  const label = data.frames[String(index)];
  let position = null;
  if (label && label.visibility === "visible") {
    if (Array.isArray(label.point)) {
      position = label.point;
    } else if (Array.isArray(label.box)) {
      position = [(label.box[0] + label.box[2]) / 2, (label.box[1] + label.box[3]) / 2];
    }
  }
  rally.serve.status = "confirmed";
  rally.serve.strike_frame = index;
  rally.serve.position = position;
  changed(`Serve strike marked at frame ${index}`);
}
function markServeOutcome(outcome) {
  const rally = ensureRallyAnnotation();
  if (!rally) { message("Enter a rally label first."); return; }
  rally.outcome = outcome;
  $("rally-outcome").value = outcome;
  const label = outcome === "ace" ? "ace"
    : outcome === "service_error" ? "service mistake"
    : "neither ace nor service mistake";
  changed(`Current serve marked ${label}`);
}
function setReplaySpeed(speed) {
  const bounded = Math.max(0.01, Math.min(4, speed));
  $("playback-speed").value = bounded.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
  if ($("video")) {
    try {
      $("video").playbackRate = bounded;
      customSlowPlayback = false;
      customSlowLastTimestamp = null;
      if (playing && $("video").paused) {
        $("video").play().catch(() => {});
        playbackAnimationFrame = requestAnimationFrame(playbackFrameLoop);
      }
    } catch (_error) {
      $("video").playbackRate = 1;
      customSlowPlayback = playing;
      customSlowLastTimestamp = null;
      if (playing) {
        $("video").pause();
        playbackAnimationFrame = requestAnimationFrame(customSlowFrameLoop);
      }
    }
  }
  message(`Replay speed ${bounded}×`);
}
function setCurrentFrame(target, seekNativeVideo = true) {
  const next = Math.max(0, Math.min(data.video.frame_count - 1, target));
  index = next;
  pending = null;
  draft = [];
  $("frame").value = index;
  $("time").value = (index / data.video.fps).toFixed(3);
  applyRallyAssignmentForFrame(index);
  draw();
  if (seekNativeVideo && nativeActive) {
    const video = $("video");
    if (video.readyState >= 1) {
      video.currentTime = index / data.video.fps;
    }
  }
}
function jumpBySeconds(seconds) {
  if (seekInProgress) return;
  seekInProgress = true;
  const target = Math.round(index + seconds * data.video.fps);
  setCurrentFrame(target, true);
  seekInProgress = false;
  message(`Jumped ${seconds > 0 ? "+" : ""}${seconds.toFixed(1)} seconds`);
}
function stepByFrame(delta) {
  if (seekInProgress) return;
  seekInProgress = true;
  setCurrentFrame(index + delta, true);
  seekInProgress = false;
  message(`Moved ${delta > 0 ? "forward" : "backward"} one frame`);
}
function startBallMark() {
  wasPlayingBeforeBall = playing;
  pausePlayback(false);
  ballMarkPending = true;
  pending = null;
  draft = [];
  $("mode").value = "ball_point";
  draw();
  message("Ball: click one point, then playback will resume");
}
function saveInteraction(kind) {
  if (!pendingInteractionPosition) {
    message("Mark the interaction position with a click first.");
    return;
  }
  const rally = ensureRallyAnnotation();
  if (!rally) {
    keyChord = null;
    interactionPending = false;
    pendingInteractionPosition = null;
    message("Enter a rally label first.");
    return;
  }
  rally.interactions = rally.interactions || [];
  const nextIndex = rally.interactions.reduce(
    (maximum, item) => Math.max(maximum, Number.isInteger(item.index) ? item.index : 0),
    0
  ) + 1;
  rally.interactions.push({
    index: nextIndex,
    frame: index,
    time_seconds: index / data.video.fps,
    type: kind,
    phase: $("interaction-phase").value,
    ends_rally: ["floor", "wall", "ceiling", "unknown"].includes(kind),
    position: pendingInteractionPosition,
    evidence: "manual",
    confidence: null,
    note: ""
  });
  pendingInteractionPosition = null;
  interactionPending = false;
  keyChord = null;
  draw();
  changed(`Marked ${kind} interaction ${nextIndex} at frame ${index}`);
  if (wasPlayingBeforeInteraction) startPlayback();
  wasPlayingBeforeInteraction = false;
}
window.addEventListener("keydown", event => {
  const key = event.key;
  if (event.repeat && (event.shiftKey || event.altKey ||
      event.ctrlKey || event.metaKey ||
      key === " " || key === "Spacebar")) {
    event.preventDefault();
    return;
  }
  if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === "s") {
    event.preventDefault();
    saveAnnotations();
    return;
  }
  if (event.altKey && key === "ArrowLeft") {
    event.preventDefault();
    stepByFrame(-1);
    return;
  }
  if (event.altKey && key === "ArrowRight") {
    event.preventDefault();
    stepByFrame(1);
    return;
  }
  if (event.shiftKey) {
    if (key === "ArrowLeft") {
      event.preventDefault();
      jumpBySeconds(-1);
      return;
    }
    if (key === "ArrowRight") {
      event.preventDefault();
      jumpBySeconds(1);
      return;
    }
    if (key === "ArrowUp") {
      event.preventDefault();
      setReplaySpeed((replaySpeed() || 1) * 2);
      return;
    }
    if (key === "ArrowDown") {
      event.preventDefault();
      setReplaySpeed((replaySpeed() || 1) / 2);
      return;
    }
  }
  if ((key === " " || key === "Spacebar") &&
      keyChord === null && !interactionPending && !ballMarkPending) {
    event.preventDefault();
    if (playing) pausePlayback(true);
    else startPlayback();
    return;
  }
  const editable = event.target && (
    (typeof event.target.matches === "function" &&
      event.target.matches("input, textarea, select")) ||
    event.target.isContentEditable === true
  );
  if (editable && keyChord === null) return;
  if (!event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey &&
      key.toLowerCase() === "n" && keyChord === null) {
    event.preventDefault();
    nextRally();
    return;
  }
  if (key === "Escape" && (keyChord || interactionPending || ballMarkPending)) {
    keyChord = null;
    interactionPending = false;
    pendingInteractionPosition = null;
    ballMarkPending = false;
    if (wasPlayingBeforeInteraction) startPlayback();
    if (wasPlayingBeforeBall) startPlayback();
    wasPlayingBeforeInteraction = false;
    wasPlayingBeforeBall = false;
    message("Interaction or chord cancelled.");
    event.preventDefault();
    return;
  }
  if (keyChord === "I") {
    const kinds = {p: "player", n: "net", f: "floor", w: "wall", c: "ceiling", u: "unknown"};
    if (kinds[key.toLowerCase()]) {
      event.preventDefault();
      saveInteraction(kinds[key.toLowerCase()]);
    } else {
      event.preventDefault();
      keyChord = null;
      interactionPending = false;
      pendingInteractionPosition = null;
      message("Interaction cancelled; press I and then p/n/f/w/c/u.");
    }
    return;
  }
  if (keyChord === "S") {
    if (key.toLowerCase() === "a") {
      event.preventDefault();
      keyChord = null;
      markServeOutcome("ace");
    } else if (key.toLowerCase() === "m") {
      event.preventDefault();
      keyChord = null;
      markServeOutcome("service_error");
    } else if (key.toLowerCase() === "n") {
      event.preventDefault();
      keyChord = null;
      markServeOutcome("neither_ace_nor_service_error");
    } else {
      event.preventDefault();
      keyChord = null;
      message("Serve outcome cancelled; press S and then a/m/n.");
    }
    return;
  }
  if (editable) return;
  if (key === "B") {
    event.preventDefault();
    startBallMark();
  } else if (key === "b") {
    event.preventDefault();
    markServeStart();
  } else if (key === "s") {
    event.preventDefault();
    markServeStrike();
  } else if (key.toLowerCase() === "i") {
    event.preventDefault();
    wasPlayingBeforeInteraction = playing;
    pausePlayback(false);
    keyChord = "I";
    interactionPending = true;
    pendingInteractionPosition = null;
    message("Interaction: click position, then press p/n/f/w/c/u");
  } else if (key === "S") {
    event.preventDefault();
    keyChord = "S";
    message("Serve outcome: press a/m/n (ace/service mistake/neither)");
  }
});
$("playback-speed").addEventListener("change", () => {
  const speed = replaySpeed();
  if (speed === null) {
    message("Replay speed must be between 0.01× and 4×.");
    return;
  }
  if ($("video")) $("video").playbackRate = speed;
  message(`Replay speed ${speed}×`);
});
$("prev").addEventListener("click", () => {
  pausePlayback(false);
  showFrame(index - 1);
});
$("next").addEventListener("click", () => {
  pausePlayback(false);
  showFrame(index + 1);
});
$("go-frame").addEventListener("click", () => {
  pausePlayback(false);
  showFrame(Number($("frame").value));
});
$("go-time").addEventListener("click", () => {
  pausePlayback(false);
  showFrame(Math.round(Number($("time").value) * data.video.fps));
});
$("play").addEventListener("click", startPlayback);
$("pause").addEventListener("click", () => pausePlayback(true));
$("zoom").addEventListener("change", () => { $("image-wrap").style.width = `${100 * Number($("zoom").value)}%`; });
async function postAnnotationSave(revisionToSend, allowExternalEdit = false) {
  return fetch("save", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      revision: revisionToSend,
      allow_external_edit: allowExternalEdit,
      data,
    }),
  });
}
async function readSaveResponse(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch (_error) {
    return text;
  }
}
async function saveAnnotations() {
  if (pending || draft.length) { message("Finish or cancel the current marking before saving."); return; }
  if (saveInProgress) {
    saveQueued = true;
    message("Save in progress; latest changes are queued.");
    return;
  }
  saveInProgress = true;
  saveQueued = false;
  const savedRevision = revision;
  let externalCopySaved = false;
  $("save").setAttribute("aria-busy", "true");
  $("save").textContent = "Saving...";
  try {
    let response = await postAnnotationSave(serverRevision);
    if (response.status === 409) {
      const conflict = await readSaveResponse(response);
      if (conflict && conflict.external_edit === false) {
        serverRevision = conflict.revision;
        response = await postAnnotationSave(serverRevision);
      } else {
        if (conflict && conflict.external_edit === true) {
          serverRevision = conflict.revision;
          externalCopySaved = true;
          message("Annotation file changed externally; saving the browser copy.");
          response = await postAnnotationSave(serverRevision, true);
        } else {
          throw new Error(
            typeof conflict === "object" ? (conflict.error || "Save conflict.") : String(conflict || "Save conflict.")
          );
        }
      }
    }
    if (!response.ok) {
      const failure = await readSaveResponse(response);
      throw new Error(
        typeof failure === "object" ? (failure.error || "Save failed.") : String(failure || "Save failed.")
      );
    }
    const result = await readSaveResponse(response);
    if (!result || typeof result !== "object") throw new Error("Save response was invalid.");
    serverRevision = result.revision;
    if (revision === savedRevision) {
      if (result.data) data = result.data;
      dirty = false;
    }
    if (!dirty) clearUnsavedBackup();
    message(dirty
      ? "Saved earlier changes and flushed them to disk; newer changes remain unsaved."
      : (externalCopySaved
          ? "Browser copy saved and flushed to disk."
          : (result.flushed ? "Annotations saved and flushed to disk." : "Annotations saved")));
    $("save").textContent = dirty ? "Save annotations" : "Saved";
  } catch (error) {
    dirty = true;
    backupUnsavedAnnotations();
    message(`Save failed: ${error.message}`);
  }
  finally {
    saveInProgress = false;
    $("save").removeAttribute("aria-busy");
    $("save").textContent = dirty ? "Save annotations" : "Saved";
  }
  if (saveQueued) {
    saveQueued = false;
    await saveAnnotations();
  }
}
$("save").addEventListener("click", saveAnnotations);
window.addEventListener("beforeunload", event => {
  pausePlayback(false);
  if (dirty) {
    backupUnsavedAnnotations();
    event.preventDefault();
  }
});
$("video").addEventListener("error", () => {
  if (playing) pausePlayback(false);
  message("The browser could not load native video playback.");
});
fetch("state").then(response => {
  if (!response.ok) throw new Error("Cannot load annotation state.");
  return response.json();
}).then(state => {
  data = state.data;
  serverRevision = state.revision;
  scoreProgression = state.score_progression || null;
  if (restoreUnsavedBackup(state)) {
    message("Recovered unsaved browser backup. Press Ctrl+S to save it.");
  }
  const video = $("video");
  if (!video.getAttribute("src")) video.src = "video";
  return showFrame(state.start_frame);
})
  .catch(error => message(error.message));
