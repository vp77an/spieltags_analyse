# Spieltagsanalyse

Parses match and set information from formatted SAMS volleyball score-sheet PDFs.
The parser reads the PDF's embedded text and its positions; it does not use OCR.
Regular matches are parsed through the set that gives a team its third win;
unplayed set panels are ignored. For a 2-2 match, the parser identifies all
three fifth-set panels from their headers and merges the two side-switch panels
for the same team. Substitutions remain in effect across the side switch, even
when the first substitution score is omitted from the second panel. U14 and
U16/U18/U20 matches are detected from their
age-grade markers in the PDF header and end when a team wins two sets.

The analysis also saves a service-run distribution plot per team, grouped by
that team's setter position, plus `service_run_distributions.json`. A service
run is the number of points won by a team during one uninterrupted turn
serving; a turn that ends on its first rally is recorded as a zero-point run.
Finally, each team gets a grouped bar plot comparing its own points and the
opponent's points by the team's setter position. The underlying totals are
saved in `points_by_setter_position.json`. Points for which no configured
setter is on court are included under `Unknown`.

For U14 matches, opponent scoring runs are grouped by the exact own rotation,
with each player's current position shown in the legend. Player names and last
name initials are included when roster information is available. Own service
runs are shown as an aggregate distribution rather than compared by rotation.
The setter-position chart and `points_by_setter_position.json` are not
generated for U14 matches.

Each analysis run creates a PDF report in the analysis output directory; its
filename includes the two team names and match date, for example
`report_tsv_ansbach_vs_sv_hahnbach_2026-10-17.pdf`. During generation, a
Markdown report and PNG charts are created as intermediates and removed after
the PDF is successfully generated. At the beginning, the report shows the
match result in a table:
team names on the first row, sets won on the second, and all set scores in a
joint third row. The report then shows a caution and table of contents, followed
by a **Set Progression Point-by-Point** overview. It shows each rally in order, the
updated score on the row of the team that won it, and a `T` at each timeout's
recorded score on the row of the team that called it. Timeout scores are
interpreted from that team's perspective. Long sets continue in labeled table
segments. The report cautions that the simplified analyses are not a substitute
for full scouting; for example, points scored during a player's serve are not
necessarily aces by that player.
Its **Performance per Set of Players** section groups both teams' points by
the exact lineup on court and sorts lineups by team-points-to-
opponent-points ratio. Player first names and last-name initials are read from
the score-sheet roster when available; otherwise the report shows jersey
numbers alone. A zero opponent-point count is shown as an infinite ratio.
The **Stats per Player** section lists, for each team, points played
(each rally while the player was on court), points won and lost in those
rallies, and the won/lost ratio, sorted from highest to lowest ratio. A player
with no lost points is shown with an infinite ratio.
The **Stats per Serving Player** section lists, for each player who served,
the number of rallies served, the number of opponent points scored during
those rallies, and the opponent-points-per-serve rate. The serving team's own
points are not included in the opponent-points count; players are sorted from
the lowest rate to the highest.
The **Length of Service Runs** section embeds the generated run and setter-
position plots and summarizes, for each team, the best and worst rotations
for own service runs and opponent scoring runs.

The PDF regression fixtures are in [tests/](./tests/). The `3-set`, `4-set`,
and `5-set` folders contain adult regular-match PDFs; `u14` and `u14-tiebreak`
contain four-player U14 matches, and `u18` and `u18-tiebreak` contain U18
matches, including a third-set tiebreak. The `3-set`, `4-set`, `5-set`, `u14`,
and `u14-tiebreak` directories include reference `match.json` and
`point_by_point.json` outputs, plus references for the generated
`rotation_run_distributions.json`, `service_run_distributions.json`, and
`points_by_setter_position.json` analysis results.

U14 matches use four players per team, are played as best-of-three sets, and
use a 25-point target for the first two sets and 15 points for a deciding set.
All sets require a two-point lead. The set header's `S`/`R` marks identify the
opening server; the serving team's position-I player serves first. After a
team gains service, it rotates before serving. During a service turn it rotates
after scoring two points; zero or one point ends the turn without that
additional rotation. Position III is treated as the setter position for U14
analysis.

U16, U18, and U20 matches use the regular six-player rotation and rally rules,
but are best of three sets: the first team to win two sets wins the match.
The first two sets use a 25-point target; the third, deciding set uses a
15-point target, with a two-point lead required in every set.

Parse the default input config:

```bash
python main.py
```

To analyze a different score sheet without preparing a YAML config, pass the
PDF directly. Team names are extracted from its header; setter lists must be in
that same order. Use an empty list for a team whose setters are unknown or not
of interest. Keep source score sheets and reusable configs in `input/`, and
include that directory in the command-line path:

```bash
python3 main.py --file input/Spielbericht_ANS_HAHNBACH.pdf \
  --setters '[[8, 11], [2]]'
```

The script saves a reusable `input/config_<PDF-name>.yaml` file. It will not
overwrite an existing config; to repeat an analysis, pass the generated file
with `--config`:

```bash
python3 main.py --config input/config_<PDF-name>.yaml
```

Alternatively, [`input/config.yaml`](./input/config.yaml) or another config in
`input/` can name the PDF and teams. Use `--config input/<config-name>.yaml` to
load a different YAML config. The program identifies each team from the PDF
header and matches it to the configured team by name, so team entries may be
listed in any order. Each team's `setters` is an ordered list of jersey numbers:

```yaml
# yaml-language-server: $schema=./config.schema.json
pdf_file: input/match.pdf
teams:
  - name: TSV Ansbach
    setters: [8, 11]
  - name: DJK Augsburg Hochzoll
    setters: [16, 13]
```

Config files are validated against
[input/config.schema.json](./input/config.schema.json).
The YAML language-server schema directive at the top of each example config
also enables editor validation.
`pdf_file` and `teams` are required; the teams list must contain exactly two
teams. `setters` may be omitted when unknown. The optional `match_json`,
`point_by_point_json`, and `analysis_output_dir` fields default to `match.json`,
`point_by_point.json`, and `analysis`, respectively.
The first listed setter is the primary setter, and an empty list means the
setter is unknown. If multiple listed setters are on court at once, the first
listed is treated as the setter. When no setter is configured, rotation
analysis uses the jersey numbers on court instead of assigning Laeufer
positions. When setters are configured, both reports also list their starting
rotation positions set by set and whether each team starts on its own serve or
reception.

Point-by-point reconstruction is also saved as `point_by_point.json` by
default. It is generated from the saved `match.json` data. To rerun only the
reconstruction without reading the PDF, use:

