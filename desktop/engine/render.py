"""Render a verified subtitle in one selected format."""
import html
from vtt_core import parse, TAG
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,56,&H00FFFFFF,&H000000FF,&H00121212,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,60,60,56,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def timecode(cs, fmt):
    mins, sec = divmod(cs//100, 60)
    tail = f"{sec:02}.{cs%100:02}"
    if fmt == "lrc":
        return f"[{mins:02}:{tail}]"
    return f"{mins//60}:{mins%60:02}:{tail}"


def render(text, fmt):
    cues = parse(text)[1]
    if fmt == "vtt":
        return text.encode("utf-8")
    lines = []
    for _, _, body, start, end in cues:
        plain = html.unescape(TAG.sub("",body))
        if not plain.strip():
            raise ValueError("Empty cue after stripping markup")
        first = (start+5)//10
        if fmt == "lrc":
            lines.append(timecode(first,fmt)+" ".join(plain.splitlines()))
        else:
            last = max(first+1, (end+5)//10)
            safe = plain.translate(str.maketrans({"\\":"＼","{":"｛","}":"｝"}))
            safe = r"\N".join(safe.splitlines())
            lines.append(f"Dialogue: 0,{timecode(first,fmt)},{timecode(last,fmt)},Default,,0,0,0,,{safe}")
    data = "\n".join(lines)+"\n"
    if fmt == "lrc":
        return data.encode("utf-8")
    return (ASS+data).encode("utf-8-sig")
