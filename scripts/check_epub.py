#!/usr/bin/env python3
"""
成品 EPUB 质量体检脚本：
1. 检查 mimetype 是否排在首位且未压缩；
2. 用 XML 解析器逐个检查全部 XML / XHTML / OPF / NCX 语法；
3. 核验全部内部目录跳转 href、锚点 #id 与图片 src 是否真实存在；
4. 检查正文文本是否残留半角直引号 "。
用法：
  python3 scripts/check_epub.py <book.epub>
"""
import os
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法: python3 scripts/check_epub.py <book.epub>")
    epub_path = sys.argv[1]
    errors = []
    xml_count = 0
    link_count = 0

    with zipfile.ZipFile(epub_path, "r") as zf:
        names = zf.namelist()
        all_set = set(names)
        if not names or names[0] != "mimetype":
            errors.append("首条目不是 mimetype")
        else:
            zi = zf.getinfo("mimetype")
            if zi.compress_type != zipfile.ZIP_STORED:
                errors.append("mimetype 必须使用 ZIP_STORED 未压缩存储")

        # 收集每个 xhtml 文件内的 id 集合
        file_ids = {}
        xml_trees = {}
        for name in names:
            if name.endswith((".xml", ".xhtml", ".opf", ".ncx")):
                xml_count += 1
                raw = zf.read(name).decode("utf-8")
                try:
                    root = ET.fromstring(raw)
                    xml_trees[name] = root
                    ids = set()
                    for el in root.iter():
                        if "id" in el.attrib:
                            ids.add(el.attrib["id"])
                    file_ids[name] = ids
                except ET.ParseError as e:
                    errors.append(f"XML 语法错误 [{name}]: {e}")

                if name.startswith("EPUB/text/") and name.endswith(".xhtml"):
                    # 剥除标签后检查正文是否残留英文直引号
                    plain = re.sub(r"<[^>]+>", "", raw)
                    if '"' in plain:
                        errors.append(f"正文残留英文半角双引号 [{name}]")

        # 核验 href 与 src
        for name, root in xml_trees.items():
            base_dir = posixpath.dirname(name)
            for el in root.iter():
                for attr in ("href", "src"):
                    val = el.attrib.get(attr)
                    if not val or val.startswith(("http://", "https://", "mailto:")):
                        continue
                    link_count += 1
                    target_rel, _, frag = val.partition("#")
                    target_path = posixpath.normpath(posixpath.join(base_dir, target_rel)) if target_rel else name
                    if target_path not in all_set:
                        errors.append(f"死链 [{name}]: {val} -> 找不到 {target_path}")
                    elif frag and target_path in file_ids and frag not in file_ids[target_path]:
                        errors.append(f"锚点缺失 [{name}]: {val} -> #{frag} 不在 {target_path}")

    if errors:
        print(f"EPUB 体检未通过 ({len(errors)} 处错误)：")
        for err in errors[:20]:
            print("  -", err)
        sys.exit(1)

    print(f"EPUB 体检全部通过：{xml_count} 个结构文件语法正常，{link_count} 处目录跳转与图片引用全部有效，正文 0 英文直引号残留。")

if __name__ == "__main__":
    main()