```bash
python main.py --load-match
```

The analysis reads that generated `point_by_point.json`. It groups runs of
consecutive opponent points by the rotation the team remained in, and saves a
PNG distribution plot for each team plus the underlying counts and runs as
`rotation_run_distributions.json` in the configured analysis directory. When a
setter is configured, the legend identifies the active setter's position as
`Laeufer I` through `Laeufer VI`.

To rerun only the analysis from the existing point-by-point JSON, use
`python main.py --analyze-only`.

## Video scoreboard extraction

The `cell_classifier` backend classifies each of the four visible score cells
using OCR-free, whole-cell image templates trained on labeled video frames.
It reads the score independently, then uses the point-by-point reconstruction
to align readings with the match. After a longer gap it can resynchronize with
a later score; this does not verify the intervening rallies. The scoreboard's
top and bottom teams must appear in the same order as in the PDF match header.
Serving-team names in the CSV come from the match reconstruction, not from
independent recognition of the service icon.

If a non-final set jumps directly from its last-but-one score to the next
set's 0:0, the reset time is used for the set-winning rally, provided the
preceding score and reset are read in consecutive samples. That CSV row uses
the set counters from before the reset and the final points from the report.
If the transition cannot be established, the timestamp remains a placeholder.

Confirmed scores are added to the CSV as they are found. Each unverified
rally gets a row in match order with `hh:mm:ss.ms` in the `timestamp` column
and needs manual review;
they are written when a later score is confirmed or when processing ends.
The cell classifier also uses a placeholder if a score can be read but its
change was not bracketed by readable consecutive samples (for example, when
analysis starts after the score is already displayed). The final status is
failure unless every rally has a verified score and timestamp.
If consecutive point updates in the same set occur within five seconds,
the earlier rally boundary is replaced with a placeholder: the updates may
have been delayed or batched. The later visible update remains an approximate
outer boundary, not a confirmed rally-end time. Chains of rapid updates can
therefore leave several consecutive rally boundaries unknown.
The times are sampled estimates (normally within one sampling interval), and
template classification can still make mistakes; review suspicious results.

Each rally row also has `start_timestamp` and `end_timestamp`. The end is the
same scoreboard-change time as `timestamp`, which is retained for compatibility.
The start is an approximation: the preceding
rally's end, or the end of a subsequent timeout. It is not a detected whistle.
The first rally's start and boundaries following an unverified rally or
timeout are placeholders (`hh:mm:ss.ms`).

### Timeout banners

Timeout detection is always enabled and compares a cropped image of the
timeout **label** visually; it does not use OCR. By default it uses the static
[`Auszeit` label template](./training_data/scoreboard/bvv/timeout_banner_template.png)
cropped from the supplied example; it is reused, not extracted from each video.
A different scoreboard style or language may require its own
template. Blue extensions with different labels, such as `Satzball`, are not
timeouts.

The CSV has an `event_type` column: `rally` or `timeout`. Each timeout occupies
one row ordered by its start, with its two boundaries in `start_timestamp` and
`end_timestamp`; its `timestamp` field is empty because it is an interval.
For timeout rows, `timeout_team` identifies the team whose scoreboard row
contains the banner; the score and serving-team columns are empty. Start and
end refer to the banner appearing and disappearing, not necessarily the
precise start and end of the actual stoppage. They have the same sampling
precision as rally timestamps. An unreadable or out-of-video boundary is
written as `hh:mm:ss.ms` and needs review. A timeout currently in progress
also has an `hh:mm:ss.ms` end until the boundary is confirmed.
The detector can miss a banner that is too short, occluded, or unlike the
template; a successful rally analysis does not prove that all timeouts were
detected.

Confirmed rally and timeout events are written during processing, with
approximate rally starts calculated from the events known so far. The CSV is
atomically replaced after each confirmed event; later observations can revise
the ordering or a start boundary. If processing is interrupted, the CSV
contains the events confirmed up to that point, not the full match.
Placeholder rows retain their match order, but their exact position relative
to nearby timed events cannot be established.

Install the optional video dependencies:

```bash
python -m pip install -r requirements-video.txt
```

Train the classifier from labeled samples. Each CSV row identifies a timestamp
and the visible scores in top-to-bottom scoreboard order:

```csv
timestamp_seconds,top_sets,top_points,bottom_sets,bottom_points
422,0,0,0,0
423,0,0,0,1
```

```bash
python train_video_scoreboard_classifier.py \
  --video input/D3_Ansbach_Altdorf/TSV\ Ansbach3_\ TV\ Altdorf3_17.10.2026.mp4 \
  --labels input/D3_Ansbach_Altdorf/scoreboard_cell_training_samples.csv \
  --model training_data/scoreboard/bvv/scoreboard_cell_templates.json \
  --whole-cells
```

For another scoreboard style, provide independently checked examples of the
displayed set and point values, including both rows and multiple appearances
where possible, and train a separate model. The example templates cover
scores seen in the sample frames, not every possible score: missing or
ambiguous values may still need manual review. The detector is designed for
the sample's two-row blue scoreboard in the upper-left; it is not a general
scoreboard locator. It re-detects bounds for each sampled frame, keeps the
crop stable across small detection jitters, ignores a blue timeout extension
on one row, and reuses the last detected crop if detection temporarily
fails. `scoreboard_region` can be set to a tight
normalized `[left, top, right, bottom]` crop if automatic detection fails.
Training includes nearby crop variants so small differences in automatically
detected bounds do not necessarily require a new model.
If a stable crop is unreadable, a nearby detected crop may be used only when
its complete reading agrees with the readable cells in the stable crop and
other complete nearby readings that agree with those cells do not conflict.

The older `digit_classifier` backend remains available with its own digit
model and training command (omit `--whole-cells`). The legacy `image_changes`
backend only detects changes in the expected score
cell. It does not classify the digits and therefore cannot report a verified
success, even if its candidate count happens to equal the rally count. The
legacy `tesseract` and optional `transformers` backends remain available; this
classifier does not use either of them.

Video analysis is optional. Add a `video_scoreboard` section to a normal
match config to run it after the required PDF has been parsed and its
point-by-point reconstruction generated:

```yaml
pdf_file: input/configured_match.pdf
teams:
  - name: TSV Ansbach III
  - name: TV Altdorf III

video_scoreboard:
  backend: cell_classifier
  video_file: input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4
  scoreboard_format: bvv
  output_file: analysis/score_progression.csv
  start_time_seconds: 422
  sample_interval_seconds: 1.0
  stable_observations: 2
```

