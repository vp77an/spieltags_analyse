# Volleyball video scouting implementation plan

Last updated: 2026-11-21

This is the living implementation plan for turning the existing match, rotation,
scoreboard, court and experimental ball-tracking code into a reusable scouting
system. Update this file whenever a milestone changes, a result invalidates an
assumption, or a new data requirement is discovered.

## Current status

The repository can:

- parse match and rotation data;
- extract or preserve scoreboard rally timestamps;
- annotate court corners, net landmarks and serving polygons;
- produce experimental moving-object tracks and heuristic turn candidates;
- generate cautious set-wide serve-review reports;
- compare human outcome labels with an uncalibrated outcome score.

The current outcome model is not cross-match training. It is a small smoothed
Naive-Bayes model over score-winner and a few motion features. The ball detector
is largely fixed-color and motion based. It does not establish player identity,
ball identity, player-floor-net interactions, or a complete rally timeline.

This plan replaces those as the main design target.

## Product goal

Build a match-independent scouting system that learns from reviewed examples
and improves across games:

1. detect and track a volleyball;
2. identify serve contact and later ball interactions;
3. distinguish player, floor, net and ambiguous interactions;
4. reconstruct a low-level interaction timeline for each rally;
5. classify ace, service error or continued rally conservatively;
6. extend later to reception, attack, block and defensive statistics;
7. expose confidence and unknown status instead of presenting guesses as facts.

A user label must improve either a reviewable model, a detector, or a clearly
defined rule. Reviews should be reusable for held-out-match testing.

## Non-negotiable principles

- Match independent evaluation: every reported accuracy result holds complete
  matches out of training.
- No false precision: model scores are not probabilities until calibrated.
- Unknown is preferable to a confident wrong decision.
- Missing observations are evidence gaps, not aces or faults.
- Keep the original scoreboard CSV and existing annotations compatible.
- Store provenance for video, match, frame, scorer, annotation and model.
- Use the user to annotate difficult examples; do not silently relabel them.
- Show alternatives and interaction timelines, not only the final outcome.

## Target architecture

### 1. Match and review data

Each match has a versioned JSON or database record containing:

- match and video identity;
- court and serving-region calibration;
- rally order, score changes and serving team;
- human and detector serve intervals;
- ball observations;
- detected and human-confirmed interactions;
- human outcome review;
- camera, gym and ball metadata;
- development/test split.

The existing frame annotation format remains the source for manual ball boxes
until the data format is migrated or linked explicitly.

### 2. Ball detection and tracking

Implement a learned ball detector, with support for:

- yellow-blue Mikasa balls;
- green-white-red Molten balls;
- color, lighting and blur variation;
- motion blur and partial occlusion;
- serving-player and player-motion distractors.

Track candidates in the temporal domain rather than as independent frames.
Preserve missing observations and off-screen gaps. Candidate confidence must
be per tracklet and per position. A Kalman filter or learned tracker may be
used, but it must not invent hidden positions.

Court homography and normalized image coordinates are metadata. They support
floor/player context but should not be used to locate an airborne ball in 3D.

### 3. Interaction timeline

For each rally, reconstruct an ordered timeline containing:

- serve strike or best estimate;
- first and later player interactions;
- floor contacts;
- net contacts;
- off-screen exits and compatible reentries;
- ambiguous or missing intervals;
- end-of-rally evidence.

An interaction is counted only as player interaction when it has sufficient
evidence that the ball was adjacent to or briefly occluded by a player and
the trajectory changed.

Floor interaction is considered when an abrupt change happens in a static
floor/line region and no player is present. Net interaction uses the calibrated
net and antenna geometry. Tracking failures, jitter and unrelated motion remain
unknown.

### 4. Outcome rule

Start with a conservative, explainable rule:

- three or more confirmed player interactions after serve => neither ace nor
  service fault;
- no confirmed player interaction and the receiving team wins => service fault;
- no or few confirmed player interactions and the serving team wins => ace;
- uncertain serve, track or interactions => unknown;
- a confirmed floor or net contact during the serve can raise a service-fault
  cue, but never by itself proves the outcome.

The "three" threshold is configurable. The final rule should combine interaction
count, side of the net, floor region, score winner, and observed rally duration.
It should not require exact player interaction count unless confidence is high.

### 5. Cross-match training

