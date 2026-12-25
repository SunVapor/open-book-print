---
name: open-book-print
description: 把本地 Markdown 讲义导出并渲染成 A4 双栏开卷考试打印版 PDF，包含快速导览页、标题自动编号、表格按内容分列宽、公式自适应栏宽、Mermaid 流程图渲染、版面检查与逐页复核流程。当用户要求制作开卷考试资料、复习讲义打印版、双栏排版 PDF，或需要修复现有打印版的黑框、空白页、表格列宽、编号错乱问题时使用。
---

# 开卷资料打印版制作

把 `source/` 下的 Markdown 编译成 A4 双栏打印版 PDF。整本合订本是单个 Typst 文档，各章另起一页，页码连续，第 1 页是快速导览。

## 何时使用

- 制作开卷考试资料、复习讲义的打印版。
- 修复现有打印版的排版问题：黑框、大片空白、表格列宽失衡、标题无序号、编号重复、公式越界。

## 环境准备

需要 `pandoc`、`node`、系统 `python3`（含 httpx、Pillow、pdfplumber、pypdf、PyMuPDF）和 Typst 编译器。

```zsh
sh <skill 根>/scripts/setup_env.sh
```

脚本从 Typst 官方发布页下载编译器到 `<skill 根>/.tools/typst`，并把流程图渲染依赖装进 `<skill 根>/.render`。编译器查找顺序：`print.json` 的 `typst` 字段（相对路径按项目根解析）→ 环境变量 `OPEN_BOOK_TYPST` → `<skill 根>/.tools/typst` → `<项目根>/vendor/bin/typst` → 系统 `PATH`。

Python 依赖：

```zsh
python3 -m pip install httpx pillow pdfplumber pypdf pymupdf
```

## 生成

```zsh
python3 <skill 根>/scripts/build_print.py <项目根>
python3 <skill 根>/scripts/check_print.py <项目根>/Print.pdf
```

只生成指定章节时把章节名作为参数传入，加 `--no-guide` 不生成导览页。

## 项目配置

在项目根目录放 `print.json`，全部字段可选：

```json
{
  "title": "示例讲义开卷资料",
  "output": "Print.pdf",
  "chapters": ["示例讲义"],
  "font": "Songti SC",
  "raw_font": "Sarasa Mono SC",
  "unnumbered_sections": ["内容提要"],
  "keyword_section": "内容提要",
  "nowrap_patterns": ["第\\s*\\d+\\s*(?:条|款|项|章|节)"]
}
```

| 字段 | 作用 |
| --- | --- |
| `title` | 页眉显示的资料名 |
| `output` | 输出文件名 |
| `chapters` | 章节顺序，值为 `source/` 下文件名去掉扩展名；缺省按文件名排序 |
| `titles` | 源文件缺一级标题时使用的章节标题，同时用于章节页标题与导览页 |
| `font`、`raw_font` | 正文与等宽字体 |
| `unnumbered_sections` | 不参与编号的小节标题，其下级标题一并取消编号 |
| `keyword_section` | 导览页关键词来源：取该小节内第一张表格的末列，按顿号、逗号与分号切分；缺省用二级标题 |
| `nowrap_patterns` | 整体不可断的片段正则，匹配到的文本包进不可断容器 |
| `typst`、`renderer` | Typst 编译器与流程图渲染脚本路径 |

缺省时按 `source/*.md` 的文件名排序，章节标题取正文的一级标题。图片缓存在 `assets/`，按图片地址路径的哈希命名。

## 排版规格

| 内容 | 规格 |
| --- | --- |
| 页面 | A4 纵向，页边距左右 13 mm、上下 14 mm，双栏，栏间距 6 mm，页眉显示资料名与页码 |
| 正文 | 宋体 10 pt，行距 1.2 倍，首行缩进两字符，左对齐 |
| 一级标题 | 15 pt 加粗，每章另起一页 |
| 二级标题 | 12 pt 加粗带深灰底，序号「一、二、三」 |
| 三级标题 | 10.5 pt 加粗带浅灰底，序号「1. 2. 3.」 |
| 四级标题 | 10 pt 加粗带左侧竖线，序号「(1)(2)(3)」 |
| 表格 | 8.5 pt 起，按内容分列宽，单元格顶对齐；列数不少于 6 或最小字号下单栏放不下时跨栏 |
| 图片 | 按单栏宽度排布，高度上限 60 mm，不跨栏 |
| 流程图 | 单栏排布，高度上限 170 mm，宽度超过单栏时跨栏 |
| 列表 | 顶层有序列表「1)」，嵌套有序列表「a.」 |