`scoreboard_format` defaults to `bvv` and selects assets in
`training_data/scoreboard/<format>/`: `scoreboard_cell_templates.json` for
the cell classifier and `timeout_banner_template.png` for timeout detection.
The supplied BVV assets were trained or cropped from the example scoreboard;
they may not work for every BVV overlay. For another format, provide both
assets in its folder, or override their paths with `classifier_file` and
`timeout_template_file`. Missing assets produce an error. Format names may
contain only letters, digits, underscores, and hyphens.

`start_time_seconds` skips stream preroll before the match starts and defaults
to `0`. It does not shift the timestamps in the CSV; they remain relative to
the beginning of the stream. The sample config starts at 422 seconds (07:02).
The CSV header is created when analysis begins and confirmed events are
written as processing continues, so the file can be monitored during the run.

The point-by-point reconstruction guides the optional video pass: accepted
scores must occur in the expected match sequence and use the reconstruction's
team names and ordering. The PDF report is still generated without video when
this section is omitted.

## Experimental court and ball annotation

The local annotation tool is an initial step toward video scouting. It does
not track the ball or classify serves. It keeps manual annotations separate
from the scoreboard CSV, so running it will not overwrite a manually adjusted
rally timestamp. Install the optional video dependencies listed above and use:

```bash
python video_annotator.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  --annotations input/D3_Ansbach_Altdorf/video_annotations.json \
  --time 399
```

The command opens a local browser page; it prints the address if the browser
does not open. Keep the command running while working and stop it with Ctrl+C
when finished. The server listens only on `127.0.0.1`; do not share its
unguessable URL. Use `--no-browser` to open the printed URL yourself.

