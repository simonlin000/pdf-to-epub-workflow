#!/usr/bin/env python3
"""
中英文分片逐段防漏对齐校验与进度查看脚本
用法：
  python3 scripts/verify_unit.py sec_01        # 校验单个分片
  python3 scripts/verify_unit.py --all         # 校验全部已拆分分片
  python3 scripts/verify_unit.py --status      # 查看整体完成进度（方便断点续翻）
"""
import argparse
import os
import re
import sys

TAG_RE = re.compile(r"^@@(B\d{3}\|[a-z0-9_]+)@@\s*$", re.M)

def parse_tagged_file(path: str):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    matches = list(TAG_RE.finditer(text))
    items = []
    for i, m in enumerate(matches):
        tag = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        items.append((tag, body))
    return items

def verify_one(en_dir: str, zh_dir: str, unit_id: str):
    en_path = os.path.join(en_dir, f"{unit_id}.txt")
    zh_path = os.path.join(zh_dir, f"{unit_id}.txt")
    if not os.path.exists(en_path):
        return False, f"缺少英文原稿分片: {en_path}"
    if not os.path.exists(zh_path):
        return False, f"尚未翻译: {unit_id}"

    en_items = parse_tagged_file(en_path)
    zh_items = parse_tagged_file(zh_path)
    en_tags = [t for t, _ in en_items]
    zh_tags = [t for t, _ in zh_items]

    if en_tags != zh_tags:
        missing = sorted(set(en_tags) - set(zh_tags))[:5]
        extra = sorted(set(zh_tags) - set(en_tags))[:5]
        mismatch = next(
            (f"位置 {idx}: 期望 {et}, 实际 {zt}" for idx, (et, zt) in enumerate(zip(en_tags, zh_tags)) if et != zt),
            "末尾块数不一致",
        )
        return False, (
            f"块标记不匹配 [{unit_id}]: EN={len(en_tags)} vs ZH={len(zh_tags)} | "
            f"缺失={missing} | 多余={extra} | {mismatch}"
        )

    issues = []
    for (tag, en_body), (_, zh_body) in zip(en_items, zh_items):
        btype = tag.split("|")[1]
        if not zh_body:
            issues.append(f"{tag} 内容为空")
            continue
        if btype == "image":
            if zh_body.strip() != en_body.strip():
                issues.append(f"{tag} 图片文件名被改动: {en_body} -> {zh_body}")
            continue
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", zh_body))
        en_words = len(re.findall(r"[A-Za-z]{2,}", en_body))
        if en_words >= 4 and cjk_count == 0:
            issues.append(f"{tag} 未检测到中文字符: {zh_body[:60]}")
        if en_words >= 40 and cjk_count < en_words * 0.55:
            issues.append(f"{tag} 疑似缩写或漏译: 英文 {en_words} 词, 中文仅 {cjk_count} 汉字")

    if issues:
        return False, f"校验未通过 [{unit_id}]:\n  - " + "\n  - ".join(issues[:10])
    return True, f"OK: {unit_id} ({len(zh_items)} 个内容块全部对齐无误)"

def main():
    ap = argparse.ArgumentParser(description="校验中英文分片块编号与防漏译")
    ap.add_argument("units", nargs="*", help="指定分片 ID（如 sec_01）")
    ap.add_argument("--work-dir", default=os.environ.get("BOOK_WORK_DIR", "workspace"), help="工作目录（默认 workspace）")
    ap.add_argument("--all", action="store_true", help="校验所有分片")
    ap.add_argument("--status", action="store_true", help="汇总显示已完成/待翻译/待修复分片")
    args = ap.parse_args()

    en_dir = os.path.join(args.work_dir, "units_en")
    zh_dir = os.path.join(args.work_dir, "units_zh")
    if not os.path.isdir(en_dir):
        raise SystemExit(f"找不到分片目录: {en_dir}")

    all_ids = sorted(fn[:-4] for fn in os.listdir(en_dir) if fn.endswith(".txt"))
    if args.status:
        ok_list, pending_list, fail_list = [], [], []
        for uid in all_ids:
            zh_p = os.path.join(zh_dir, f"{uid}.txt")
            if not os.path.exists(zh_p):
                pending_list.append(uid)
            else:
                ok, msg = verify_one(en_dir, zh_dir, uid)
                if ok:
                    ok_list.append(uid)
                else:
                    fail_list.append((uid, msg))
        print(f"进度总览：总计 {len(all_ids)} 份 | 已通过 {len(ok_list)} 份 | 待翻译 {len(pending_list)} 份 | 需修复 {len(fail_list)} 份")
        if pending_list:
            print("待翻译分片:", ", ".join(pending_list))
        for uid, msg in fail_list:
            print("需修复:", msg)
        sys.exit(0 if not fail_list else 1)

    targets = all_ids if (args.all or not args.units) else args.units
    all_ok = True
    for uid in targets:
        ok, msg = verify_one(en_dir, zh_dir, uid)
        print(msg)
        if not ok:
            all_ok = False
    sys.exit(0 if all_ok else 1)

if __name__ == "__main__":
    main()
