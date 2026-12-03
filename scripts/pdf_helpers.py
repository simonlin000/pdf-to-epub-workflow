#!/usr/bin/env python3
"""
PDF 文本行合并与富文本样式保留辅助库
供 Agent 在编写针对具体书籍的 PDF 拆解脚本时直接 import 调用。
"""
import re

KEEP_HYPHEN_PREFIXES = {
    "self", "non", "anti", "pre", "post", "over", "under", "co", "re", "sub",
    "semi", "multi", "inter", "counter", "well", "high", "low", "short", "long",
    "medium", "good", "bad", "one", "two", "three", "four", "five", "six",
    "twenty", "thirty", "forty", "fifty", "first", "second", "third", "all",
    "end", "try", "so", "un", "ex", "pro", "pseudo", "psycho", "socio", "bio",
    "neuro", "hyper", "ultra", "meta", "micro", "macro", "auto", "cross",
    "full", "half", "part", "real", "life", "world", "time", "mind", "body",
    "eye", "hand", "heart", "hard", "soft", "open", "close", "up", "down",
    "in", "out", "off", "on", "by", "side", "back", "front", "top", "bottom",
    "middle", "upper", "lower", "light", "dark", "e", "x", "t", "v",
}

def clean_inline_md(s: str) -> str:
    s = re.sub(r"\*\*\s+\*\*", " ", s)
    s = re.sub(r"\*\*\*\*", "", s)
    s = re.sub(r"(?<!\*)\*\s+\*(?!\*)", " ", s)
    return s.strip()

def join_lines_text(prev_text: str, next_text: str) -> str:
    """合并同一自然段跨行或跨页的英文文本，自动修复行尾断词连字符。"""
    if not prev_text:
        return next_text
    prev_s = prev_text.rstrip()
    next_s = next_text.lstrip()
    if not next_s:
        return prev_text
    if prev_s.endswith(("--", "–", "—")):
        res = prev_s + " " + next_s
    elif prev_s.endswith("-") and not prev_s.endswith(" -"):
        m = re.search(r"([A-Za-z]+)-$", prev_s)
        if m:
            prefix = m.group(1).lower()
            if next_s[0].isupper() or prefix in KEEP_HYPHEN_PREFIXES:
                res = prev_s + next_s
            else:
                res = prev_s[:-1] + next_s
        else:
            res = prev_s + next_s
    else:
        res = prev_s + " " + next_s
    return clean_inline_md(res)

def merge_spans_smart(spans, rich: bool = True) -> str:
    """把 PyMuPDF 同一行的 spans 合并为带 **粗体** 与 *斜体* 标记的文本。"""
    coalesced = []
    for idx, s in enumerate(spans):
        font_name = s.get("font", "")
        flags = s.get("flags", 0)
        b_flag = ("Bold" in font_name) or bool(flags & 16)
        i_flag = ("Italic" in font_name) or ("Oblique" in font_name) or bool(flags & 2)
        t = re.sub(r"\s+", " ", s.get("text", ""))
        if idx > 0 and coalesced:
            prev_s = spans[idx - 1]
            gap = s["bbox"][0] - prev_s["bbox"][2]
            prev_txt = coalesced[-1][2]
            if prev_txt and not prev_txt.endswith(" ") and not t.startswith(" "):
                if gap > 1.8 or (
                    (b_flag != coalesced[-1][0] or i_flag != coalesced[-1][1])
                    and re.search(r"[A-Za-z0-9:?!.,]$", prev_txt)
                    and re.match(r"^[A-Za-z0-9\u201c\"\']", t)
                ):
                    t = " " + t
                elif re.search(r":[A-Za-z]", prev_txt[-1:] + t[:1]):
                    t = " " + t
        if coalesced and coalesced[-1][0] == b_flag and coalesced[-1][1] == i_flag:
            coalesced[-1][2] += t
        else:
            coalesced.append([b_flag, i_flag, t])

    if not rich:
        return re.sub(r"\s+", " ", "".join(c[2] for c in coalesced)).strip()

    parts = []
    for b_flag, i_flag, t in coalesced:
        lead = " " if t.startswith(" ") else ""
        trail = " " if t.endswith(" ") else ""
        core = t.strip(" ")
        if not core:
            parts.append(t)
        elif b_flag and i_flag:
            parts.append(f"{lead}***{core}***{trail}")
        elif b_flag:
            parts.append(f"{lead}**{core}**{trail}")
        elif i_flag:
            parts.append(f"{lead}*{core}*{trail}")
        else:
            parts.append(t)
    out = re.sub(r"\s+", " ", "".join(parts)).strip()
    out = re.sub(r"([A-Za-z]):([A-Z])", r"\1: \2", out)
    return clean_inline_md(out)
