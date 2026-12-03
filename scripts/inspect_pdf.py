#!/usr/bin/env python3
"""
第一步探路脚本：扫描英文 PDF 的字体字号、左缩进坐标分布、内嵌插图与疑似页眉/页脚/水印。
用法：
  python3 scripts/inspect_pdf.py <input.pdf> [--out-dir workspace]
"""
import argparse
import collections
import json
import os
import fitz  # PyMuPDF

def main():
    ap = argparse.ArgumentParser(description="扫描 PDF 版式特征并提取全部内嵌图片")
    ap.add_argument("pdf_path", help="待处理的英文 PDF 路径")
    ap.add_argument("--out-dir", default="workspace", help="工作输出目录（默认 workspace）")
    args = ap.parse_args()

    if not os.path.exists(args.pdf_path):
        raise SystemExit(f"找不到 PDF 文件: {args.pdf_path}")

    img_dir = os.path.join(args.out_dir, "images")
    os.makedirs(img_dir, exist_ok=True)

    doc = fitz.open(args.pdf_path)
    font_counter = collections.Counter()
    font_samples = {}
    x0_counter = collections.Counter()
    edge_texts = collections.Counter()
    extracted_images = []
    seen_xrefs = set()
    fig_idx = 0

    for pno, page in enumerate(doc):
        page_h = page.rect.height
        # 提取图片
        for img in page.get_images(full=True):
            xref = img[0]
            rects = page.get_image_rects(xref)
            y_top = round(rects[0].y0, 1) if rects else 0.0
            if xref not in seen_xrefs:
                seen_xrefs.add(xref)
                pix = doc.extract_image(xref)
                ext = pix["ext"]
                if pno == 0 and not any(x["file"].startswith("cover.") for x in extracted_images):
                    fname = f"cover.{ext}"
                else:
                    fig_idx += 1
                    fname = f"fig_{fig_idx:02d}.{ext}"
                with open(os.path.join(img_dir, fname), "wb") as f:
                    f.write(pix["image"])
            else:
                fname = next((x["file"] for x in extracted_images if x["xref"] == xref), f"xref_{xref}")
            extracted_images.append({
                "page": pno + 1,
                "y0": y_top,
                "xref": xref,
                "file": fname,
            })

        # 统计字体字号与缩进坐标
        d = page.get_text("dict")
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            for line in b.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                line_text = "".join(s["text"] for s in spans).strip()
                x0_round = round(line["bbox"][0], 1)
                y0 = line["bbox"][1]
                x0_counter[x0_round] += 1

                if y0 < page_h * 0.09 or y0 > page_h * 0.90:
                    norm = line_text if len(line_text) <= 60 else line_text[:60]
                    if not norm.isdigit():
                        edge_texts[(round(y0, 0), spans[0]["font"], round(spans[0]["size"], 1), norm)] += 1

                for s in spans:
                    key = f"{s['font']} | {round(s['size'], 1)}pt"
                    font_counter[key] += len(s["text"].strip())
                    if key not in font_samples and len(s["text"].strip()) >= 3:
                        font_samples[key] = s["text"].strip()[:60]

    profile = {
        "pdf_path": os.path.abspath(args.pdf_path),
        "total_pages": len(doc),
        "images_count": len(seen_xrefs),
        "top_fonts": [
            {"font_size": k, "chars": v, "sample": font_samples.get(k, "")}
            for k, v in font_counter.most_common(15)
        ],
        "top_left_x0": [
            {"x0": k, "lines": v}
            for k, v in x0_counter.most_common(12)
        ],
        "repeated_edge_candidates": [
            {"y0": k[0], "font": k[1], "size": k[2], "text": k[3], "pages": v}
            for k, v in edge_texts.most_common(15)
            if v >= 3
        ],
        "images": extracted_images,
    }

    profile_path = os.path.join(args.out_dir, "pdf_profile.json")
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)

    print(f"=== PDF 版式体检报告 ({len(doc)} 页, 提取独立图片 {len(seen_xrefs)} 张) ===")
    print("\n[1] 主要字体与字号（用于区分章标题 / 小节标题 / 题词 / 正文 / 水印）：")
    for item in profile["top_fonts"][:10]:
        print(f"  - {item['font_size']:32s} | 字符数={item['chars']:7d} | 示例: {item['sample']}")
    print("\n[2] 行首横坐标 x0 分布（用于区分跨页续行左边界 vs 新段落首行缩进）：")
    for item in profile["top_left_x0"][:8]:
        print(f"  - x0 = {item['x0']:6.1f} | 行数 = {item['lines']}")
    print("\n[3] 疑似高频页眉/页脚/水印（出现 >=3 页的页面上下边缘文字）：")
    if profile["repeated_edge_candidates"]:
        for item in profile["repeated_edge_candidates"][:8]:
            print(f"  - 出现 {item['pages']:3d} 次 | y0={item['y0']:5.0f} | {item['font']} {item['size']}pt | {item['text']}")
    else:
        print("  - 未检测到重复出现的固定文字水印")
    print(f"\n完整画像已保存至: {profile_path}")

if __name__ == "__main__":
    main()
