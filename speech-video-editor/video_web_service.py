"""Windows companion for the static ClassLift video editor."""

import argparse
import hmac
import json
import math
import os
import re
import secrets
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from video_editor import ROOT, probe, render, run, suggest
from video_language_review import merge_cuts, paraphrase_review, review_language

PORT = 8765
MAX_VIDEO = 4 * 1024**3


def analyze(job):
    source = job["source"]
    meta = probe(source)
    videos = [s for s in meta["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in meta["streams"] if s["codec_type"] == "audio"]
    if not videos or not audio:
        raise ValueError("视频需要包含画面和音轨。")
    track = next((i for i, stream in enumerate(audio) if stream["codec_name"] == "aac"), 0)
    duration = float(meta["format"]["duration"])
    if not 0 < duration < float("inf"):
        raise ValueError("无法辨识视频时长。")
    transcript = job["folder"] / "transcript.json"
    subprocess.run([sys.executable, str(ROOT / "transcribe_video.py"), str(source),
                    "--output", str(transcript), "--audio-track", str(track),
                    "--model-cache", str(ROOT / ".video-models"), "--offline",
                    "--recover-restarts"], check=True)
    report = json.loads(transcript.read_text(encoding="utf-8"))
    segments = report["segments"]
    review_segments = sorted(segments + report["recovered_segments"], key=lambda item: item["start"])
    repeats, advice = review_language(review_segments)
    pauses = [dict(start=start, end=end, kind="低音量停顿")
              for start, end in suggest(source, audio[track]["index"], duration)]
    run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", str(source),
        "-map", f"0:{audio[track]['index']}", "-vn", "-c:a", "aac",
        "-b:a", "96k", "-movflags", "+faststart", str(job["folder"] / "review.m4a"))
    job.update(video=videos[0]["index"], audio=audio[track]["index"], duration=duration,
               cuts=sorted(pauses + repeats, key=lambda item: item["start"]),
               advice=advice, paraphrases=paraphrase_review(segments), transcript=segments)


def work(job, action, next_state):
    try:
        action()
        job["state"] = next_state
    except Exception as error:
        print(f"Job {job['id']} failed: {error}", file=sys.stderr, flush=True)
        job.update(state="error", error="处理失败。请查看 Windows 服务窗口的错误讯息。")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Request URLs may carry a preview capability.
        pass

    def cors(self):
        self.send_header("Access-Control-Allow-Origin", self.server.origin)
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")

    def reply(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{PORT}"

    def trusted_origin(self):
        return self.valid_host() and self.headers.get("Origin") == self.server.origin

    def do_OPTIONS(self):
        if not self.trusted_origin():
            return self.reply(403, {"error": "网站来源与本机设置不符。"})
        self.send_response(204)
        self.cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()

    def authorized(self):
        return self.trusted_origin() and hmac.compare_digest(
            self.headers.get("Authorization", "").encode(),
            ("Bearer " + self.server.token).encode())

    def do_GET(self):
        url = urlsplit(self.path)
        match = re.fullmatch(r"/jobs/([0-9a-f]{32})/(preview\.mp4|review\.m4a)", url.path)
        if match and self.trusted_origin():
            job = self.server.jobs.get(match[1])
            token = parse_qs(url.query).get("key", [""])[0]
            if job and hmac.compare_digest(token.encode(), job["key"].encode()):
                name = match[2]
                return self.preview(job["folder"] / name,
                                    "audio/mp4" if name.endswith(".m4a") else "video/mp4")
        if not self.authorized():
            return self.reply(403, {"error": "无法验证本机配对。"})
        if url.path == "/status":
            return self.reply(200, {"output": str(self.server.output)})
        match = re.fullmatch(r"/jobs/([0-9a-f]{32})", url.path)
        job = self.server.jobs.get(match[1]) if match else None
        if not job:
            return self.reply(404, {"error": "找不到工作。"})
        with self.server.lock:
            fields = ("id", "state", "error", "cuts", "advice", "paraphrases",
                      "transcript", "duration", "key")
            body = {field: job[field] for field in fields if field in job}
            body["folder"] = str(job["folder"])
            body["manualCuts"] = True
        self.reply(200, body)

    def preview(self, path, content_type):
        if not path.is_file():
            return self.reply(404, {"error": "预览尚未完成。"})
        size = path.stat().st_size
        first, last = 0, size - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
            if not match or int(match[1]) >= size or (match[2] and int(match[2]) < int(match[1])):
                self.send_response(416)
                self.cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            first = int(match[1])
            last = min(last, int(match[2])) if match[2] else last
        self.send_response(206 if requested else 200)
        self.cors()
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        remaining = last - first + 1
        self.send_header("Content-Length", str(remaining))
        self.end_headers()
        try:
            with path.open("rb") as media:
                media.seek(first)
                while remaining:
                    chunk = media.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self.authorized():
            return self.reply(403, {"error": "无法验证本机配对。"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.path == "/jobs" and 0 < length <= MAX_VIDEO:
                return self.upload(length)
            match = re.fullmatch(r"/jobs/([0-9a-f]{32})/(preview|final|folder)", self.path)
            if match and 0 <= length <= 65536:
                return self.action(match[1], match[2], length)
        except (OSError, ValueError, TypeError) as error:
            print(error, file=sys.stderr, flush=True)
            return self.reply(400, {"error": "请求失败。请检查输入或本机服务窗口。"})
        self.reply(400, {"error": "无效的请求，或视频超过 4 GiB。"})

    def upload(self, length):
        identifier = uuid.uuid4().hex
        folder = self.server.output / f"video-{identifier}"
        folder.mkdir()
        source = folder / "input.media"
        try:
            with source.open("xb") as output:
                while length:
                    chunk = self.rfile.read(min(length, 1024 * 1024))
                    if not chunk:
                        raise ValueError("Incomplete video transfer")
                    output.write(chunk)
                    length -= len(chunk)
        except (OSError, ValueError):
            source.unlink(missing_ok=True)
            folder.rmdir()
            raise
        job = dict(id=identifier, folder=folder, source=source, state="analyzing",
                   key=secrets.token_urlsafe(24))
        self.server.jobs[identifier] = job
        threading.Thread(target=work, args=(job, lambda: analyze(job), "review"), daemon=True).start()
        self.reply(202, {"id": identifier})

    def action(self, identifier, action, length):
        job = self.server.jobs.get(identifier)
        if not job:
            return self.reply(404, {"error": "找不到工作。"})
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("Expected an object")
        if action == "folder":
            os.startfile(job["folder"])
            return self.reply(200, {})
        with self.server.lock:
            if action == "preview" and job["state"] == "review":
                items = body.get("cuts")
                if not isinstance(items, list) or any(
                    type(i) is not int or not 0 <= i < len(job["cuts"]) for i in items
                ):
                    raise ValueError("Invalid selection")
                manual = body.get("manual", [])
                if not isinstance(manual, list) or len(manual) > 100:
                    raise ValueError("Invalid manual selections")
                for span in manual:
                    if (not isinstance(span, list) or len(span) != 2
                            or any(type(t) not in (int, float) or not math.isfinite(t) for t in span)
                            or not 0 <= span[0] < span[1] <= job["duration"]):
                        raise ValueError("Invalid manual time range")
                choices = body.get("paraphrases", {})
                pairs = job.get("paraphrases", [])
                if not isinstance(choices, dict) or len(choices) > len(pairs):
                    raise ValueError("Invalid paraphrase choices")
                drop = [[job["cuts"][i]["start"], job["cuts"][i]["end"]] for i in set(items)] + manual
                keep = []
                for key, choice in choices.items():
                    if not re.fullmatch(r"[0-9]{1,8}", key) or int(key) >= len(pairs) or choice not in ("first", "second"):
                        raise ValueError("Invalid paraphrase choice")
                    pair = pairs[int(key)]
                    kept, removed = pair[choice], pair["second" if choice == "first" else "first"]
                    keep.append((kept["start"], kept["end"]))
                    drop.append([removed["start"], removed["end"]])
                approved = merge_cuts(drop)
                if any(max(left, start) < min(right, end)
                       for left, right in keep for start, end in approved):
                    return self.reply(400, {"error": "有剪辑区间与选择保留的重述重叠。请取消重叠的剪辑，再生成预览。"})
                if sum(end - start for start, end in approved) >= job["duration"] - 0.15:
                    return self.reply(400, {"error": "请至少保留一小段视频，再生成预览。"})
                job["approved"] = approved
                width, height, next_state = 720, 1280, "preview_ready"
            elif action == "final" and job["state"] == "preview_ready" and body.get("approved") is True:
                width, height, next_state = 1080, 1920, "complete"
            else:
                return self.reply(409, {"error": "请先完成前一道确认。"})
            job["state"] = "rendering_" + action
        threading.Thread(target=work, args=(job, lambda: render(
            job["source"], job["folder"] / f"{action}.mp4", job["video"],
            job["audio"], job["approved"], job["duration"], width, height
        ), next_state), daemon=True).start()
        self.reply(202, {})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True, help="已部署网站的 HTTPS 来源")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    origin = urlsplit(args.origin)
    if (origin.scheme != "https" and not (origin.scheme == "http" and origin.hostname == "127.0.0.1")) or (
        not origin.hostname or origin.path not in ("", "/") or origin.query or origin.fragment or origin.username
    ):
        parser.error("请输入网站来源，例如 https://edit.example.com")
    args.output.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as service:
        service.origin = f"{origin.scheme}://{origin.netloc}"
        service.output = args.output.resolve()
        service.token = secrets.token_urlsafe(24)
        service.jobs = {}
        service.lock = threading.Lock()
        print(f"网站：{service.origin}\n输出：{service.output}\n配对码：{service.token}", flush=True)
        service.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
