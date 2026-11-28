"""Local browser interface for court and ball annotations."""

import argparse
import csv
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from video_annotations import (
    load_annotations,
    normalize_rally_assignments,
    read_frame,
    save_annotations,
    video_identity,
)


ROOT = Path(__file__).with_name("video_annotation_web")
MAX_BODY = 10 * 1024 * 1024


def file_contents(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def parse_clock_seconds(value: str) -> float | None:
    value = value.strip()
    if not value:
        return None
    parts = value.split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        if len(parts) == 2:
            hours = 0
            minutes, seconds = int(parts[0]), float(parts[1])
        else:
            hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
        if minutes not in range(60) or seconds < 0 or seconds >= 60:
            return None
        return hours * 3600 + minutes * 60 + seconds
    except (TypeError, ValueError):
        return None


def score_progression_state(
    path: Path | None,
    fps: float | None = None,
    frame_count: int | None = None,
) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {"rally_serving_teams": {}, "rally_count": 0, "rally_windows": []}
    required = {
        "event_type", "serving_team", "team_a_sets", "team_b_sets",
        "team_a_points", "team_b_points"
    }
    mapping: dict[str, str] = {}
    windows: list[dict[str, Any]] = []
    set_rally_counts: dict[int, int] = {}
    previous_sets = (0, 0)
    previous_points = (0, 0)
    with path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Score progression CSV is missing required columns.")
        for row in reader:
            if row["event_type"] == "timeout":
                continue
            if row["event_type"] != "rally":
                raise ValueError(f"Unknown CSV event type: {row['event_type']!r}")
            try:
                set_counts = (int(row["team_a_sets"]), int(row["team_b_sets"]))
                points = (int(row["team_a_points"]), int(row["team_b_points"]))
            except ValueError as error:
                raise ValueError("Score progression CSV has invalid set or point counts.") from error
            set_delta = (set_counts[0] - previous_sets[0], set_counts[1] - previous_sets[1])
            point_delta = (points[0] - previous_points[0], points[1] - previous_points[1])
            set_number = set_counts[0] + set_counts[1] + 1
            if set_delta in ((1, 0), (0, 1)) and point_delta == set_delta:
                set_number -= 1
            set_number = max(1, set_number)
            set_rally = set_rally_counts.get(set_number, 0)
            set_rally_counts[set_number] = set_rally + 1
            label = f"{set_number}-{set_rally:02d}"
            team = row["serving_team"].strip()
            if team:
                mapping[label] = team
            start_seconds = parse_clock_seconds(row.get("start_timestamp", ""))
            end_seconds = parse_clock_seconds(row.get("end_timestamp", ""))
            if (
                start_seconds is not None
                and end_seconds is not None
                and end_seconds >= start_seconds
            ):
                window: dict[str, Any] = {
                    "label": label,
                    "set_number": set_number,
                    "rally_number": set_rally,
                    "start_seconds": start_seconds,
                    "end_seconds": end_seconds,
                    "start_frame": None,
                    "end_frame": None,
                }
                if (
                    isinstance(fps, (int, float))
                    and fps > 0
                    and isinstance(frame_count, int)
                    and frame_count > 0
                ):
                    start_frame = max(0, min(frame_count - 1, round(start_seconds * fps)))
                    end_frame = max(start_frame, min(frame_count - 1, round(end_seconds * fps)))
                    window["start_frame"] = start_frame
                    window["end_frame"] = end_frame
                windows.append(window)
            previous_sets = set_counts
            previous_points = points
    return {
        "rally_serving_teams": mapping,
        "rally_count": len(mapping),
        "rally_windows": windows,
    }


def make_handler(video: Path, destination: Path, start_frame: int,
                 score_progression: Path | None = None):
    import cv2

    identity = video_identity(video)
    score_state = score_progression_state(
        score_progression,
        fps=identity["fps"],
        frame_count=identity["frame_count"],
    )
    if video.resolve() == destination.resolve():
        raise ValueError("The annotation file cannot overwrite the video.")
    data = load_annotations(destination, identity)
    normalized = normalize_rally_assignments(
        data,
        identity,
        score_state["rally_windows"],
        score_state["rally_serving_teams"],
    )
    if normalized != data:
        save_annotations(destination, normalized, identity)
        data = normalized
    original = file_contents(destination)
    token = secrets.token_urlsafe(32)
    revision = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def _send(self, status: int, content: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(content)

        def _authorized(self) -> bool:
            assert isinstance(self.server, HTTPServer)
            expected = f"127.0.0.1:{self.server.server_port}"
            return self.headers.get("Host") == expected

        def _send_video(self, head_only: bool = False) -> None:
            size = video.stat().st_size
            range_header = self.headers.get("Range")
            status = 200
            start = 0
            end = size - 1
            if range_header:
                try:
                    unit, bounds = range_header.strip().split("=", 1)
                    if unit != "bytes":
                        raise ValueError
                    first, last = bounds.split("-", 1)
                    if first:
                        start = int(first)
                        end = int(last) if last else size - 1
                    else:
                        suffix = int(last)
                        start = max(0, size - suffix)
                        end = size - 1
                    if start < 0 or start >= size or end < start:
                        raise ValueError
                    end = min(end, size - 1)
                    status = 206
                except (TypeError, ValueError):
                    self._send(416, b"Invalid byte range", "text/plain")
                    return
            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if head_only:
                return
            with video.open("rb") as source:
                source.seek(start)
                remaining = length
                while remaining:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    remaining -= len(chunk)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            prefix = f"/{token}/"
            if not self._authorized() or not path.startswith(prefix):
                self._send(404, b"Not found", "text/plain")
                return
            resource = path[len(prefix):]
            try:
                if resource in ("", "index.html", "app.js", "style.css"):
                    filename = "index.html" if not resource else resource
                    content_type = {
                        "index.html": "text/html; charset=utf-8",
                        "app.js": "text/javascript; charset=utf-8",
                        "style.css": "text/css; charset=utf-8"
                    }[filename]
                    self._send(200, (ROOT / filename).read_bytes(), content_type)
                elif resource == "state":
                    payload = {
                        "data": data,
                        "start_frame": start_frame,
                        "revision": revision,
                        "score_progression": score_state,
                    }
                    self._send(200, json.dumps(payload).encode(), "application/json")
                elif resource == "video":
                    self._send_video()
                elif resource.startswith("frame/"):
                    index = int(resource.removeprefix("frame/"))
                    frame = read_frame(video, index, identity["frame_count"])
                    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                    if not ok:
                        raise ValueError("Could not encode video frame.")
                    self._send(200, encoded.tobytes(), "image/jpeg")
                else:
                    self._send(404, b"Not found", "text/plain")
            except (BrokenPipeError, ConnectionResetError):
                return
            except (OSError, ValueError) as error:
                self._send(400, str(error).encode(), "text/plain; charset=utf-8")

        def do_HEAD(self) -> None:
            path = urlsplit(self.path).path
            prefix = f"/{token}/"
            if not self._authorized() or not path.startswith(prefix):
                self._send(404, b"", "text/plain")
                return
            resource = path[len(prefix):]
            if resource == "video":
                self._send_video(head_only=True)
            else:
                self._send(404, b"", "text/plain")

        def do_POST(self) -> None:
            nonlocal data, original, revision
            assert isinstance(self.server, HTTPServer)
            expected_origin = f"http://127.0.0.1:{self.server.server_port}"
            if (
                not self._authorized() or self.path != f"/{token}/save"
                or self.headers.get("Origin") != expected_origin
                or self.headers.get_content_type() != "application/json"
            ):
                self._send(403, b"Forbidden", "text/plain")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_BODY:
                    raise ValueError("Invalid annotation document size.")
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict) or request.get("revision") != revision:
                    self._send(
                        409,
                        json.dumps({
                            "revision": revision,
                            "external_edit": False,
                            "error": "Another save has advanced the server revision.",
                        }).encode(),
                        "application/json",
                    )
                    return
                candidate = request.get("data")
                if not isinstance(candidate, dict):
                    raise ValueError("Annotation document must be an object.")
                allow_external_edit = request.get("allow_external_edit", False)
                if not isinstance(allow_external_edit, bool):
                    raise ValueError("allow_external_edit must be a boolean.")
                if file_contents(destination) != original and not allow_external_edit:
                    self._send(
                        409,
                        json.dumps({
                            "revision": revision,
                            "external_edit": True,
                            "error": "Annotation file changed externally; reload before saving.",
                        }).encode(),
                        "application/json",
                    )
                    return
                candidate = normalize_rally_assignments(
                    candidate,
                    identity,
                    score_state["rally_windows"],
                    score_state["rally_serving_teams"],
                )
                save_annotations(destination, candidate, identity)
                data = candidate
                original = file_contents(destination)
                revision += 1
                self._send(
                    200,
                    json.dumps({"revision": revision, "data": candidate, "flushed": True}).encode(),
                    "application/json",
                )
            except (OSError, ValueError, UnicodeDecodeError) as error:
                self._send(400, str(error).encode(), "text/plain; charset=utf-8")

    return Handler, token, identity


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--time", type=float, default=0, help="Initial video time in seconds")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--score-progression",
        type=Path,
        help="Optional scoreboard CSV used to fill the serving team by set/rally label",
    )
    args = parser.parse_args()
    try:
        identity = video_identity(args.video)
        if not 0 <= args.time < identity["frame_count"] / identity["fps"]:
            raise ValueError("Initial time is outside the video.")
        frame = min(round(args.time * identity["fps"]), identity["frame_count"] - 1)
        score_progression = args.score_progression
        if score_progression is None:
            default = Path(__file__).with_name("analysis") / "score_progression.csv"
            if default.is_file():
                score_progression = default
        handler, token, _ = make_handler(
            args.video,
            args.annotations,
            frame,
            score_progression,
        )
        with HTTPServer(("127.0.0.1", args.port), handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/{token}/"
            print(f"Open {url}\nAnnotations: {args.annotations}\nStop with Ctrl+C.", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Video annotation error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