Keep match-level and review-level provenance. Pool labels by match, but split
training and test data by complete match. Include at least:

- different gyms;
- different lighting;
- near and far camera sides;
- Mikasa and Molten balls;
- left- and right-handed servers;
- aces, faults and ordinary rallies.

Train on at least a few complete matches before reporting cross-match accuracy.
The initial held-out match tests should be independent match tests, not another
set from the same recording.

## Implementation milestones

### Milestone 1 - Versioned interaction dataset

Status: **complete**

- [x] Add a versioned JSON schema for match, rally, serve, ball and interaction
  records.
- [x] Add validation and cross-match merge helpers.
- [x] Add a deterministic timeline classifier that emits a label and an explicit
  evidence/unknown status.
- [x] Add tests for ace, service fault, continued rally and insufficient evidence.
- [x] Keep existing scoreboard and annotations compatible.
- [x] Add CLI/export documentation.

Exit criterion: a labeled synthetic or reviewed rally produces a stable timeline
and classification, and invalid provenance is rejected.

Implementation: [`rally_scouting.py`](./rally_scouting.py) now provides
`new_scouting_match`, validation, merge and summary helpers plus a conservative
timeline classifier. Regression coverage is in
[`tests/test_rally_scouting.py`](./tests/test_rally_scouting.py).

### Milestone 2 - Reliable ball observations

Status: **in progress**

- [x] Add manual serve strike and ball-position labeling to the annotation UI.
- [x] Add rally-level serve interval, outcome, tracking and interaction labels.
- [x] Export visible and negative manual ball examples to a YOLO-style dataset.
- [x] Add an optional Ultralytics fine-tuning entry point with strict
  disjoint-match and minimum-sample validation.
- [ ] Label 10-20 representative rallies across at least two matches.
- [ ] Train or calibrate a learned ball detector on diverse complete matches.
- [ ] Replace fixed-yellow assumptions for Mikasa and fixed green support for
  Molten.
- [ ] Measure ball localization and track stability on held-out matches.
- [ ] Preserve frame gaps and off-screen tracks instead of interpolation.

Exit criterion: measured improvement on a complete held-out match and no
unexplained failed serve/track hypothesis is automatically treated as an outcome.

### Milestone 3 - Player and floor context

Status: **in progress**

- [x] Integrate a local HOG person-box fallback for frame context.
- [x] Associate an interaction position with nearby person boxes and court/net regions.
- [x] Add conservative floor, net and unknown heuristics without calibrated confidence.
- [x] Feed manual/context player/floor/net candidates into the rally timeline.
- [ ] Replace heuristics with reviewed floor/net/person models.
- [ ] Count interaction events in chronological timeline order across a representative match.
- [ ] Review disagreement cases where a turn is neither player nor floor.

Exit criterion: reliable enough player/floor/net evidence on held-out rallies
for the timeline rule to outperform the old motion-only model.

### Milestone 4 - Cross-match learning

Status: **not started**

- [ ] Add versioned dataset export and fixed holdout match selection.
- [ ] Retrain or fine-tune the detector on multiple matches.
- [ ] Calibrate outcome and interaction confidence.
- [ ] Compare against the old fixed-rule and Naive-Bayes baselines.
- [ ] Add active-learning selection for high-value corrections.
- [ ] Add a match-to-match performance report.

Exit criterion: statistically useful improvement on fixed holdout matches,
with the same model and annotations independently available for reproduction.

### Milestone 5 - Full scouting integration

Status: **not started**

- [ ] Add reception, set, attack, block and defensive interactions.
- [ ] Map contacts to court zones and rotation positions.
- [ ] Add player-level summaries only after identity stability exists.
- [ ] Integrate serve outcomes into desktop and web reports.
- [ ] Add batch processing and model comparison UI.

## Required evaluation

Report all of these separately:

- ball detector recall and false positives;
- track continuity and number of missed observations;
- serve-contact timing error;
- interaction type precision/recall;
- ace/service-fault/neither precision/recall and confusion;
- per-match accuracy and confidence calibration;
- cross-match accuracy versus same-match chronological accuracy;
- unknown/review-required rate.

Do not report a combined headline number until the underlying components pass
held-out-match tests.

## Initial data request

For the first milestone, continue labeling existing rallies. For a future
detector, provide mostly:

