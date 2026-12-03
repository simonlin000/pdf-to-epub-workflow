#!/usr/bin/env python3
"""
把解析好的 workspace/book_ast.json 切分为适合大模型单次精翻的分片（默认每份 <= 3200 词），
并为每个内容块打上唯一编号 @@B000|p@@，输出到 workspace/units_en/。
用法：
  python3 scripts/split_units.py [--work-dir workspace] [--max-words 3200]
"""
import argparse
import json
import os

def block_words(b: dict) -> int:
    if b["type"] == "epigraph":
        return len((b.get("quote", "") + " " + b.get("author", "")).split())
    if "paras" in b:
        return sum(len(p.split()) for p in b["paras"])
    if "text" in b:
        return len(b["text"].split())
    return 0

def main():
    ap = argparse.ArgumentParser(description="按小节切分英文 AST 并打防漏编号")
    ap.add_argument("--work-dir", default="workspace", help="工作目录（默认 workspace）")
    ap.add_argument("--max-words", type=int, default=3200, help="单份最大英文词数（默认 3200）")
    args = ap.parse_args()

    ast_path = os.path.join(args.work_dir, "book_ast.json")
    if not os.path.exists(ast_path):
        raise SystemExit(f"找不到 {ast_path}，请先完成 PDF 结构提取。")

    units_en_dir = os.path.join(args.work_dir, "units_en")
    units_zh_dir = os.path.join(args.work_dir, "units_zh")
    os.makedirs(units_en_dir, exist_ok=True)
    os.makedirs(units_zh_dir, exist_ok=True)

    for fn in os.listdir(units_en_dir):
        if fn.endswith(".txt"):
            os.remove(os.path.join(units_en_dir, fn))

    with open(ast_path, encoding="utf-8") as f:
        sections = json.load(f)

    units = []
    for sec_idx, sec in enumerate(sections):
        if sec.get("kind") == "part":
            continue
        blocks = sec.get("blocks", [])
        if not blocks:
            continue
        total_w = sum(block_words(b) for b in blocks)
        if total_w <= args.max_words:
            units.append({
                "unit_id": f"sec_{sec_idx:02d}",
                "sec_idx": sec_idx,
                "part_suffix": "",
                "title": sec.get("title", f"Section {sec_idx}"),
                "block_offset": 0,
                "blocks": blocks,
                "words": total_w,
            })
        else:
            n_chunks = (total_w + args.max_words - 1) // args.max_words
            target_w = total_w / n_chunks
            chunks = []
            start_i = 0
            acc = 0
            for bi, b in enumerate(blocks):
                w = block_words(b)
                if len(chunks) < n_chunks - 1 and bi > start_i:
                    if (b["type"] in ("h2", "h3") and acc >= target_w * 0.65) or (b["type"] == "p" and acc >= target_w):
                        chunks.append((start_i, blocks[start_i:bi]))
                        start_i = bi
                        acc = 0
                acc += w
            chunks.append((start_i, blocks[start_i:]))

            for ci, (boff, cblocks) in enumerate(chunks):
                sfx = chr(ord("a") + ci)
                units.append({
                    "unit_id": f"sec_{sec_idx:02d}_{sfx}",
                    "sec_idx": sec_idx,
                    "part_suffix": sfx,
                    "title": sec.get("title", f"Section {sec_idx}"),
                    "block_offset": boff,
                    "blocks": cblocks,
                    "words": sum(block_words(b) for b in cblocks),
                })

    manifest_out = [
        {k: v for k, v in u.items() if k != "blocks"} | {"block_count": len(u["blocks"])}
        for u in units
    ]
    with open(os.path.join(args.work_dir, "units_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest_out, f, ensure_ascii=False, indent=2)

    for u in units:
        lines = [f"# UNIT {u['unit_id']} | {u['title']}"]
        for local_i, b in enumerate(u["blocks"]):
            bid = u["block_offset"] + local_i
            btype = b["type"]
            if btype == "epigraph":
                lines.append(f"@@B{bid:03d}|epigraph_quote@@\n{b['quote']}")
                if b.get("author"):
                    lines.append(f"@@B{bid:03d}|epigraph_author@@\n{b['author']}")
            elif btype in ("ul_item", "ol_item"):
                paras = b.get("paras") or [b.get("text", "")]
                lines.append(f"@@B{bid:03d}|{btype}@@\n" + "\n\n".join(paras))
            elif btype == "image":
                lines.append(f"@@B{bid:03d}|image@@\n{b['src']}")
            else:
                lines.append(f"@@B{bid:03d}|{btype}@@\n{b['text']}")
        with open(os.path.join(units_en_dir, f"{u['unit_id']}.txt"), "w", encoding="utf-8") as f:
            f.write("\n\n".join(lines) + "\n")

    print(f"切分完成：共 {len(units)} 个翻译分片，合计 {sum(u['words'] for u in units):,} 英文词。")
    for u in units:
        print(f"  {u['unit_id']:10s} | {u['words']:4d} words | {len(u['blocks']):3d} blocks | {u['title']}")

if __name__ == "__main__":
    main()
