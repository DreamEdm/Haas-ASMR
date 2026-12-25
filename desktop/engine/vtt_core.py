"""Extract and refill WebVTT cue text, with no third-party dependencies."""

import hashlib
import json
import re

MODE = "restore"
STAMP = r"(?:(?:[0-9]{2,}):)?[0-5][0-9]:[0-5][0-9]\.[0-9]{3}"
TIMING = re.compile(rf"({STAMP})[ \t]+-->[ \t]+({STAMP})(?:[ \t]+.*)?")
TAG = re.compile(r"<[^<>\n]+>")
CHAPTER = "NOTE 中文章节："


def ms(stamp):
    h, m, s, f = (["0"] + re.split("[:.]", stamp))[-4:]
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f)


def parse(text):
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if "\0" in text:
        raise ValueError("NUL 字符")
    blocks = re.split(r"\n(?:[ \t]*\n)+", text.rstrip("\n"))
    if not re.fullmatch(r"WEBVTT(?:[ \t].*)?", blocks[0].split("\n")[0]) or "-->" in blocks[0]:
        raise ValueError("WEBVTT 声明或头部空行异常")
    cues = []
    prev = -1
    for index, block in enumerate(blocks[1:], 1):
        lines = block.split("\n")
        if re.match(r"^NOTE(?:[ \t]|$)", lines[0]) or lines[0] in ("STYLE", "REGION"):
            if "-->" in block:
                raise ValueError(f"元数据中有时间箭头，检查块 {index} 的空行")
            continue
        k = 0 if "-->" in lines[0] else 1
        match = TIMING.fullmatch(lines[k]) if len(lines) > k else None
        if not match or "-->" in lines[k].split("-->", 1)[1]:
            raise ValueError(f"无效时间行，块 {index}")
        start, end = map(ms, match.groups())
        if start < prev or end <= start:
            raise ValueError(f"时间倒序或时长无效，块 {index}")
        prev = start
        body = "\n".join(lines[k+1:])
        if not body.strip() or "-->" in body:
            raise ValueError(f"空正文或缺少空行，块 {index}")
        cues.append((index, "\n".join(lines[:k+1]), body, start, end))
    if not cues:
        raise ValueError("无字幕")
    return blocks, cues


def rows(text):
    blocks, cues = parse(text)
    key = hashlib.sha256((MODE + "\n" + "\n\n".join(blocks)).encode()).hexdigest()[:8]
    return [dict(id=f"{key}-{i:04}", ms=end-start, ja=body)
            for i, (_, _, body, start, end) in enumerate(cues, 1)]


def check_payload(key, text):
    """Reject payloads that cannot be stored as one readable WebVTT cue."""
    if (not isinstance(text, str) or "\r" in text or "\0" in text or "-->" in text
            or any(not line.strip() for line in text.split("\n"))):
        raise ValueError(f"{key} 译文为空或含异常分隔符")


def validate_rows(source, lines):
    expected = {r["id"] for r in source}
    answers = {}
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"译文第 {n} 行，第 {exc.colno} 列 JSON 格式异常") from exc
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or "zh" not in record:
            raise ValueError(f"译文第 {n} 行缺少 id 或 zh")
        key = record["id"]
        if key not in expected or key in answers:
            raise ValueError(f"外来或重复 ID {key}")
        answers[key] = record["zh"]
    missing = expected.difference(answers)
    if missing:
        raise ValueError(f"缺少 {len(missing)} 条译文，含 {sorted(missing)[:6]}")
    for key, text in answers.items():
        check_payload(key, text)
    return answers


def window(data, start, count, context):
    if not (1 <= start <= len(data)) or count < 1 or context < 0:
        raise ValueError("起点须在本轨范围内，条数须为正，上下文不能为负")
    first = start - 1
    end = min(first + count, len(data))
    for i in range(max(0, first - context), min(end + context, len(data))):
        yield dict(role="target" if first <= i < end else "context", **data[i])


def build(text, lines, chapter=None):
    blocks, cues = parse(text)
    source = rows(text)
    answers = validate_rows(source, lines)
    for (index, prefix, _, _, _), row in zip(cues, source):
        blocks[index] = prefix + "\n" + answers[row["id"]]
    titles = [i for i, b in enumerate(blocks) if b.startswith(CHAPTER)]
    if len(titles) > 1:
        raise ValueError("原文件有多个中文章节 NOTE，请核对来源")
    if chapter is not None and (not chapter.strip() or "-->" in chapter
                                or any(x in chapter for x in "\r\n\0")):
        raise ValueError("中文章节名必须是单行纯文本")
    if not titles:
        blocks.insert(1, CHAPTER + (chapter or "（未命名）"))
    elif chapter is not None:
        i = titles[0]
        blocks[i] = CHAPTER + chapter + blocks[i][len(blocks[i].split("\n")[0]):]
    result = "\n\n".join(blocks) + "\n"
    _, final = parse(result)
    if [c[1] for c in cues] != [c[1] for c in final]:
        raise ValueError("编号、时间行或设置发生改变")
    if [c[2] for c in final] != [answers[r["id"]] for r in source]:
        raise ValueError("回填后正文不一致")
    return result