- approximate serve strike frame or short interval;
- ball position in representative visible frames;
- occluded or absent ball frames;
- player/floor/net interaction labels only for clear examples;
- outcome label;
- short note for ambiguous cases.

Twenty to fifty fully reviewed rallies from each of several diverse matches
would be useful. Keep some complete matches untouched as holdouts.

## Working notes

- The score change is useful for splitting rallies, but not proof of how a point
  was won.
- The 30-60 km/h and gym-ceiling bounds are plausibility checks, not facts.
- The 3-second interaction-gap threshold is a tunable confidence feature.
- Bounces, long visible paths and edge exits are hypotheses until reviewed.
- Pre-serve bounce hints are not yet interaction evidence.
- Existing experimental GIF and HTML reports remain review artifacts.

## Change log

- 2026-11-21: Created this living plan and redirected implementation toward an
  interaction timeline and cross-match dataset rather than the Naive-Bayes
  outcome model.
- 2026-11-21: Completed Milestone 1: added the versioned rally scouting data
  schema, merge/validate CLI, conservative timeline classifier and 13 focused
  tests. Remaining work is real ball detection/tracking and interaction context.
- 2026-11-21: Started Milestone 2. The annotator now stores rally serve,
  outcome, tracking and interaction evidence, and `export_ball_dataset.py`
  exports visible/absent/occluded labels as a YOLO-style dataset. Learned
  ball-detector training remains blocked by insufficient diverse match labels.
- 2026-11-21: Added `train_ball_detector.py` and held-out split guards. The
  current one-match export is intentionally rejected rather than producing a
  misleading cross-match result.
- 2026-11-21: Added Play/Pause/replay-speed controls to the local annotator,
  using nominal video FPS and pausing automatically on manual frame/time seek.
- 2026-11-21: Fixed replay speed by switching playback to native MP4 range
  streaming; frame replay no longer depends on one JPEG fetch per frame.
- 2026-11-21: Started Milestone 3 with `interaction_context.py`, HOG person-box
  hints, net-band/floor heuristics and context-aware rally timeline counting.
  Context is review-required and not yet trained or calibrated.
- 2026-11-21: Real-frame MS3 verification added a missing-HOG fallback:
  unsupported OpenCV builds return no person boxes instead of crashing.
- 2026-11-22: The annotator gained native serve/interaction keyboard chords,
  Sn for neither, wall/ceiling interaction types, automatic set/rally labels,
  automatic serving-team lookup from the scoreboard CSV, and removal of the
  redundant serve interval end.
- 2026-11-28: Ball labels support both legacy boxes and one-click point labels.
  `B` pauses playback, waits for a point click, and resumes; point labels export
  as fixed-size approximate boxes until true box annotations are available.
- 2026-11-28: Playback shortcuts were refined: Shift+Arrow Left/Right jumps
  one second and Shift+Arrow Up/Down changes replay speed; Space toggles
  resume/pause. Alt+Arrow Left/Right moves one frame and Ctrl+S saves.
- 2026-11-28: Replay speed allows 0.01× through 4×.
- 2026-11-28: Playback seek and key state are guarded against key-repeat and
  overlapping async seeks. Frame steps and one-second jumps update frame index
  immediately and native video state without racing the playback loop.
- 2026-11-28: Fixed native replay layout and range-request disconnect handling
  so the image remains visible and paused/seeked browser requests do not create
  server traceback noise.
- 2026-11-28: Manual floor, wall, ceiling and unknown interactions include
  rally-ending evidence; net and player interactions remain non-ending cues by
  default. `N`/Next rally advances and marks the new rally start frame.
- 2026-11-28: Playback state is now guarded against key-repeat and stale play
  operations; Space works from the page even while a control is focused, seek
  jumps use direct frame-index/native-video state, and `Ctrl+S` saves explicitly.
- 2026-11-28: Rally assignment is CSV-first. The annotator derives frame and
  interaction rally labels from scoreboard rally windows, merges stale JSON
  labels, and treats `N`/Next rally or set/rally-number changes as explicit
  `start_frame` boundaries. The live test annotation file was normalized by the
  same code path.
- 2026-11-28: Save handling now uses an atomic, fsync-flushed JSON write.
  Repeated Ctrl+S presses queue the latest document, stale revisions retry
  safely, external file edits do not overwrite silently, and browser
  localStorage retains dirty work for recovery.