Seek by frame or approximate time, step one frame at a time, or use **Play**
and **Pause** with a replay-speed field from 0.01× to 4×. Manual seek and frame
stepping pause playback. Playback uses native MP4 range streaming rather than
fetching a JPEG for every frame, so replay speed should track the selected
multiplier instead of server frame/JPEG decoding. Set and rally numbers generate
the rally label automatically. The scoreboard CSV defines the ordered
set/rally labels and approximate rally start/end windows. It is therefore the
default source of the rally label for navigation and for existing frame labels.
An explicit rally boundary from `N`/**Next rally** or a set/rally-number change
overrides the CSV window for that boundary until the next CSV rally start.
The serving team is filled from
`analysis/score_progression.csv` when that file is available; use
`--score-progression` for another CSV. Use zoom plus scroll to mark tiny balls.

Keyboard shortcuts:

- `B`: pause, mark one ball point, and resume if playback was running.
- `b`: mark serve interval start.
- `s`: mark the serve strike.
- `I`, then a position click, then `p/n/f/w/c/u`: mark
  player/net/floor/wall/ceiling/unknown interaction.
- `S` then `a/m/n`: mark the current serve ace/service mistake/neither.
- `Space`: start/pause replay.
- Shift+Arrow Left/Right: jump backward/forward by one second.
- Shift+Arrow Up/Down: double/halve replay speed.
- Alt+Arrow Left/Right: go to the preceding/next frame.
- `Ctrl+S`: save annotations.
- `N`: advance to the next rally label and mark the current frame as its explicit start.
- `Escape`: cancel a pending interaction or chord.

Ctrl+S is not just a browser-state update: it posts the complete document to
the local server, writes it with an atomic replacement, fsyncs the file and
containing directory, and only returns success after that flush completes.
Repeated Ctrl+S presses queue one follow-up save of the latest document rather
than disabling saving or overwriting newer changes. Unsaved changes are also
backed in browser local storage and restored on the next page open.

Floor, wall, ceiling and unknown interactions are saved with `ends_rally: true`
and produce rally-ending evidence in the timeline classifier. Player
interactions do not end the rally. Net interactions do not end the rally
automatically because a net touch can occur after the first or second team
touch and the rally may continue.

The serve interval has no end marker. Its start is the annotated
setup/toss/pre-serve cue and the separate strike frame ends the serve action.
For court corners, choose **Four court corners**
and click the four positions in any order: the upper two become far and the
lower two near, with left/right determined from image coordinates. Check the
labels; if perspective makes that assignment ambiguous, mark the individual
corners instead. For the ball, choose **Ball point (one click)** and mark the
visible center, or use the legacy **Ball bounding box** mode for an approximate
two-click box. Press **B** to pause, mark one ball point, and resume automatically
if playback was running. A box is still accepted for existing annotations.
Choose the
near- and far-side serving regions separately: include where the ball is
likely to be struck or first visible, not just the server's feet. Click at
least three corners and press **Finish polygon**. Corners are sorted around
their center by default; inspect the preview. For a concave region use
**Use clicked order** and click around its boundary. Existing rectangular
regions remain valid and need not be redrawn. These are
approximate image regions, not legal service-zone boundaries. If the server
is off-screen, mark a useful visible edge as uncertain or leave that region
unmarked; the ranking never requires the ball to be inside it. Left and right refer to the image,
not the teams. Mark uncertain or occluded features as such. Set a rally label
(for example `1-01`) and split for each labeled frame; choose **Save
annotations** explicitly. Existing annotations can be reopened with the same
command. The tool refuses a different video, an externally modified
annotation file or a stale save from another tab rather than silently
overwriting it. The saved identity
includes dimensions, frame count, frame rate, file size and a SHA-256 hash of
the first and last MiB, not a full-file hash.

The eight optional landmarks are stored as normalized image coordinates with
their source frame and an uncertainty flag. They do not yet calculate a
homography or map teams to court sides. A floor homography would not locate
an airborne ball in court coordinates. Frame indices are the primary time
reference; displayed seconds use nominal frame rate and may be inaccurate for
variable-frame-rate videos. On such videos, verify the frame visually.
Annotations describe one ball per frame; `occluded` means its position is
unknown and `absent` means it is not visible in the frame. Unlabeled frames
are not negative examples. The annotator derives the active rally label from
the CSV window or an explicit `start_frame`; do not create a new rally label
for every accidental visit to a later frame. Mark all related frames from the
same rally with the same rally label and split. Changing the set/rally number
or pressing `N`/Next rally at a rally boundary records that boundary explicitly.
When the server starts, it normalizes existing frame labels, serve marks and
interactions so stale labels such as `1-04` do not scatter one CSV rally across
multiple JSON rally records. The migration is persisted on an explicit save
and is idempotent on restart.

After annotating representative development and held-out test rallies, run a
deliberately simple color-candidate baseline:

```bash
python evaluate_ball_baseline.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  input/D3_Ansbach_Altdorf/video_annotations.json \
  --split test --color yellow
```

Use `--split development` while experimenting and `--color green` for a
green-ball comparison. The fixed HSV thresholds are a crude baseline, not a
trained detector; colors, lighting, blur, small objects and distractors can
make it fail. Each connected color component of 3–900 pixels is a candidate.
A candidate matches if its centroid lies within the labeled box. The JSON
report gives visible-frame recall, candidate precision, false candidates,
per-frame counts and excluded occlusions; absent frames count toward false
candidates. A null metric has no applicable denominator. Test and development
labels must have rally identifiers, and the same rally cannot appear in both
splits. A single video or a few annotated frames cannot establish reliability
across matches or ball types.

### Automatic candidate experiment

This second experimental baseline proposes ball locations without a manually
marked position in the target frame. It ranks yellow components by changes
within a small patch compared with three frames earlier:

```bash
python experiment_ball_candidates.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  input/D3_Ansbach_Altdorf/video_annotations.json --split development
```

The JSON output lists candidate positions (normalized coordinates), motion
scores and the rank of the first candidate inside each visible-ball box.
Totals include the number of frames with a candidate in the box, top-one and
top-five hits, and false candidates. Occluded frames and frames without an
earlier comparison frame are excluded. Candidates are generated independently
of the labels; the annotations are used for evaluation only. Multiple color
components inside a ball box count as at most one hit, with remaining
components counted as false candidates. A candidate inside a box is not
proof that the component is part of the ball.

The thresholds and three-frame comparison were explored on the provided
development frames; these results are not independent test accuracy.
Unrelated moving yellow objects can rank first, while stationary, blurred,
occluded or non-yellow balls may be missed. The score is not confidence.
The rally field must identify actual rallies before using `--split test`, and
entire separate rallies must be held out for meaningful evaluation.

### Short seeded ball-tracking experiment

The following optional experiment starts from an existing **visible-ball**
annotation, then looks for a similar image patch in the next frames. It does
not modify annotations and is not an automatic ball detector:

```bash
python experiment_ball_track.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  input/D3_Ansbach_Altdorf/video_annotations.json \
  --start-frame 26585 --steps 14 --preview ball_track_preview.gif
```

The command prints frame-by-frame boxes in pixels, match similarities, the
reason tracking stopped and, when available, comparisons with other labeled
frames. The optional preview GIF is created only if the destination does not
already exist. The default 35-pixel search radius and 0.5 minimum similarity
are experimental; change them with `--search-radius` and `--min-similarity`.
The GIF includes a magnified view of each candidate; previews are limited to
300 steps to control memory usage.
The method can follow a wrong object even at high similarity, especially
during occlusion or contact. Similarity is **not** a probability or a
reliability guarantee. Review every proposed box, and do not treat these
predictions as ground truth. This experiment is specific to the seed and
short clip; it does not establish accuracy on unseen rallies or other matches.

To try an automatic starting point instead, add `--auto-seed-rank 1` to the
command. This selects the highest-ranked motion candidate at the starting
frame and uses a 24×24 pixel box; `--auto-seed-size` changes the box size and
other candidate ranks may be selected explicitly. It does not use or change
the starting frame's annotation. If the proposed candidate is wrong, the
entire track may be wrong. Inspect the preview and do not assume rank 1 is
the ball. The automatic proposal currently only supports yellow candidates.

### Competing ball-track hypotheses

The next experiment starts several tracks from moving-yellow candidates and
branches between nearby candidates as the video advances:

```bash
python experiment_ball_hypotheses.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  input/D3_Ansbach_Altdorf/video_annotations.json \
  --start-frame 26585 --steps 60 --preview ball_hypotheses.gif
```

The GIF shows up to three surviving hypotheses in green, cyan and magenta.
They can be minor variations of the same path, not necessarily independent
alternatives. A point is drawn only when observed; no location is invented
for missed frames. The JSON reports each path's observed frames, gaps,
displacement, initial candidate rank and a **ranking score**. Detection does
not use the annotations; where labels exist, comparisons are added afterward.
If all tracks are lost, their last observations remain in the output with
the stop reason and missing-at-end count. Preview files are never overwritten
and are limited to 120 steps.

Every result and trajectory has `review_required` and a null confidence:
the ranking score is an uncalibrated heuristic, not the probability that a
track or a rally outcome is correct. The algorithm can follow a player or
other moving yellow object, merge competing paths, miss stationary or
non-yellow balls, and lose the ball at contacts. A successful track does not
establish that a serve, ace or error was correctly classified. Rally- and
serve-level confidence needs independent labeled examples and calibration.

### Experimental scan of a rally's serve

This first exploratory scan uses a row of the scoreboard CSV as a **search
window**, then searches short independent segments for moving ball-like
candidates. It does not yet reliably detect the serve contact, reception or
outcome; those fields remain `unknown` and require review.

For example, to examine the first rally around the far-side serve:

```bash
python experiment_serve_scan.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  analysis/score_progression.csv --rally 1 --start 403.8 --end 405.8 \
  --preview serve_scan.gif --preview-segment 2 > serve_scan.json
```

The second segment starts around 06:44.3, where the far-side server is
making the serve. This is a manually selected video interval, not an
automatically detected serve. The overlay can track the wrong object and
the candidate tracker may stop before the segment ends.
In particular, in this preview the highlighted candidate is on or near a
receiving player rather than the ball; it is an example of a tracking failure,
not a successful serve track.

`--rally` counts rally rows from 1, ignoring timeout rows. Omit `--start` and
`--end` to scan the entire approximate CSV window, which can take minutes;
timestamps must be verified and the specified subwindow must lie inside it.
The CSV start and end are scoreboard-based estimates, not actual serve and
rally-end times; scoreboard delays, gaps or missing events can make a window
wrong. Times use nominal FPS. Inspect the video if uncertain.

Optionally add `--service-zone LEFT TOP RIGHT BOTTOM`, using normalized
image coordinates from 0 to 1, to list motion tracks starting in a
user-supplied serving-area rectangle. Use the correct zone for the serving
team and court side; the program does not infer that mapping. A motion
proposal's first observed time and position are **not necessarily the
service contact**. A direction change is only a possible contact, and
competing tracks may instead follow players or unrelated objects.

The JSON retains up to three tracks per half-second segment, their points,
abrupt changes, stop reason, processed end frame and `review_required` status.
If tracking ends early, the remainder of that segment is not analyzed. The
next segment begins a new search. `trajectory_links` proposes continuations
between nearby observations, and across gaps of up to 1.5 seconds when both
ends are near the top of the image. These links provisionally assume a
continuous ball flight, but might connect unrelated objects. A link records
the unobserved frame interval, not invented positions. Missing or misleading
candidates, cropped/letterboxed footage and objects near the edge can prevent
or mislead reacquisition. A near-edge disappearance is a *possible*
image-edge gap only, not a confirmed exit. No missing track is treated as an
ace or an error. Preview files must be new; choose their segment using the 1-based
`--preview-segment`. Output confidence is null until validated and
calibrated against separately labeled serves.

To visually review a particular proposed link, append for example
`--link-preview linked_flight.gif --link-index 2`. The index is 1-based in
`trajectory_links`; the preview draws markers only for observations in the
two chosen fragments and labels the interval between them as unobserved.
It is a hypothesis, not proof the two fragments are the same ball.
Adjacent fragments can link when their centers differ by up to 40 pixels per
elapsed video frame. This uncalibrated image-space tolerance allows faster
motion at a segment boundary, but can also link unrelated objects.

`reception_candidates` contains visible abrupt direction changes along
possible post-gap continuations, including changes spanning adjacent segment
boundaries. It follows at most four post-gap fragments and requires a proposed
top-edge gap; it does not search for receptions on an entirely visible serve.
Each candidate identifies its source link and post-gap tracks. Turns in the
same frame and 12-pixel coordinate bins are grouped. Multiple nearly identical
paths may support the same candidate; they are not independent evidence.
`supporting_paths` records one retained path per source/target link for the
group; the primary path is the one previewed.
It is not necessarily a reception: it could be another
contact, tracking error or unrelated motion. Turns are not inferred through
missing frames. The `reception` result remains unknown and its confidence
unset until an actual contact is verified.

For the first-rally example, use `--segment-seconds 0.25` with
`--reception-preview reception_candidate.gif --reception-index 1`. The GIF
shows the selected source and post-gap path, sampled every second frame with
the candidate frame included; frames without observations have no marker.
Candidate indices are 1-based and the file must not already exist.

### Experimental set-wide serve review

To scan the approximate scoreboard windows for a set and create a local,
seekable review report:

```bash
python experiment_serve_batch.py \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  analysis/score_progression.csv --set 1 --output serve-review-set-1 \
  --segment-seconds 0.25 --workers 4
```

The output directory must not already exist. Open its `index.html` in a browser,
then choose the original video using the file selector. The file stays local;
the buttons seek to two seconds before the approximate window start or a
candidate time. Each completed scan has a `rally-NNN.json` file with the full
trajectories and `summary.json` contains the per-rally review data. Rally
numbers in the filenames and JSON count all rally rows in the CSV; the report
also shows the rally number within the selected set. If a set counter increments
on the same row as the winning point, that rally remains in the previous set;
otherwise set selection uses the row's set counters.
If the integrated browser cannot open a local file, serve only the output
directory on the local machine and open `http://127.0.0.1:18768/`:

```bash
python -m http.server 18768 --bind 127.0.0.1 --directory serve-review-set-1
```

Stop that server with Ctrl+C when finished.

With `--annotations path/to/video_annotations.json`, the scan also reports
`net_region_changes`: direction-change proposals whose image positions fall
in a broad band around the two annotated net-top endpoints. The annotations
must match the video and include both endpoints. Their uncertainty flags are
retained. A 2D overlap does **not** locate the ball in 3D or prove a net
contact: a player, unrelated object or ball elsewhere in depth can appear in
the same image region. Both within-fragment turns and linked post-gap turns
are included, and remain unverified. In the first-set review, rally 26's
reviewed net service error has a proposal around 22:12.324, but other rallies
also produce net-region proposals, including an ace.

The report also lists expandable `visible_motion_paths`: long movements
linking at least three adjacent fragments, even when no off-screen gap is
detected. Each path greedily chooses the next fragment using its recent
direction, up to six fragments, and must span at least 10% of image width.
The times mark the first observed motion, not necessarily serve contact.
These coarse heuristics can join unrelated objects, miss real flights, or
follow later rally play; their confidence is unset. Their JSON track
references retain the observations and do not fill missing frames.

To recompute links, visible paths and optional net-region cues from a previous batch without
reprocessing its video frames, use a **new** output directory:

```bash
python experiment_serve_relink.py serve-review-set-1 \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  analysis/score_progression.csv --annotations \
  'input/D3_Ansbach_Altdorf/video_annotations.json' \
  --reviews set-1-serve-reviews.json \
  --output serve-review-set-1-relinked
```

Video identity, CSV hash, rally windows and segment length are checked. The
saved tracks and incomplete-coverage information are not changed. Omitting
`--annotations` drops any prior net-region cues, which would otherwise be stale.
Omit `--reviews` if no exported review is available. When supplied, its video,
CSV and set are checked and its human decisions and notes are prefilled; they
are not treated as automatic classifications.
The relinked full-window first-rally scan proposes a turn at 06:45.520,
one frame before the manually inspected 06:45.536 reception candidate. The
location, timing and off-screen link remain approximate and require review.

The scan searches the complete available scoreboard window, not a known
serve time. A candidate may therefore be a later rally contact, a player or
other unrelated motion. It only proposes turns after a possible top-edge gap,
not all receptions. To avoid near-duplicate buttons, the report lists up to ten
candidate times at least half a second apart, in chronological order rather
than by likelihood; individual JSON files retain all candidates. Early-stopped segments leave parts of the window
unanalysed. Missing or invalid window boundaries are reported as not scanned,
not filled in or interpreted as a serve outcome. When consecutive rallies
have unknown shared boundaries but known outer boundaries, their combined
window is scanned once and shown separately. It lists multiple ranked
serve-motion hypotheses across the window, without assigning them to rallies
or assuming their number equals the number of serves. The seek times are first
observations, not verified contacts, and scores are not probabilities.
Rallies in the shared window receive no automatic outcome scores. Shared
results are retained when relinking or evaluating a scan. Scoreboard windows can also be inaccurate even
when timestamps are present. Processing a full set can take a long time.
For example, an earlier full-window pass on the first rally missed the known
06:45.536 reception candidate even though the hand-selected 403.8–405.8
second scan found it. The revised boundary tolerance recovers a nearby
proposal, but segment alignment and early tracking loss still affect
recall; a blank or unrelated proposal is not evidence that no contact occurred.

For later evaluation, optionally select an outcome and enter a note for each
reviewed rally, then use **Export reviews**. The browser downloads a JSON file
you can share; selections are not saved automatically and are lost on reload.
The export is review data, separate from the automatic scan and scoreboard CSV.
It records the analyzed video identity and CSV hash. The browser checks the
selected video's size but does not independently verify its hash.
Use **Import previously exported reviews** to resume a review in the original
or a relinked report. The file's video identity, CSV hash, set and rally numbers
must match; imported rows replace the corresponding current selections, while
other rows are left unchanged. Export again to save subsequent edits.

Automatic outcomes remain `unknown` with null confidence: these experimental
tracks alone cannot establish that play continued, that a serve was an ace,
or that it was a service error. If a person has actually reviewed a rally and
confirmed that play continued after the reception, add for example
`--confirmed-continuing-rally 1` (repeatable, using global CSV rally numbers).
The report records that separate human conclusion as neither an ace nor a
service error; it is not an automatic classification. Do not use this flag
for an unverified direction-change candidate.

### Experimental outcome evaluation using reviews

The following experiment uses the existing batch results and exported human
reviews; it does not rescan the video or change the scoreboard CSV:

```bash
python experiment_serve_outcomes.py \
  serve-review-set-1/summary.json set-1-serve-reviews.json \
  analysis/score_progression.csv --output serve-outcome-evaluation \
  --holdout-from 29 --exclude 22
```

The output directory must be new. The review export, scan, and CSV must match
in video identity, set and CSV hash. The holdout begins at the specified
global rally number: only earlier reviewed rallies tune the threshold;
later reviewed rallies evaluate it. Unreviewed and explicitly excluded rallies
are not evaluated. For this match, rally 22 is excluded because its note
describes a repeated serve and the outcome label is ambiguous. `evaluation.json`
records the model, splits, predictions, confusion matrices and baselines;
`index.html` displays a per-rally review table.

The prototype counts post-gap direction-change proposals at least half a
second apart across the approximate scoreboard window. It learns a threshold
on the development reviews, optimizing macro recall over the outcomes
present there, then combines the count with the point winner inferred from
successive scoreboard scores. Low counts suggest ace or service error
according to the point winner; larger counts suggest neither. Missing scans,
invalid score transitions or unknown serving teams yield `unknown`.
The original scan remains unchanged. Every prediction requires review and has
null confidence: the proposals are not verified ball bounces, and the window
can include motion before or after a rally. A point may also result from
another fault or a replay.

On the initial 40 reviewed rallies, excluding the repeated serve, development
rallies 1–28 gave 24/27 correct with a threshold of two grouped proposals.
The later reviewed holdout gave 6/12 correct, versus 8/12 for a baseline
using only the point winner and 9/12 for always predicting neither. It caught
all three held-out aces but falsely predicted six other rallies as aces or
service errors; there were no held-out service errors. These small, same-match
numbers are exploratory, not calibrated confidence or evidence of
generalization to another match. In particular, do not use these hypotheses
as established serve statistics. Better serve/contact annotations and a
separate match for evaluation are needed.

### Experimental motion sequences and outcome scores

The sequence evaluator uses an existing batch and matching reviews without
rescanning the video:

```bash
python experiment_serve_sequences.py \
  serve-review-set-1 set-1-serve-reviews.json analysis/score_progression.csv \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  --output serve-sequence-evaluation --exclude 22
```

The output directory must be new. Video identity, CSV hash, rally windows and
segment length are checked. If the CSV was changed since exporting reviews,
they must first be reconciled with the updated scan; do not simply replace
their hashes. The report includes all candidate sequences, their track
references and possible top-edge gaps. A candidate may be a serve followed
by a contact, but there is currently no serving-side or player-location
detector to establish that. A direction change is checked over two observed
frames on each side when available; missing frames remain unknown, and a
multi-frame reversal can still follow the wrong object.

The experimental scores for ace, service error and neither sum to one, but
are **not calibrated probabilities**. They come from smoothed class
frequencies, the scoreboard point winner and a coarse cue from the latest
1.5-second cluster of motion sequences. That cluster can be unrelated motion
or a later rally event, not the serve. A missing sequence is not treated as
proof that the ball was untouched. Scores and track proposals are for review
only; the report continues to show automatic outcomes as unknown.

For each reviewed rally, the model is fitted without that rally's label.
`evaluation.json` includes the scores, training class counts, candidate
provenance, confusion matrices, log loss and Brier score against a score-only
baseline. The excluded replay is not used in training or evaluation. This
set also influenced the experimental design, so the leave-one-rally-out
numbers are exploratory rather than an independent test. In the first-set
development run, sequence scores had the correct top category on 32/49
rallies versus 35/49 for score-only; the sequence model ranked ace highest
for 3/15 reviewed aces and service error highest for 0/1 reviewed service
errors. The latter rally has no service-error training example in its
leave-one-out fit. No reliable calibration or generalization can be claimed
from this set; more reviewed service errors and another match are needed.

To try serving-region and flight ranking instead of the latest-motion
heuristic, first mark and save near/far regions in the annotation tool, then
run the same evaluator with:

```bash
python experiment_serve_sequences.py \
  serve-review-set-1 set-1-serve-reviews.json analysis/score_progression.csv \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  --output serve-ranked-review --exclude 22 --rank-serves \
  --annotations input/D3_Ansbach_Altdorf/video_annotations.json \
  --near-team 'TV Altdorf III'
```

`--near-team` is the team on the camera-near side **at the start of this
set**, exactly as named in the CSV; do not assume it remains the same in
another set. If the sides switch during this set, add `--switch-before N`
with the **global** number of the first rally after the switch. No switch is
inferred automatically. Omit `--near-team` when unknown: either annotated
region can then contribute, without assigning a serving side. Regions and
the whole `--annotations` option are optional; `--rank-serves` also works
with motion alone.

The ranking considers image-space speed, distance and straightness over
consecutively observed frames before a proposed turn, plus a soft bonus for
proximity to the relevant serving region. Uncertain regions receive less
weight. If a region is within 1% of an image edge, a first observation
outside it is not penalized: the server or initial ball flight may be
off-screen. When both regions and the serving side are known and the initial
observations start inside the serving region, a small image-direction hint
points toward the opposite region. Because a ball is airborne and perspective
distorts its path, this is only an approximate image cue. The ranking does not
infer a path across an off-screen gap, require a region
match or prove which side the airborne ball occupies. The ranking number is
not a probability. Short moving fragments ending near an image edge are also
retained even without reacquisition; their exit and continuation are unknown.
The highest-ranked hypothesis supplies the experimental
outcome cue; the report retains alternatives, and the same-set evaluation
remains exploratory. Serves, reception, outcomes and scores still require
review, especially when the server or ball is outside the frame.
The scorer uses the CSV serving team and the explicitly supplied camera-near
team to choose the relevant region. When the side mapping is unknown it does
not assume a serving side. The report also shows possible downward-then-upward
motion near the serving area before a candidate as a **possible pre-serve
bounce**. It may be another object or later play; currently it does not
change candidate rankings or outcome scores, and the absence of a detection
does not rule out bouncing.

On the first-set development run with separately created, uncertain provisional
regions and the earlier ranking, this produced 39/49 correct top outcome scores versus 35/49
for score-only. It ranked ace highest for 8/15 reviewed aces and service error
highest for 0/1 reviewed service errors. The known first-rally serve/reception
candidate was ranked fourth, not first. These data influenced development and
the regions are not user-verified, so the numbers are not an independent test.

With the user's regions and the earlier edge-aware ranking, the same-set evaluation
gave 37/49 correct top scores versus 35/49 for score-only; the mean Brier
scores were 0.351 and 0.349 respectively (lower is better). Ace was highest
for 12/15 aces and service error for 0/1 errors. The reviewed first-rally
flight ranked first, but the near-side flight candidates for rallies 9 and 10
ranked fourth and fifth. These examples are developmental rather than an
independent test; the scores remain uncalibrated.

The report also flags an ace score of at least 40% for review and reports
true flags, false flags and missed aces on the reviewed evaluation set. This
threshold does not change automatic outcomes and is not a calibrated probability.
The experimental outcome model also uses a possible side-edge continuation
with no compatible re-entry in two seconds, and a horizontal reversal near
the net followed by a mostly downward flight. It only measures consecutively
observed points and requires at least 95% scan coverage for the two-second
check. Neither cue proves ball identity, a net contact, the ball's absence
from the image, or that the rally ended; an undetected net pattern is not
treated as evidence against a fault.

To score a different set, first run the ranked evaluator above on reviewed
training data. Scan the target set with `experiment_serve_batch.py`, export an
empty review file from its report, then run:

```bash
python experiment_serve_sequences.py \
  serve-review-set-2 set-2-serve-reviews.json analysis/score_progression.csv \
  'input/D3_Ansbach_Altdorf/TSV Ansbach3_ TV Altdorf3_17.10.2026.mp4' \
  --output serve-ranked-set-2 --rank-serves \
  --annotations input/D3_Ansbach_Altdorf/video_annotations.json \
  --near-team 'TSV Ansbach III - a.K.' \
  --training-evaluation serve-ranked-review/evaluation.json
```

The training evaluation must have the same video, CSV, annotations and feature
version and must be from a different set. Its excluded and unreviewed rallies
are not used. Target reviews do not enter training; after reviewing and
exporting them, rerun with the same training evaluation into another new
directory to calculate target-set metrics. A different set in the same match
is not an independent-match test. Very short or very long scoreboard windows
are flagged for manual verification because they can span missing boundaries,
breaks, or unrelated play.

To compare reviewed outcomes from multiple compatible sequence evaluations,
create a local scatter report:

```bash
python experiment_serve_report.py \
  serve-ranked-review/evaluation.json serve-ranked-set-2/evaluation.json \
  --output serve-match-review/index.html \
  --flag '75=Scoreboard window may contain multiple rallies'
```

Each circle represents a human-labeled rally; its axes are the reviewed and
highest-scoring model outcomes, and its radius reflects that primary score.
Scores are uncalibrated, not validated probabilities. Excluded examples appear
with dashed outlines but do not enter accuracy; red outlines mark flagged
windows. The report separates same-set development results from the later-set
evaluation, and lists unlabeled and unscored rallies rather than counting them
as correct or incorrect. Open the report and its linked set reports from a
local server rooted at their common parent directory.

### Cross-match rally scouting data

The living roadmap is in [`plan_phase_2.md`](./plan_phase_2.md). The first
cross-match milestone is a versioned rally record, not a trained outcome model.
It stores match identity, court context, serve interval, ball observations,
interaction timeline, human outcome and test split. It deliberately separates
manual evidence, detector evidence and inferred evidence.

Create a match document in Python with `new_scouting_match()`, append validated
rally records, and merge complete match records only after validation:

```bash
python rally_scouting.py validate match-a.json match-b.json
python rally_scouting.py merge match-a.json match-b.json \
  --output rally-scouting-dataset.json
```

The merge output has one combined rally list with `match_id` attached and can
be exported into future detectors or training splits. It does not mark
unobserved interactions as absent. The timeline classifier requires complete
ball tracking and a confirmed serve, and its outcome remains `unknown` for
missing or ambiguous evidence. It also does not calibrate confidence; every
score or confidence left by future models must be validated on held-out
matches.

The video annotator now also stores rally-level serve and interaction labels:

- `serve interval start/end` and `Mark serve strike` record approximate
  serve timing and position;
- `player`, `floor`, `net` and `unknown` modes mark interaction points on the
  selected frame;
- outcome and tracking-status controls record conservative manual evidence;
- `Rally` and `Split` labels remain separate from the scoreboard CSV.

The labels remain backward compatible with older annotation JSON files. Export
manual ball boxes as a YOLO-style dataset without installing a detector:

```bash
python export_ball_dataset.py \
  --match 'match-a|input/match-a/video.mp4|input/match-a/annotations.json' \
  --match 'match-b|input/match-b/video.mp4|input/match-b/annotations.json' \
  --output ball-training-dataset
```

Visible boxes become class `0: ball`; visible point labels become a small
approximate box (12 pixels in each direction at 1920px export width) and absent
frames become negative labels. Occluded frames are excluded. Development and test frame splits become
`train` and `test`; the export rejects a rally assigned to both splits. The
manifest records video, frame, rally and normalized box provenance. It also
writes a `dataset.yaml` for optional external training. The export does not
train or validate a model and must not be evaluated without complete held-out
matches.

Optionally fine-tune a detector after the dataset contains disjoint, complete
matches for training and testing:

```bash
python train_ball_detector.py ball-training-dataset/dataset.yaml \
  --output ball-detector-run --epochs 100 --imgsz 960
```

The trainer refuses overlapping train/test match identities, fewer than 20
training samples or fewer than 10 test samples. It does not claim that the
result is calibrated or good on another gym. Importing Ultralytics is optional;
install `requirements-video.txt` before training.

To propose player/floor/net context for manually marked interaction frames,
use the OpenCV HOG person-box fallback:

```bash
python interaction_context.py \
  input/match-a/video.mp4 input/match-a/annotations.json \
  --rally 1-00 --output interaction-context.json
```

The report attaches review-only context to each interaction. It uses nearby
person boxes, the annotated net band and a low-floor image heuristic. It does
not identify players, prove contact or assign a calibrated confidence.
If this OpenCV build has no HOG person detector, person-box analysis remains
empty rather than crashing; the report can still show net/floor/unknown cues.

## Requirements

- Python 3.10 or newer
- Poppler's `pdftotext` command (`poppler-utils` on Linux)

Install the Python dependencies with:

```bash
python -m pip install -r requirements.txt
```

Install test dependencies and run the test suite with:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

## Desktop application

Start the native desktop interface with:

```bash
python desktop_app.py
```

Choose a score-sheet PDF, optionally enter each team's setter jersey numbers
in the order the teams appear in the PDF header, and start the analysis. The
application asks where to save the generated report. Leave setter fields empty
when the setters are unknown or for U14 matches. PDF processing requires
Poppler's `pdftotext` command to be installed and available on `PATH`.

### Build the Windows executable

Build on Windows itself (not in a Linux/WSL terminal), from the repository root.
You need:

- 64-bit Python 3.12 installed for Windows, including Tcl/Tk and the `py`
  launcher.
- A **standalone** Poppler for Windows build, which provides `pdftotext.exe`.
  The MiKTeX version is not suitable: it depends on an initialized MiKTeX
  installation on the recipient's machine. Download a packaged Windows build
  from [Poppler for Windows releases](https://github.com/oschwartz10612/poppler-windows/releases/latest),
  extract it, and set `POPPLER_BIN` to its `Library\bin` folder as shown below.
- An internet connection for the first build, so pip can install the build
  dependencies.

Open **PowerShell** and switch to the repository folder (adjust the path if
yours is elsewhere):

```powershell
cd C:\Users\volke\code\spieltags_analyse
py -3.12 --version
py -3.12 -c "import tkinter; print('Tkinter is available')"
```

Set the extracted standalone Poppler `bin` folder for the current PowerShell
window (replace the example path with the actual extracted folder):

```powershell
$env:POPPLER_BIN = "C:\path\to\poppler\Library\bin"
Test-Path "$env:POPPLER_BIN\pdftotext.exe"
```

The check should print `True`. If `POPPLER_BIN` is not set, the script uses
`pdftotext.exe` from `PATH`; it rejects MiKTeX-linked versions instead of
building an executable that depends on the recipient's MiKTeX setup.

Then build:

```powershell
.\build_windows.ps1
```

If PowerShell blocks the script, allow it just for the current PowerShell
window and run it again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\build_windows.ps1
```

The script creates a local `.build-venv` the first time, installs the
application and packaging dependencies, and builds the single-file GUI
executable. It bundles `pdftotext.exe` and its required DLLs. After making
changes to the application, run the same `.\build_windows.ps1` command again;
the build environment is reused and required dependencies are checked and
installed. The finished file is `dist\Spieltaganalyse.exe`. Copy that
executable to distribute it; recipients do not need Python, Tkinter, or
Poppler installed.
Close any running copy of Spieltaganalyse before rebuilding so Windows can
replace the existing executable.

For an existing executable that reports a MiKTeX setup error, rebuild it with
standalone Poppler and redistribute the new executable. Installing MiKTeX on
the recipient's computer is not required.

The build is not code-signed, so Windows SmartScreen may show a warning when
someone runs a newly built copy.


## Web upload service (Google Cloud Run)

The optional web service accepts a score-sheet PDF and setter jersey numbers,
then returns the generated report PDF. Each upload is processed in its own
temporary directory; uploaded files and generated intermediates are not
persisted. The upload limit defaults to 15 MiB.

Before deployment, create two Google Secret Manager secrets named
`spieltaganalyse-username` and `spieltaganalyse-password` and set their values
in the Cloud Console. Do not put credentials in the repository or deployment
command. Create a dedicated runtime service account and grant it access to
both secrets:

```bash
gcloud iam service-accounts create spieltaganalyse-runtime

gcloud secrets add-iam-policy-binding spieltaganalyse-username \
  --member="serviceAccount:spieltaganalyse-runtime@PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"

gcloud secrets add-iam-policy-binding spieltaganalyse-password \
  --member="serviceAccount:spieltaganalyse-runtime@PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"
```

Replace `PROJECT_ID` with the Google Cloud project ID. Build and deploy the
container from the repository root (requires an enabled Google Cloud project,
billing, and the `gcloud` CLI):

```bash
gcloud run deploy spieltaganalyse \
  --source . \
  --region europe-west3 \
  --service-account spieltaganalyse-runtime@PROJECT_ID.iam.gserviceaccount.com \
  --set-secrets AUTH_USERNAME=spieltaganalyse-username:latest,AUTH_PASSWORD=spieltaganalyse-password:latest \
  --allow-unauthenticated \
  --memory 1Gi \
  --cpu 1 \
  --concurrency 1 \
  --max 2 \
  --timeout 300
```

The service URL printed after deployment is used as the form action. In
WordPress, create or edit the page at
`https://www.tsv1860ansbach.de/volleyball/spieltagsanalyse`, add a **Custom
HTML** block, and paste in
[wordpress/spieltagsanalyse-form.html](./wordpress/spieltagsanalyse-form.html).
Replace `https://REPLACE-WITH-CLOUD-RUN-URL/process` with the deployed service
URL followed by `/process`. This native multipart form posts directly to
Cloud Run and downloads either the analysis report or a PDF containing the
error explanation; it does not depend on an iframe, JavaScript, or a WordPress
plugin. The service uses HTTP Basic authentication over HTTPS; the browser
prompts for the shared username and password when the form is submitted. The
service also hosts the same form at its `/` URL for direct access.

Setter fields correspond to the first and second teams named in the PDF header.
Enter jersey numbers separated by commas (for example `4, 12`), or leave a
field empty if the setter is unknown or for U14. The service responds with an
error PDF when the input is invalid, the match cannot be reconstructed, or an
unexpected processing error occurs.

Cloud Run allows unauthenticated invocation so the browser can reach the
application-level login challenge; the form and processing endpoint both
require valid credentials, and the service returns `503` if the secrets are
not configured. The health endpoint exposes only service readiness. The
shared credentials should be distributed only to intended users and rotated
by adding new Secret Manager versions and deploying a new Cloud Run revision.
Use a strong, unique password. Basic authentication is a simple
shared gate, not per-user access control or rate limiting: anyone with the
credentials can use the tool, so keep the upload size, single-request
concurrency, and maximum instance count bounded and monitor Cloud Run usage
and costs.
