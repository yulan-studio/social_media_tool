"""Conservative, local transcript heuristics. Results require human review."""

import re
from difflib import SequenceMatcher


# Conservative local normalization for common education and workflow phrasing.
PARAPHRASE_WORDS = (
    (r"老师|教師|教师|教員|教员", "教师"),
    (r"節省|节省|省下|縮短|缩短|減少|减少|降低|少花", "减少"),
    (r"備課|备课|準備課程|准备课程|準備教案|准备教案", "备课"),
    (r"工時|工时|耗時|耗时|時間|时间|用時|用时", "时间"),
    (r"軟件|软件|軟體|软体|系統|系统|工具", "工具"),
    (r"幫助|帮助|協助|协助|有助於|有助于|幫|帮|讓|让", "帮助"),
    (r"學生|学生|學員|学员", "学生"),
    (r"製作|制作|產生|产生|生成|做出", "生成"),
    (r"影片|視頻|视频|短片", "视频"),
    (r"費用|费用|開支|开支|成本|花費|花费", "成本"),
    (r"提升|提高|改善|增加", "提高"),
)
NEGATION = re.compile(r"不|没|沒|未|無|无|禁止|不能")
NUMBERS = re.compile(r"\d+(?:\.\d+)?|[零一二两兩三四五六七八九十百千万萬亿億]+")


def clauses(segments):
    result = []
    for segment in segments:
        parts = []
        for word in segment.get("words", []):
            parts.append(word)
            if re.search(r"[，。！？；,.!?;]\s*$", word["word"]):
                append_clause(result, parts)
                parts = []
        append_clause(result, parts)
    return result


def append_clause(result, words):
    if not words or words[-1]["end"] - words[0]["start"] < 0.55:
        return
    text = "".join(word["word"] for word in words).strip()
    if len(re.findall(r"[\u3400-\u9fff]", text)) >= 7:
        result.append(dict(text=text, start=words[0]["start"], end=words[-1]["end"]))


def paraphrase_review(segments):
    """Find nearby rephrasings with strong shared wording or normalized concepts."""
    candidates = clauses(segments)
    profiles = []
    for item in candidates:
        raw = re.sub(r"[^\w]", "", item["text"]).lower()
        normalized = raw
        concepts = set()
        for pattern, concept in PARAPHRASE_WORDS:
            normalized, count = re.subn(pattern, concept, normalized)
            if count:
                concepts.add(concept)
        normalized = re.sub(r"這個|这个|我們的|我们的|可以|能夠|能够|能|所需的|的", "", normalized)
        profiles.append((raw, normalized, concepts))
    matches = []
    for first, left in enumerate(candidates):
        raw, normalized, concepts = profiles[first]
        for second in range(first + 1, min(first + 6, len(candidates))):
            right = candidates[second]
            if right["start"] - left["end"] > 45:
                break
            if right["start"] < left["end"]:
                continue
            other_raw, other_normalized, other_concepts = profiles[second]
            if (raw == other_raw or bool(NEGATION.search(raw)) != bool(NEGATION.search(other_raw))
                    or NUMBERS.findall(raw) != NUMBERS.findall(other_raw)):
                continue
            similarity = SequenceMatcher(None, normalized, other_normalized, autojunk=False).ratio()
            common = concepts & other_concepts
            if (similarity >= 0.82 and len(normalized) >= 7 and len(other_normalized) >= 7
                    or len(common) >= 4 and similarity >= 0.64
                    and len(common) / len(concepts | other_concepts) >= 0.75):
                matches.append((similarity, first, second))
    used = set()
    pairs = []
    for _, first, second in sorted(matches, reverse=True):
        if first in used or second in used:
            continue
        pairs.append(dict(first=candidates[first], second=candidates[second]))
        used.update((first, second))
    return sorted(pairs, key=lambda pair: pair["first"]["start"])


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
                units.append((match[0].lower(), start, end, match[0], segment.get("recovered", False)))
    units.sort(key=lambda unit: unit[1])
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
                if width < 3 and (units[first][4] or units[second][4]):
                    continue
                start, end = units[first][1], units[second][1]
                if end - start < 0.12 or end - start > 24:
                    continue
                kind = "疑似重复词" if width <= 2 else "疑似重复或重说"
                if width >= 8 and not gap:
                    kind = "疑似重复句"
                elif gap or pause >= 0.45:
                    kind = "疑似说到一半重来"
                if units[first][4] and not units[second][4]:
                    kind = "疑似说到一半重来"
                    # Preserve a small lead-in before the kept take.
                    start = max(0, start - 0.12)
                    end = max(start, end - 0.1)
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
