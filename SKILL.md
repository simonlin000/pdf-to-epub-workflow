---
name: pdf-to-epub-workflow
description: 把英文 PDF 图书或长文档无损重排为中文出版级 EPUB 3 电子书（含版式去水印、防漏段块编号校验、独立上下文去翻译腔润色与日夜自适应排版）。当用户希望翻译英文 PDF 电子书、重制中文 EPUB 或消除机翻味时使用。
---

# 英文 PDF 重制中文出版级 EPUB 技能

请直接读取本技能同级目录下的 `AGENTS.md`，严格按照其中的四步工序（`inspect_pdf.py` 版式探路 -> `split_units.py` 分块编号 -> `verify_unit.py` 逐块防漏校验 + 独立子代理盲审去翻译腔 -> `build_epub.py` & `check_epub.py` 出版级打包体检）和两次用户确认检查点执行。
