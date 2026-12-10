"""Local video editing with separate cut and final-export approvals."""

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(*args, capture=False):
    return subprocess.run(args, check=True, capture_output=capture,
                          encoding="utf-8", errors="replace")


def probe(path):
    result = run("ffprobe", "-v", "error", "-show_streams", "-show_format",
                 "-of", "json", str(path), capture=True)
    return json.loads(result.stdout)


def suggest(source, audio_index, duration):
    result = run("ffmpeg", "-hide_banner", "-nostats", "-nostdin",
                 "-i", str(source), "-map", f"0:{audio_index}",
                 "-af", "asetpts=PTS-STARTPTS,silencedetect=noise=-35dB:d=1.5",
                 "-f", "null", "-", capture=True)
    cuts = []
    start = None
    for kind, value in re.findall(
        r"silence_(start|end):\s*(-?\d+(?:\.\d+)?)", result.stderr
    ):
        if kind == "start":
            start = float(value)
        elif start is not None:
            end = min(duration, float(value))
            left, right = max(0, start + 0.2), end - 0.2
            if right > left:
                cuts.append((round(left, 3), round(right, 3)))
            start = None
    return cuts


def choose(cuts):
    if not cuts:
        return [] if input("未侦测到长停顿。输出原节奏预览？输入 yes 确认：").strip().lower() == "yes" else None
    while True:
        answer = input("输入确认的编号（例如 1,3）、all、none（原节奏预览）或 q（结束）：").strip().lower()
        if answer in {"q", ""}:
            return None
        if answer == "all":
            return cuts
        if answer == "none":
            return []
        try:
            indices = {int(part.strip()) for part in answer.replace("，", ",").split(",")}
            if not indices or min(indices) < 1 or max(indices) > len(cuts):
                raise ValueError
        except ValueError:
            print("请输入清单中有效的编号。")
        else:
            return [cuts[i - 1] for i in sorted(indices)]


def render(source, target, video_index, audio_index, cuts, duration, width, height):
    spans = []
    start = 0
    for left, right in cuts:
        if left > start:
            spans.append((start, left))
        start = right
    if start < duration:
        spans.append((start, duration))
    filters = [
        f"[0:{video_index}]setpts=PTS-STARTPTS[video]",
        f"[0:{audio_index}]asetpts=PTS-STARTPTS[audio]",
    ]
    for i, (start, end) in enumerate(spans):
        filters.extend([
            f"[video]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}]",
            f"[audio]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{i}]",
        ])
    if len(spans) > 1:
        filters[0] += ";[video]split=" + str(len(spans)) + "".join(f"[sv{i}]" for i in range(len(spans)))
        filters[1] += ";[audio]asplit=" + str(len(spans)) + "".join(f"[sa{i}]" for i in range(len(spans)))
        for i in range(len(spans)):
            filters[2 + i * 2] = filters[2 + i * 2].replace("[video]", f"[sv{i}]", 1)
            filters[3 + i * 2] = filters[3 + i * 2].replace("[audio]", f"[sa{i}]", 1)
    inputs = "".join(f"[v{i}][a{i}]" for i in range(len(spans)))
    filters.extend([
        f"{inputs}concat=n={len(spans)}:v=1:a=1[cv][a]",
        f"[cv]scale={width}:{height}:force_original_aspect_ratio=decrease:"
        f"force_divisible_by=2:reset_sar=1,pad={width}:{height}:(ow-iw)/2:"
        "(oh-ih)/2,setsar=1,fps=30[v]",
    ])
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        graph = Path(scratch) / "filters.txt"
        graph.write_text(";\n".join(filters), encoding="utf-8")
        temporary = Path(scratch) / "output.mp4"
        run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", str(source),
            "-/filter_complex", str(graph), "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "19",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(temporary))
        tracks = probe(temporary)["streams"]
        if not any((t.get("width"), t.get("height")) == (width, height) for t in tracks):
            raise ValueError("输出尺寸验证失败。")
        run("ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(temporary),
            "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
        temporary.rename(target)


def fingerprint(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def main():
    parser = argparse.ArgumentParser(description="自动转写、提出剪辑建议及输出直式视频")
    parser.add_argument("source", type=Path)
    source = parser.parse_args().source.resolve(strict=True)
    original = fingerprint(source)
    metadata = probe(source)
    duration = float(metadata["format"]["duration"])
    videos = [s for s in metadata["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in metadata["streams"] if s["codec_type"] == "audio"]
    if not videos or not audio or not math.isfinite(duration) or duration <= 0:
        raise ValueError("请提供有影像、音轨和有效时长的视频。")
    track = next((i for i, stream in enumerate(audio) if stream["codec_name"] == "aac"), 0)
    video_index, audio_index = videos[0]["index"], audio[track]["index"]
    edit = source.parent / "edit"
    edit.mkdir(exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="video-", dir=edit))
    print(f"视频：{source.name}（{duration:.1f} 秒）\n输出：{job}\n正在本机转写…", flush=True)
    run(sys.executable, str(ROOT / "transcribe_video.py"), str(source),
        "--output", str(job / "transcript.json"), "--audio-track", str(track),
        "--model-cache", str(ROOT / ".video-models"), "--offline")
    cuts = suggest(source, audio_index, duration)
    (job / "suggestions.json").write_text(json.dumps(cuts, indent=2), encoding="utf-8")
    for i, (left, right) in enumerate(cuts, 1):
        print(f"{i:>3}. {left:8.2f}–{right:8.2f} 秒  长时间低音量")
    print(f"带时间码的转写：{job / 'transcript.json'}")
    approved = choose(cuts)
    if approved is None:
        return
    (job / "approved-cuts.json").write_text(json.dumps(approved, indent=2), encoding="utf-8")
    if fingerprint(source) != original:
        raise ValueError("原片已变动，请重新分析。")
    preview = job / "preview.mp4"
    print("正在输出 720×1280 预览…", flush=True)
    render(source, preview, video_index, audio_index, approved, duration, 720, 1280)
    print(f"请播放预览：{preview}")
    if input("看完後输入 yes 确认输出 1080×1920，或按 Enter 结束：").strip().lower() != "yes":
        return
    if fingerprint(source) != original:
        raise ValueError("原片已变动，请重新分析。")
    final = job / "final.mp4"
    print("正在输出正式版…", flush=True)
    render(source, final, video_index, audio_index, approved, duration, 1080, 1920)
    print(f"正式版已通过解码检查：{final}")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print("\n已结束。")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        sys.exit(1)
