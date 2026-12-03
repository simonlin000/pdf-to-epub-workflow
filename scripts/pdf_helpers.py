#!/usr/bin/env python3
"""
PDF 文本行合并与富文本样式保留辅助库
处理真实英文电子书常见的五大坑：
1. 跨行/跨页断词连字符（含 InDesign 常见的软连字符 U+00AD \xad）；
2. Adobe 字体私有区（PUA U+E000..U+F8FF）旧式页码乱码过滤；
3. 章首下沉大字（Drop Cap，如单独大号 "O" + "ne morning" -> "One morning"）；
4. 同一行内粗体 / 斜体切换保留为 **bold** 与 *italic*。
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
    "middle", "upper", "lower", "light", "dark", "grown", "e", "x", "t", "v",
}

PUA_RE = re.compile(r"[\ue000-\uf8ff]")

def strip_pua(s: str) -> str:
    """剔除字体私有区字符（如 MinionPro 旧式页码符号 \uf645）。"""
    return PUA_RE.sub("", s)

def is_garbled_ascii(s: str) -> bool:
    """检测缺失 ToUnicode 映射表导致的符号乱码行（如 !"#$%&'()*+）。"""
    clean = s.strip()
    if len(clean) < 6:
        return False
    letters = sum(ch.isalpha() for ch in clean)
    punct_digits = sum((not ch.isalnum() and not ch.isspace()) or ch.isdigit() for ch in clean)
    return letters / max(len(clean), 1) < 0.25 and punct_digits / max(len(clean), 1) > 0.55

def clean_inline_md(s: str) -> str:
    s = strip_pua(s)
    s = re.sub(r"\*\*\s+\*\*", " ", s)
    s = re.sub(r"\*\*\*\*", "", s)
    s = re.sub(r"(?<!\*)\*\s+\*(?!\*)", " ", s)
    return s.strip()

def join_lines_text(prev_text: str, next_text: str) -> str:
    """合并同一自然段跨行或跨页的英文文本，自动修复硬连字符 - 与软连字符 \xad。"""
    if not prev_text:
        return strip_pua(next_text)
    prev_s = strip_pua(prev_text).rstrip()
    next_s = strip_pua(next_text).lstrip()
    if not next_s:
        return prev_s

    # 处理 InDesign / 排版软件常见的软连字符 U+00AD (­)
    if prev_s.endswith("\xad"):
        return clean_inline_md(prev_s[:-1] + next_s)

    if prev_s.endswith(("--", "–", "—")):
        res = prev_s + " " + next_s
    elif prev_s.endswith("-") and not prev_s.endswith(" -"):
        m = re.search(r"([A-Za-z]+)-$", prev_s)
        if m:
            prefix = m.group(1).lower()
            first_alpha = re.sub(r"^[*_\"“'(\[\s]+", "", next_s)
            if (first_alpha and first_alpha[0].isupper()) or prefix in KEEP_HYPHEN_PREFIXES:
                res = prev_s + next_s
            else:
                res = prev_s[:-1] + next_s
        else:
            res = prev_s + next_s
    else:
        res = prev_s + " " + next_s
    return clean_inline_md(res)

def merge_drop_cap(drop_char: str, following_line: str) -> str:
    """将章首独立下沉大字母（如 'O'）与紧随其后的首行（如 'ne morning...'）无缝拼合。"""
    dc = re.sub(r"\*+", "", strip_pua(drop_char)).strip()
    fl = strip_pua(following_line).lstrip()
    if len(dc) == 1 and dc.isalpha() and fl and fl[0].islower():
        return dc + fl
    return (dc + " " + fl).strip()

def merge_spans_smart(spans, rich: bool = True) -> str:
    """把 PyMuPDF 同一行的 spans 合并为带 **粗体** 与 *斜体* 标记的文本。"""
    coalesced = []
    for idx, s in enumerate(spans):
        font_name = s.get("font", "")
        flags = s.get("flags", 0)
        b_flag = ("Bold" in font_name) or bool(flags & 16)
        i_flag = ("Italic" in font_name) or ("Oblique" in font_name) or ("It" in font_name and "Minion" in font_name) or bool(flags & 2)
        t = re.sub(r"[ \t\r\n]+", " ", strip_pua(s.get("text", "")))
        if not t:
            continue
        if idx > 0 and coalesced:
            prev_s = spans[idx - 1]
            gap = s["bbox"][0] - prev_s["bbox"][2]
            prev_txt = coalesced[-1][2]
            if prev_txt and not prev_txt.endswith((" ", "\xad")) and not t.startswith(" "):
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
        return re.sub(r"[ \t]+", " ", "".join(c[2] for c in coalesced)).strip()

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
    out = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
    out = re.sub(r"([A-Za-z]):([A-Z])", r"\1: \2", out)
    return clean_inline_md(out)
