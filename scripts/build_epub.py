#!/usr/bin/env python3
"""
读取 workspace/book_config.json、workspace/units_manifest.json、workspace/units_zh/ 与 templates/book.css，
组装出版级中文 EPUB 3 电子书（同时内置 EPUB 2 toc.ncx 兼容各类阅读器）。
用法：
  python3 scripts/build_epub.py --output output.epub [--work-dir workspace]
"""
import argparse
import html
import json
import os
import re
import uuid
import zipfile
from datetime import datetime, timezone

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

def normalize_zh_punctuation(text: str) -> str:
    text = re.sub(r"\s*(?:--|—)\s*", "——", text)
    text = re.sub(r"(?<![A-Za-z0-9/])\.\.\.+", "……", text)
    text = re.sub(r'"([^"\n]+)"', lambda m: f"“{m.group(1)}”", text)
    return text

def inline_md_to_xhtml(text: str) -> str:
    text = normalize_zh_punctuation(text)
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped

def wrap_xhtml(title: str, body_inner: str, body_class: str = "", epub_type: str = "bodymatter") -> str:
    cls_attr = f' class="{body_class}"' if body_class else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="zh-CN" xml:lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(title)}</title>
  <link rel="stylesheet" type="text/css" href="../styles/book.css" />
</head>
<body{cls_attr} epub:type="{epub_type}">
{body_inner}
</body>
</html>
"""

def render_blocks_to_xhtml(blocks_list, sec_slug: str, image_captions: dict):
    out = []
    h2_anchors = []
    i = 0
    n = len(blocks_list)
    sec_h2_idx = 0

    while i < n:
        btype, body = blocks_list[i]
        if btype == "epigraph_quote":
            quote_txt = body
            author_txt = ""
            if i + 1 < n and blocks_list[i + 1][0] == "epigraph_author":
                author_txt = blocks_list[i + 1][1]
                i += 1
            author_txt = re.sub(r"^[-—–\s]+", "", author_txt).strip()
            if author_txt and not author_txt.startswith("——"):
                author_txt = "——" + author_txt
            out.append('<blockquote class="epigraph">')
            out.append(f'  <p class="epigraph-quote">{inline_md_to_xhtml(quote_txt)}</p>')
            if author_txt:
                out.append(f'  <p class="epigraph-author">{inline_md_to_xhtml(author_txt)}</p>')
            out.append("</blockquote>")
        elif btype == "epigraph_author":
            pass
        elif btype == "h2":
            sec_h2_idx += 1
            aid = f"{sec_slug}_s{sec_h2_idx:02d}"
            clean_t = re.sub(r"\*+", "", normalize_zh_punctuation(body)).strip()
            h2_anchors.append((aid, clean_t))
            out.append(f'<h2 id="{aid}" class="sec-title">{html.escape(clean_t)}</h2>')
        elif btype == "h3":
            clean_t = re.sub(r"\*+", "", normalize_zh_punctuation(body)).strip()
            out.append(f'<h3 class="sub-title">{html.escape(clean_t)}</h3>')
        elif btype == "ul_item":
            out.append('<ul class="book-ul">')
            while i < n and blocks_list[i][0] == "ul_item":
                item_txt = re.sub(r"^[-•*]\s+", "", blocks_list[i][1].strip())
                paras = [p.strip() for p in re.split(r"\n\s*\n", item_txt) if p.strip()]
                inner_ps = "".join(f"<p>{inline_md_to_xhtml(p)}</p>" for p in paras)
                out.append(f"  <li>{inner_ps}</li>")
                i += 1
            out.append("</ul>")
            continue
        elif btype == "ol_item":
            out.append('<ol class="book-ol">')
            while i < n and blocks_list[i][0] == "ol_item":
                item_txt = blocks_list[i][1].strip()
                paras = [p.strip() for p in re.split(r"\n\s*\n", item_txt) if p.strip()]
                if paras:
                    paras[0] = re.sub(r"^\d+[.、．]\s*", "", paras[0])
                inner_ps = "".join(f"<p>{inline_md_to_xhtml(p)}</p>" for p in paras)
                out.append(f"  <li>{inner_ps}</li>")
                i += 1
            out.append("</ol>")
            continue
        elif btype == "image":
            img_fname = body.strip()
            caption = image_captions.get(img_fname, "")
            cap_html = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            alt_txt = caption if caption else "书中配图"
            out.append(
                f'<figure class="book-figure">'
                f'<img src="../images/{html.escape(img_fname)}" alt="{html.escape(alt_txt)}" />'
                f"{cap_html}</figure>"
            )
        else:
            paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
            for p in paras:
                out.append(f"<p>{inline_md_to_xhtml(p)}</p>")
        i += 1

    return "\n".join(out), h2_anchors

def main():
    ap = argparse.ArgumentParser(description="组装出版级中文 EPUB 3")
    ap.add_argument("--work-dir", default="workspace", help="工作目录（默认 workspace）")
    ap.add_argument("--css", default=None, help="样式表路径（默认 templates/book.css）")
    ap.add_argument("--output", required=True, help="输出的 .epub 文件路径")
    args = ap.parse_args()

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    css_path = args.css or os.path.join(repo_root, "templates", "book.css")
    cfg_path = os.path.join(args.work_dir, "book_config.json")
    manifest_path = os.path.join(args.work_dir, "units_manifest.json")
    zh_dir = os.path.join(args.work_dir, "units_zh")
    img_dir = os.path.join(args.work_dir, "images")

    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    with open(manifest_path, encoding="utf-8") as f:
        units = json.load(f)
    with open(css_path, encoding="utf-8") as f:
        book_css = f.read()

    image_captions = cfg.get("image_captions", {})
    sec_blocks = {}
    for u in units:
        uid = u["unit_id"]
        zh_file = os.path.join(zh_dir, f"{uid}.txt")
        if not os.path.exists(zh_file):
            raise FileNotFoundError(f"缺少已翻译分片: {zh_file}")
        for tag, body in parse_tagged_file(zh_file):
            btype = tag.split("|")[1]
            sec_blocks.setdefault(u["sec_idx"], []).append((btype, body))

    xhtml_files = {}
    spine_order = []
    manifest_items = []
    top_nav_nodes = []

    # 1. 可选封面页
    cover_img = cfg.get("cover_image", "")
    has_cover = bool(cover_img and os.path.isdir(img_dir) and os.path.exists(os.path.join(img_dir, cover_img)))
    if has_cover:
        xhtml_files["text/cover.xhtml"] = wrap_xhtml(
            "封面",
            f'<div class="cover-wrap"><img src="../images/{html.escape(cover_img)}" alt="{html.escape(cfg["title_zh"])} 封面" /></div>',
            body_class="cover-body",
            epub_type="cover",
        )
        manifest_items.append(("cover_page", "text/cover.xhtml", "application/xhtml+xml", ""))
        spine_order.append("cover_page")
        top_nav_nodes.append({"title": "封面", "href": "text/cover.xhtml", "children": []})

    # 2. 书名扉页
    sub_html = f'  <p class="book-sub-title">{html.escape(cfg["subtitle_zh"])}</p>\n' if cfg.get("subtitle_zh") else ""
    en_html = f'  <p class="book-en-title">{html.escape(cfg["title_en"])}</p>\n' if cfg.get("title_en") else ""
    ed_html = f'  <p class="book-edition">{html.escape(cfg.get("edition", "简体中文精校版"))}</p>'
    title_inner = (
        '<section class="title-page" epub:type="titlepage">\n'
        f'  <p class="book-main-title">{html.escape(cfg["title_zh"])}</p>\n'
        f"{sub_html}{en_html}"
        '  <hr class="title-rule" />\n'
        f'  <p class="book-author">{html.escape(cfg["author_zh"])}</p>\n'
        f"{ed_html}\n</section>"
    )
    xhtml_files["text/title_page.xhtml"] = wrap_xhtml("书名扉页", title_inner, epub_type="frontmatter")
    manifest_items.append(("title_page", "text/title_page.xhtml", "application/xhtml+xml", ""))
    spine_order.append("title_page")
    top_nav_nodes.append({"title": "书名扉页", "href": "text/title_page.xhtml", "children": []})

    # 3. 前言版权页（若 sections 里有 frontmatter）
    sections_cfg = cfg["sections"]
    for meta in sections_cfg:
        if meta["kind"] == "frontmatter":
            sec_idx = meta["sec_idx"]
            slug = meta["slug"]
            href = f"text/{slug}.xhtml"
            cp_html, _ = render_blocks_to_xhtml(sec_blocks.get(sec_idx, []), slug, image_captions)
            wrapped = f'<section class="copyright-page" epub:type="copyright-page">\n{cp_html}\n</section>'
            xhtml_files[href] = wrap_xhtml(meta.get("toc_title") or meta["zh_title"], wrapped, epub_type="frontmatter")
            manifest_items.append((f"sec_{slug}", href, "application/xhtml+xml", ""))
            spine_order.append(f"sec_{slug}")
            top_nav_nodes.append({"title": meta.get("toc_title") or meta["zh_title"], "href": href, "children": []})

    # 预留目录页位置
    manifest_items.append(("toc_page", "text/toc_page.xhtml", "application/xhtml+xml", ""))
    spine_order.append("toc_page")
    top_nav_nodes.append({"title": "目录", "href": "text/toc_page.xhtml", "children": []})

    toc_tree = []
    current_part_node = None
    first_body_href = "text/title_page.xhtml"

    for meta in sections_cfg:
        if meta["kind"] == "frontmatter":
            continue
        sec_idx = meta["sec_idx"]
        slug = meta["slug"]
        href = f"text/{slug}.xhtml"
        item_id = f"sec_{slug}"
        toc_title = meta.get("toc_title") or meta["zh_title"]

        if first_body_href == "text/title_page.xhtml":
            first_body_href = href

        if meta["kind"] == "part":
            en_sub = f'  <p class="part-en">{html.escape(meta["en_sub"])}</p>\n' if meta.get("en_sub") else ""
            part_inner = (
                '<section class="part-page" epub:type="part">\n'
                f'  <p class="part-label">{html.escape(meta.get("label", ""))}</p>\n'
                '  <hr class="part-rule" />\n'
                f'  <h1 class="part-title">{html.escape(meta["zh_title"])}</h1>\n'
                f"{en_sub}</section>"
            )
            xhtml_files[href] = wrap_xhtml(toc_title, part_inner, epub_type="bodymatter")
            manifest_items.append((item_id, href, "application/xhtml+xml", ""))
            spine_order.append(item_id)
            current_part_node = {"title": toc_title, "href": href, "is_part": True, "children": []}
            toc_tree.append(current_part_node)
        else:
            body_html, h2_list = render_blocks_to_xhtml(sec_blocks.get(sec_idx, []), slug, image_captions)
            label_html = f'    <p class="chapter-label">{html.escape(meta["label"])}</p>\n' if meta.get("label") else ""
            chap_inner = (
                '<section class="chapter-section" epub:type="chapter">\n'
                '  <header class="chapter-header">\n'
                f"{label_html}"
                f'    <h1 class="chapter-title">{html.escape(meta["zh_title"])}</h1>\n'
                '  </header>\n'
                f"{body_html}\n</section>"
            )
            xhtml_files[href] = wrap_xhtml(toc_title, chap_inner, epub_type="bodymatter")
            manifest_items.append((item_id, href, "application/xhtml+xml", ""))
            spine_order.append(item_id)

            chap_node = {
                "title": toc_title,
                "href": href,
                "is_part": False,
                "children": [
                    {"title": h2_t, "href": f"{href}#{aid}", "is_part": False, "children": []}
                    for aid, h2_t in h2_list
                ],
            }
            if current_part_node is not None:
                current_part_node["children"].append(chap_node)
            else:
                toc_tree.append(chap_node)

    # 4. 书内目录页
    vis_lines = ['<section class="toc-visual" epub:type="toc">', "  <h1>目　录</h1>", "  <ul>"]
    for node in toc_tree:
        rel_href = node["href"].replace("text/", "")
        if node["is_part"]:
            vis_lines.append(f'    <li class="toc-part"><a href="{rel_href}">{html.escape(node["title"])}</a></li>')
            for ch in node["children"]:
                ch_rel = ch["href"].replace("text/", "")
                vis_lines.append(f'    <li class="toc-chapter"><a href="{ch_rel}">{html.escape(ch["title"])}</a></li>')
        else:
            vis_lines.append(f'    <li class="toc-root-chapter"><a href="{rel_href}">{html.escape(node["title"])}</a></li>')
    vis_lines.extend(["  </ul>", "</section>"])
    xhtml_files["text/toc_page.xhtml"] = wrap_xhtml("目录", "\n".join(vis_lines), epub_type="frontmatter")

    # 5. EPUB 3 nav.xhtml + EPUB 2 toc.ncx
    all_nav_nodes = top_nav_nodes + toc_tree

    def render_nav_ol(nodes, indent="    "):
        lines = [f"{indent}<ol>"]
        for nd in nodes:
            lines.append(f"{indent}  <li>")
            lines.append(f'{indent}    <a href="{nd["href"]}">{html.escape(nd["title"])}</a>')
            if nd["children"]:
                lines.append(render_nav_ol(nd["children"], indent + "    "))
            lines.append(f"{indent}  </li>")
        lines.append(f"{indent}</ol>")
        return "\n".join(lines)

    cover_landmark = '      <li><a epub:type="cover" href="text/cover.xhtml">封面</a></li>\n' if has_cover else ""
    nav_xhtml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="zh-CN" xml:lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>导航目录</title>
  <link rel="stylesheet" type="text/css" href="styles/book.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>{html.escape(cfg["title_zh"])}</h1>
{render_nav_ol(all_nav_nodes)}
  </nav>
  <nav epub:type="landmarks" id="landmarks" hidden="hidden">
    <ol>
{cover_landmark}      <li><a epub:type="titlepage" href="text/title_page.xhtml">扉页</a></li>
      <li><a epub:type="toc" href="text/toc_page.xhtml">目录</a></li>
      <li><a epub:type="bodymatter" href="{first_body_href}">正文</a></li>
    </ol>
  </nav>
</body>
</html>
"""

    book_uuid = f"urn:uuid:{uuid.uuid4()}"
    play_order = [0]

    def render_ncx_points(nodes, indent="    "):
        out = []
        for nd in nodes:
            play_order[0] += 1
            po = play_order[0]
            out.append(f'{indent}<navPoint id="navPoint-{po}" playOrder="{po}">')
            out.append(f"{indent}  <navLabel><text>{html.escape(nd['title'])}</text></navLabel>")
            out.append(f'{indent}  <content src="{nd["href"]}" />')
            if nd["children"]:
                out.append(render_ncx_points(nd["children"], indent + "  "))
            out.append(f"{indent}</navPoint>")
        return "\n".join(out)

    author_short = cfg.get("author_short") or cfg["author_zh"]
    toc_ncx = f"""<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="zh-CN">
  <head>
    <meta name="dtb:uid" content="{book_uuid}" />
    <meta name="dtb:depth" content="3" />
    <meta name="dtb:totalPageCount" content="0" />
    <meta name="dtb:maxPageNumber" content="0" />
  </head>
  <docTitle><text>{html.escape(cfg["title_zh"])}</text></docTitle>
  <docAuthor><text>{html.escape(author_short)}</text></docAuthor>
  <navMap>
{render_ncx_points(all_nav_nodes)}
  </navMap>
</ncx>
"""

    referenced_imgs = set()
    if has_cover:
        referenced_imgs.add(cover_img)
    for blist in sec_blocks.values():
        for btype, body in blist:
            if btype == "image" and body.strip():
                referenced_imgs.add(body.strip())
    img_files = []
    if os.path.isdir(img_dir):
        img_files = sorted(
            fn for fn in os.listdir(img_dir)
            if fn in referenced_imgs and os.path.isfile(os.path.join(img_dir, fn))
        )
    for fn in img_files:
        low = fn.lower()
        mtype = "image/png" if low.endswith(".png") else ("image/webp" if low.endswith(".webp") else ("image/gif" if low.endswith(".gif") else "image/jpeg"))
        if has_cover and fn == cover_img:
            manifest_items.append(("cover-image", f"images/{fn}", mtype, "cover-image"))
        else:
            iid = "img_" + re.sub(r"[^a-zA-Z0-9_]", "_", fn)
            manifest_items.append((iid, f"images/{fn}", mtype, ""))

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_xml = [
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '    <item id="css" href="styles/book.css" media-type="text/css" />',
    ]
    for iid, href, mtype, props in manifest_items:
        p_attr = f' properties="{props}"' if props else ""
        manifest_xml.append(f'    <item id="{iid}" href="{href}" media-type="{mtype}"{p_attr} />')

    spine_xml = [f'    <itemref idref="{sid}" />' for sid in spine_order]
    cover_meta = '    <meta name="cover" content="cover-image" />\n' if has_cover else ""
    cover_guide = '    <reference type="cover" title="封面" href="text/cover.xhtml" />\n' if has_cover else ""

    content_opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package version="3.0" xmlns="http://www.idpf.org/2007/opf" xml:lang="zh-CN" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:identifier id="bookid">{book_uuid}</dc:identifier>
    <dc:title>{html.escape(cfg["title_zh"])}</dc:title>
    <dc:creator id="creator">{html.escape(author_short)}</dc:creator>
    <meta refines="#creator" property="role" scheme="marc:relators">aut</meta>
    <dc:language>zh-CN</dc:language>
    <dc:description>{html.escape(cfg.get("description", ""))}</dc:description>
    <dc:date>{now_iso}</dc:date>
    <meta property="dcterms:modified">{now_iso}</meta>
{cover_meta}  </metadata>
  <manifest>
{chr(10).join(manifest_xml)}
  </manifest>
  <spine toc="ncx">
{chr(10).join(spine_xml)}
  </spine>
  <guide>
{cover_guide}    <reference type="title-page" title="扉页" href="text/title_page.xhtml" />
    <reference type="toc" title="目录" href="text/toc_page.xhtml" />
    <reference type="text" title="正文" href="{first_body_href}" />
  </guide>
</package>
"""

    container_xml = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml" />
  </rootfiles>
</container>
"""
    ibooks_xml = """<?xml version="1.0" encoding="UTF-8"?>
<display_options>
  <platform name="*">
    <option name="specified-fonts">true</option>
  </platform>
</display_options>
"""

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with zipfile.ZipFile(args.output, "w") as zf:
        zi_mime = zipfile.ZipInfo("mimetype")
        zi_mime.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi_mime, b"application/epub+zip")
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/com.apple.ibooks.display-options.xml", ibooks_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/toc.ncx", toc_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("EPUB/styles/book.css", book_css.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for rel_href, xcontent in xhtml_files.items():
            zf.writestr(f"EPUB/{rel_href}", xcontent.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for fn in img_files:
            with open(os.path.join(img_dir, fn), "rb") as imgf:
                zf.writestr(f"EPUB/images/{fn}", imgf.read(), compress_type=zipfile.ZIP_DEFLATED)

    print(f"EPUB 打包完成: {args.output} ({os.path.getsize(args.output):,} bytes, {len(xhtml_files)} 个章节文件, {len(img_files)} 张图片)")

if __name__ == "__main__":
    main()
