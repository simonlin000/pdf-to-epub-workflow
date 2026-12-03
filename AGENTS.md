# AGENTS.md — 英文 PDF 重排中文出版级 EPUB 工作流（供 AI 自动执行）

> **致正在读取本文件的 Coding Agent**：
> 使用本仓库的用户通常是**零编程基础的读者**。所有命令行执行、Python 环境检查（缺 `pymupdf` 时自行创建 `.venv` 安装，除非遇到系统权限拦截否则不要让用户自己敲命令）、PDF 解析、分片校验与 EPUB 打包全部由你自动完成。跟用户沟通时请全程使用平实中文，不要抛代码术语。

---

## 全局铁律（四步工序 + 两次人工拍板）

严禁把整本 PDF 直接用现成工具硬转，也严禁在一个窗口里“边翻边改一锅端”。必须严格按以下四步推进，并在 **检查点 A** 和 **检查点 B** 停下来请用户确认：

### 第一步：版式体检与无损拆解（打防漏编号）

1. 运行探路脚本检查目标 PDF：
   ```bash
   python3 scripts/inspect_pdf.py "<用户的英文书.pdf>" --out-dir workspace
   ```
2. 阅读 `workspace/pdf_profile.json` 输出的三组核心数据：
   - **水印/页眉页脚特征**：识别高频重复出现的边缘文字或特殊字体（按字体/坐标精准剔除，**严禁对正文做全局字符串替换**，以免误删正文里的正常英文单词）。
   - **字号与粗斜体层级**：区分篇章页（Part）、章标题（Chapter）、二级/三级小节标题（`h2` / `h3`）、章首名人题词（`epigraph`）与普通正文。
   - **段落切分模式（缩进型 vs 空行间距型）**：
     - 若 `x0` 明显集中在两个值（如左边界 `41.8` 与首行缩进 `53.8`），按 `x0` 区分新段开头与跨行续接；
     - 若全书正文几乎全是同一个 `x0`（块状对齐排版，如《小王子》原版 PDF），则按同一页相邻两行的垂直间距 `dy = y0 - prev_y1` 切分（段内续行 `dy` 通常 `< 4pt`，新段落 `dy` 通常 `>= 8pt`）。
   - **坐标排序与野生 PDF 常见坑处理**：
     - **严禁直接按 PDF 原始 `blocks` 顺序遍历**（许多 PDF 会把页脚页码存在流的开头），每一页必须先把文字行和 `pdf_profile.json` 里的图片统一按 `(y0, x0)` 排序后再组装段落与插图；
     - 若体检报告提示存在**软连字符（`\xad`）**、**字体私有区页码（PUA）**或**章首下沉大字（Drop Cap）**，直接调用 `scripts/pdf_helpers.py` 中的 `join_lines_text`、`strip_pua`、`merge_drop_cap` 处理；
     - 若体检报告提示某字体 `[⚠️疑似缺映射乱码字体]`，先核对该字体所在页是无关广告附录还是正文页；若是正文页，渲染该页截图走视觉识别补齐，绝不能把乱码直接塞进译稿。
3. 在 `workspace/extract_book.py` 中调用 `scripts/pdf_helpers.py`（内置 `join_lines_text` 跨行连字符修复与 `merge_spans_smart` 粗斜体保留），将整本书解析为标准 `workspace/book_ast.json`：
   ```json
   [
     {
       "kind": "frontmatter | part | chapter",
       "title": "Chapter 1: Original Title",
       "blocks": [
         {"type": "epigraph", "quote": "...", "author": "..."},
         {"type": "h2", "text": "..."},
         {"type": "p", "text": "..."},
         {"type": "ul_item", "paras": ["..."]},
         {"type": "ol_item", "paras": ["..."]},
         {"type": "image", "src": "fig_01.png"}
       ]
     }
   ]
   ```
4. 运行分片脚本，生成带 `@@B000|type@@` 唯一编号的英文分片：
   ```bash
   python3 scripts/split_units.py --work-dir workspace
   ```

---

### 第二步：建立全书统稿表与 `book_config.json`（🛑 检查点 A：请用户确认译名）

1. 扫描全书目录、高频概念、人名与被引书名，结合 `templates/book_config.example.json` 生成 `workspace/book_config.json` 与 `workspace/glossary.md`（顺手排查原书是否有前后人名笔误）。
2. **【停下来向用户汇报（检查点 A）】**：
   用简明列表给用户看：
   - 本书共多少页、多少英文词、提取出多少张原书配图、清除了什么水印；
   - 拟定的**中文书名、章节目录译名、核心概念与主要人名译法**；
   - 询问用户：“这些译名顺眼吗？没问题我就先试翻第一小节给你看文风。”

---

### 第三步：分片翻译 + 防漏校验 + 独立窗口挑刺改稿（🛑 检查点 B：首节试读确认）

必须先阅读 `templates/translation_guide.md` 中的去翻译腔与统稿要求。

1. **首节打样**：
   - 先只翻译第一个正文分片，输出到 `workspace/units_zh/<unit_id>.txt`（严格保留所有 `@@Bxxx|type@@` 编号行，图片块文件名原样不动）。
   - 运行校验脚本：
     ```bash
     python3 scripts/verify_unit.py <unit_id> --work-dir workspace
     ```
   - **独立窗口/子代理挑刺改稿**：开启一个**全新的独立子任务（Subagent）或干净上下文**——**不传英文原句**，只传 `templates/translation_guide.md`、`workspace/glossary.md` 与刚译出的中文稿，专门揪出绕嘴长句、生硬被动句、多余代词和主宾颠倒，改顺后再跑一次 `verify_unit.py` 确保编号零丢失。
2. **【停下来请用户试读（检查点 B）】**：
   把打磨好的第一小节贴 2～3 段代表性中文给用户试读，问一句：“这个语气读着顺吗？要不要更口语或更克制一点？点头后我就按这个标准跑完全书。”
3. **全书批量推进与断点续跑**：
   - 用户点头后，按章推进剩余分片。每完成一个分片都必须依次经过：`初译 -> verify_unit.py 校验 -> 独立子代理无英文盲审润色 -> verify_unit.py 复核`。
   - 若中途中断，下次启动先运行 `python3 scripts/verify_unit.py --status --work-dir workspace` 查看未完成分片，直接断点续跑。
   - 全部完成后运行 `python3 scripts/verify_unit.py --all --work-dir workspace`，必须 100% 通过。

---

### 第四步：出版级 EPUB 组装与成品体检

1. 运行打包脚本（自动套用 `templates/book.css` 自适应日间/羊皮纸/深色样式、楷体题词框、首行两字缩进、楷体下划线强调与三级导航目录）：
   ```bash
   python3 scripts/build_epub.py --work-dir workspace --output "<中文书名>.epub"
   ```
2. 运行成品体检脚本：
   ```bash
   python3 scripts/check_epub.py "<中文书名>.epub"
   ```
   必须确认 XML/XHTML 语法 0 报错、全部目录跳转与配图引用 100% 有效、正文 0 英文半角直引号残留，再把生成的 `.epub` 文件位置告诉用户。
