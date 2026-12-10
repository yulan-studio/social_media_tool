"""Conservative, local transcript heuristics. Results require human review."""

import re


def review_language(segments):
    units = []
    advice = []
    rules = (
        (r"可能也许|也许可能|大概可能|可能大概", "这里有叠加的推测词，可按原意保留一个，或补录完整一句。"),
        (r"大概在?\s*[\d一二三四五六七八九十百千万点.]+\s*(?:%|％|个|人|秒|分钟|元)?\s*左右",
         "这里同时用了「大概」和「左右」，可保留其中一个；如要说精确数字，请先核实。"),
        (r"某种东西|某些东西|那个东西|什么东西|相关方面",
         "这里的指代可能不够明确。若听众不知道所指对象，可补录并说出具体名称。"),
        (r"也就是说[，,\s]*我的意思是|因为所以",
         "衔接可能不顺。试听完整一句，再决定是否用更直接的表达补录。"),
    )
    for segment in segments:
        for pattern, message in rules:
            if re.search(pattern, segment["text"]):
                advice.append(dict(start=segment["start"], end=segment["end"],
                                   text=segment["text"], suggestion=message))
        for word in segment.get("words", []):
            text = word["word"].strip()
            for match in re.finditer(r"[\u3400-\u9fff]|[A-Za-z0-9]+", text):
                duration = word["end"] - word["start"]
                start = word["start"] + duration * match.start() / len(text)
                end = word["start"] + duration * match.end() / len(text)
                units.append((match[0].lower(), start, end, match[0]))
    keys = [unit[0] for unit in units]
    cuts = []
    first = 0
    while first + 1 < len(keys):
        best = None
        max_width = min(40, (len(keys) - first) // 2)
        for width in range(max_width, 0, -1):
            # Short repeats must be adjacent. A longer restart can have a brief interruption.
            for gap in range(4 if width >= 4 else 1):
                second = first + width + gap
                if second + width > len(keys) or keys[first:first + width] != keys[second:second + width]:
                    continue
                pause = units[second][1] - units[first + width - 1][2]
                if not -0.05 <= pause <= (0.8 if width <= 2 else 3.0):
                    continue
                start, end = units[first][1], units[second][1]
                if end - start < 0.12 or end - start > 24:
                    continue
                kind = "疑似重复词" if width <= 2 else "疑似重复或重说"
                if width >= 8 and not gap:
                    kind = "疑似重复句"
                elif gap or pause >= 0.45:
                    kind = "疑似说到一半重来"
                best = (second, dict(
                    start=round(start, 3), end=round(end, 3), kind=kind,
                    text="".join(u[3] for u in units[first:second]),
                    context="".join(u[3] for u in units[second:second + width]),
                    listen_end=round(units[second + width - 1][2], 3),
                ))
                break
            if best:
                break
        if best:
            first, proposal = best
            cuts.append(proposal)
        else:
            first += 1
    return cuts, advice


def merge_cuts(items):
    merged = []
    for start, end in sorted(items):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged
