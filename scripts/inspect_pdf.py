#!/usr/bin/env python3
"""
第一步探路脚本：扫描英文 PDF 的字体字号、左缩进坐标分布、内嵌插图与疑似页眉/页脚/水印。
自动处理真实野生 PDF 的常见陷阱：
- 将被切成几百条 1px 细条的插图（Sliced Raster Strips）自动聚类合并并高清渲染为单张完整插图；
- 识别页面上下 18% 区域的高频页眉/页脚/网站水印（自动忽略同行页码与 PUA 符号）；
- 检测缺失 ToUnicode 映射表的乱码字体、软连字符（\xad）与章首下沉大字（Drop Cap）。
用法：
  python3 scripts/inspect_pdf.py <input.pdf> [--out-dir workspace]
"""
import argparse
import collections
import json
import os
import re
import fitz  # PyMuPDF

PUA_RE = re.compile(r"[\ue000-\uf8ff]")

def cluster_rects(rects, gap: float = 8.0):
    """把同一页上紧挨或重叠的图片碎片矩形聚类合并为完整插图区域。"""
    boxes = [fitz.Rect(r) for r in rects if r.width > 0.5 and r.height > 0.5]
    merged = True
    while merged:
        merged = False
        out = []
        used = [False] * len(boxes)
        for i in range(len(boxes)):
            if used[i]:
                continue
            cur = fitz.Rect(boxes[i])
            for j in range(i + 1, len(boxes)):
                if used[j]:
                    continue
                exp = fitz.Rect(cur.x0 - gap, cur.y0 - gap, cur.x1 + gap, cur.y1 + gap)
                if exp.intersects(boxes[j]):
                    cur.include_rect(boxes[j])
                    used[j] = True
                    merged = True
            out.append(cur)
        boxes = out
    return sorted(boxes, key=lambda b: (round(b.y0, 1), round(b.x0, 1)))

def is_garbled_sample(s: str) -> bool:
    clean = s.strip()
    if len(clean) < 8:
        return False
    letters = sum(ch.isalpha() for ch in clean)
    weird = sum((not ch.isalnum() and not ch.isspace()) or ch.isdigit() for ch in clean)
    return letters / len(clean) < 0.25 and weird / len(clean) > 0.55

def main():
    ap = argparse.ArgumentParser(description="扫描 PDF 版式特征并无损提取完整插图")
    ap.add_argument("pdf_path", help="待处理的英文 PDF 路径")
    ap.add_argument("--out-dir", default="workspace", help="工作输出目录（默认 workspace）")
    args = ap.parse_args()

    if not os.path.exists(args.pdf_path):
        raise SystemExit(f"找不到 PDF 文件: {args.pdf_path}")

    img_dir = os.path.join(args.out_dir, "images")
    os.makedirs(img_dir, exist_ok=True)
    for old_fn in os.listdir(img_dir):
        os.remove(os.path.join(img_dir, old_fn))

    doc = fitz.open(args.pdf_path)
    font_counter = collections.Counter()
    font_samples = {}
    x0_counter = collections.Counter()
    edge_texts = collections.Counter()
    extracted_images = []
    fig_idx = 0
    soft_hyphen_count = 0
    pua_count = 0
    drop_cap_samples = []

    for pno, page in enumerate(doc):
        page_w, page_h = page.rect.width, page.rect.height

        # 1. 智能提取图片（自动识别并合并碎片化条带插图）
        raw_imgs = page.get_images(full=True)
        rect_entries = []
        for img in raw_imgs:
            xref, smask = img[0], img[1]
            for r in page.get_image_rects(xref):
                rect_entries.append((r, xref, smask))

        if rect_entries:
            clusters = cluster_rects([ item[0] for item in rect_entries ], gap=8.0)
            for cbox in clusters:
                # 忽略极小装饰点/线条
                if cbox.width < 32 or cbox.height < 28:
                    continue
                members = [it for it in rect_entries if fitz.Rect(cbox).intersects(it[0])]
                is_cover = (pno == 0 and not any(x["file"].startswith("cover.") for x in extracted_images))
                if len(members) == 1 and members[0][2] == 0:
                    # 单张干净原图，直接无损提取
                    xref = members[0][1]
                    pix_dict = doc.extract_image(xref)
                    ext = pix_dict["ext"]
                    if pix_dict["width"] >= 48 and pix_dict["height"] >= 40:
                        fname = f"cover.{ext}" if is_cover else f"fig_{fig_idx + 1:02d}.{ext}"
                        if not is_cover:
                            fig_idx += 1
                        with open(os.path.join(img_dir, fname), "wb") as f:
                            f.write(pix_dict["image"])
                        extracted_images.append({
                            "page": pno + 1,
                            "y0": round(cbox.y0, 1),
                            "y1": round(cbox.y1, 1),
                            "mode": "direct_xref",
                            "file": fname,
                        })
                        continue
                # 多碎片拼接插图或带透明蒙版插图：对剪裁框以 220 DPI 原样渲染为高清 PNG
                clip = fitz.Rect(
                    max(0, cbox.x0 - 2),
                    max(0, cbox.y0 - 2),
                    min(page_w, cbox.x1 + 2),
                    min(page_h, cbox.y1 + 2),
                )
                pix = page.get_pixmap(clip=clip, dpi=220, alpha=False)
                fname = "cover.png" if is_cover else f"fig_{fig_idx + 1:02d}.png"
                if not is_cover:
                    fig_idx += 1
                pix.save(os.path.join(img_dir, fname))
                extracted_images.append({
                    "page": pno + 1,
                    "y0": round(cbox.y0, 1),
                    "y1": round(cbox.y1, 1),
                    "mode": f"merged_render({len(members)}_parts)",
                    "file": fname,
                })

        # 2. 统计字体、缩进、边缘页眉页脚与特殊排版现象
        d = page.get_text("dict")
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            for line in b.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                raw_line = "".join(s["text"] for s in spans)
                soft_hyphen_count += raw_line.count("\xad")
                pua_count += len(PUA_RE.findall(raw_line))
                clean_line = re.sub(r"\s+", " ", PUA_RE.sub("", raw_line)).strip()
                if not clean_line:
                    continue

                x0_round = round(line["bbox"][0], 1)
                y0 = line["bbox"][1]
                x0_counter[x0_round] += 1

                # 检测单字母大号下沉首字（Drop Cap）
                if len(clean_line) == 1 and clean_line.isalpha() and spans[0]["size"] >= 20.0 and len(drop_cap_samples) < 5:
                    drop_cap_samples.append({"page": pno + 1, "char": clean_line, "size": round(spans[0]["size"], 1), "y0": round(y0, 1)})

                # 上下 18% 页面边缘的高频重复文字（自动剥除同行页码再聚类）
                if y0 < page_h * 0.16 or y0 > page_h * 0.82:
                    de_num = re.sub(r"\b\d{1,4}\b", "", clean_line).strip(" -–—|·.")
                    if len(de_num) >= 3:
                        edge_texts[(round(y0, -1), spans[0]["font"], round(spans[0]["size"], 1), de_num[:60])] += 1

                for s in spans:
                    stxt = PUA_RE.sub("", s["text"]).strip()
                    if not stxt:
                        continue
                    key = f"{s['font']} | {round(s['size'], 1)}pt"
                    font_counter[key] += len(stxt)
                    if key not in font_samples and len(stxt) >= 3:
                        font_samples[key] = stxt[:60]

    garbled_fonts = [
        k for k, sample in font_samples.items() if is_garbled_sample(sample)
    ]

    profile = {
        "pdf_path": os.path.abspath(args.pdf_path),
        "total_pages": len(doc),
        "images_count": len(extracted_images),
        "warnings": {
            "soft_hyphens_detected": soft_hyphen_count,
            "pua_glyphs_detected": pua_count,
            "drop_caps_detected": drop_cap_samples,
            "garbled_fonts_missing_tounicode": garbled_fonts,
        },
        "top_fonts": [
            {"font_size": k, "chars": v, "sample": font_samples.get(k, "")}
            for k, v in font_counter.most_common(15)
        ],
        "top_left_x0": [
            {"x0": k, "lines": v}
            for k, v in x0_counter.most_common(12)
        ],
        "repeated_edge_candidates": [
            {"y0_approx": k[0], "font": k[1], "size": k[2], "text": k[3], "pages": v}
            for k, v in edge_texts.most_common(15)
            if v >= 3
        ],
        "images": extracted_images,
    }

    profile_path = os.path.join(args.out_dir, "pdf_profile.json")
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)

    print(f"=== PDF 版式体检报告 ({len(doc)} 页, 整理输出完整图片 {len(extracted_images)} 张) ===")
    print("\n[1] 主要字体与字号（用于区分章标题 / 小节标题 / 题词 / 正文 / 水印）：")
    for item in profile["top_fonts"][:10]:
        flag = " [⚠️疑似缺映射乱码字体]" if item["font_size"] in garbled_fonts else ""
        print(f"  - {item['font_size']:32s} | 字符数={item['chars']:7d} | 示例: {item['sample']}{flag}")
    print("\n[2] 行首横坐标 x0 分布（用于区分跨页续行左边界 vs 新段落首行缩进）：")
    for item in profile["top_left_x0"][:8]:
        print(f"  - x0 = {item['x0']:6.1f} | 行数 = {item['lines']}")
    print("\n[3] 疑似高频页眉/页脚/网站水印（上下边缘重复 >=3 页）：")
    if profile["repeated_edge_candidates"]:
        for item in profile["repeated_edge_candidates"][:8]:
            print(f"  - 出现 {item['pages']:3d} 页 | y0≈{item['y0_approx']:4.0f} | {item['font']} {item['size']}pt | {item['text']}")
    else:
        print("  - 未检测到重复出现的边缘文字水印")
    print("\n[4] 特殊排版预警：")
    print(f"  - 软连字符 (\xad): {soft_hyphen_count} 处（调用 pdf_helpers.join_lines_text 可自动无损拼合）")
    print(f"  - 私有区页码/符号 (PUA): {pua_count} 处（调用 pdf_helpers.strip_pua 可自动剔除）")
    print(f"  - 章首下沉大字 (Drop Cap): {len(drop_cap_samples)} 处样本 {drop_cap_samples[:3]}")
    if garbled_fonts:
        print(f"  - ⚠️ 缺 ToUnicode 乱码字体: {garbled_fonts}（若属于正文页须截图走视觉识别，若属无关广告/附录页可跳过）")
    print(f"\n完整画像与插图坐标已保存至: {profile_path}")

if __name__ == "__main__":
    main()
