import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel


def recover_untranscribed_audio(model, samples, report):
    """Retry uncovered audio separately so Whisper does not skip a false start."""
    rate = 16000
    gaps = []
    cursor = 0.0
    for segment in report["segments"]:
        for word in segment["words"] or [segment]:
            if word["start"] - cursor >= 0.55:
                gaps.append((cursor, word["start"]))
            cursor = max(cursor, word["end"])
    if len(samples) / rate - cursor >= 0.55:
        gaps.append((cursor, len(samples) / rate))
    recovered = []
    for left, right in gaps:
        if right - left > 12:
            continue
        first, last = round(left * rate), round(right * rate)
        fragment = samples[first:last]
        block = rate // 50
        # Skip quiet gaps before invoking the model a second time.
        frames = fragment[:len(fragment) // block * block].reshape(-1, block)
        active = np.flatnonzero(np.sqrt(np.mean(frames ** 2, axis=1)) >= 0.018)
        if len(active) < 12:
            continue
        found, _ = model.transcribe(
            fragment, language=report["language"], vad_filter=False,
            condition_on_previous_text=False, word_timestamps=True,
        )
        for segment in found:
            if segment.no_speech_prob > 0.6 or segment.avg_logprob < -1.0:
                continue
            words = []
            for word in segment.words or []:
                start = max(left + int(active[0]) / 50, left + float(word.start))
                end = min(right, left + float(word.end))
                if end > start:
                    words.append(dict(word=word.word, start=start, end=end))
            if words:
                recovered.append(dict(start=words[0]["start"], end=words[-1]["end"],
                                      text=segment.text.strip(), words=words, recovered=True))
    return recovered


def main():
    parser = argparse.ArgumentParser(description="Transcribe video locally.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audio-track", type=int, default=0)
    parser.add_argument("--model", default="base")
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--recover-restarts", action="store_true")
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
    samples = np.frombuffer(pcm, dtype="<f4")
    segments, info = model.transcribe(samples, word_timestamps=True, vad_filter=True)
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
    if args.recover_restarts:
        report["recovered_segments"] = recover_untranscribed_audio(model, samples, report)
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(serialized)
    print(f"{len(report['segments'])} segments ({info.language})")


if __name__ == "__main__":
    main()