## 源文件约定

- 标题里的手工序号（`一、`、`1.`、`1　`、`（一）`、`(1)`）会被剥掉，改用自动编号。源文件序号一旦跳号，正文里的「第 N 节」交叉引用会错位，改完标题要逐条核对引用。
- 文字链接降级为纯文本，纸面无法点击，页内锚点在自动编号后也已失效。
- 图片支持 `![说明](地址)` 与 `[说明](地址.png)` 两种写法。远程地址下载到 `assets/`，相对地址按 `source/` 解析后复制进 `assets/`，其余协议直接报错。链接写法的说明文字不进正文，只有 `![说明](地址)` 独立成段时 alt 文本才排成图注。
- 图片一律提升为独立块，段落里的图文混排按出现顺序交替排布。
- `<u>` 标签转成下划线，`\boxed{...}` 转成带框公式。
- Mermaid 代码块渲染成 PNG，`mindmap` 直接跳过。
- HTML 原始块（注释等）直接丢弃，其余未处理的块类型抛出异常。

## 检查与复核

```zsh
python3 <skill 根>/scripts/check_print.py <项目根>/Print.pdf
python3 <skill 根>/scripts/render_pages.py <项目根>/Print.pdf <项目根>/.pages --dpi 150
```

`check_print.py` 报告页数与 A4 尺寸、越界字符、越界图片、几乎空白页、未转换的源码标记和实际用到的字体。`render_pages.py` 把页面渲染成 PNG，供 subagent 逐页查看。

## 修复现有打印版

现有打印版常见问题与对应处理：

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 流程图整块变黑 | Resvg 不解析 SVG 里的 CSS 变量 | 用本 skill 的 `render_diagram.cjs`，它先把变量展开成字面色值 |
| 流程图缺字方框 | Resvg 只加载指定字体 | 用 `OPEN_BOOK_FONT_FILES` 补 Noto CJK 与 DejaVu |
| 章节末尾整页空白 | 每份分册单独编译后合并 | 合成单个 Typst 文档编译 |
| 标题无序号或序号重复 | 源文件手工序号与自动编号冲突 | 剥掉手工序号，改用 Typst 自动编号 |
| 表格列宽失衡 | 按固定比例分配 | 按内容估算，每列不小于最长不可断片段的宽度 |
| 表格漂到页首、排在所属标题之前 | 跨栏浮动 figure | 让表格留在单栏，只有最小字号也放不下才转通栏 |
| 公式越出页面 | 缩放未带 `reflow` | 用 `layout` 取可用宽度，缩放时加 `reflow: true` |
| 行内公式导致整行字距拉开 | 两端对齐 | 正文改 `justify: false` |
| 编号在行尾被拆开 | CJK 与数字之间可以断行 | 在 `nowrap_patterns` 里给出编号写法 |
| 素材本身缺字或压扁 | 上游图片质量问题 | 重新渲染无效，删除该图 |

配置模板前先读 [references/typst-pitfalls.md](references/typst-pitfalls.md)，里面每一条都是实际踩过的坑。

## 内容润色与审核

篇幅过长时，用 subagent 逐章润色，再用 reviewer 逐页审核，迭代到问题清零。约束、批量替换的风险和审核清单见 [references/polish-and-review.md](references/polish-and-review.md)。

## 环境变量

```zsh
OPEN_BOOK_TYPST=<skill 根>/.tools/typst \
OPEN_BOOK_FONT="Songti SC" \
OPEN_BOOK_FONT_FILES="/System/Library/Fonts/Supplemental/Songti.ttc,/path/to/NotoSansCJK.ttc" \
OPEN_BOOK_RENDER_DIR=<skill 根>/.render \
python3 <skill 根>/scripts/build_print.py <项目根>
```

`OPEN_BOOK_FONT_FILES` 缺省时按常见系统路径探测宋体、Noto CJK 与 DejaVu。
