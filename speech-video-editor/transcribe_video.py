import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel


def main():
    parser = argparse.ArgumentParser(description="Transcribe video locally.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audio-track", type=int, default=0)
    parser.add_argument("--model", default="base")
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve() == args.source.resolve():
        parser.error("Choose a new output path.")

    pcm = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(args.source),
            "-map", f"0:a:{args.audio_track}", "-ac", "1", "-ar", "16000",
            "-f", "f32le", "pipe:1",
        ],
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    if not pcm:
        parser.error("The selected track produced no audio.")
    model = WhisperModel(
        args.model, device="cpu", compute_type="int8",
        download_root=str(args.model_cache),
        local_files_only=args.offline,
    )
    segments, info = model.transcribe(
        np.frombuffer(pcm, dtype="<f4"), word_timestamps=True, vad_filter=True,
    )
    report = {
        "source": args.source.name,
        "audio_track": args.audio_track,
        "model": args.model,
        "language": info.language,
        "duration": info.duration,
        "segments": [
            {
                "start": segment.start, "end": segment.end,
                "text": segment.text.strip(),
                "words": [asdict(word) for word in (segment.words or [])],
            }
            for segment in segments
        ],
    }
    if not report["segments"]:
        parser.error("No speech segments were detected.")
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(serialized)
    print(f"{len(report['segments'])} segments ({info.language})")


if __name__ == "__main__":
    main()
