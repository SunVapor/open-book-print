# open-book-print

把本地 Markdown 讲义导出并渲染成 A4 双栏开卷考试打印版 PDF 的自包含 skill。整本合订本是单个 Typst 文档，各章另起一页，页码连续，第 1 页是快速导览。

![demo](docs/demo-page.png)

上图是 `demo/source/示例讲义.md` 构建结果的第 2 页：双栏正文、二级与三级标题自动编号、段首加粗标签、表格按内容分列宽、块级公式居中、插图与图注。

## 目录结构

```
SKILL.md                      skill 说明，供 agent 读取
scripts/
  setup_env.sh                安装 Typst 编译器与流程图渲染依赖
  build_print.py              Markdown → Typst → PDF
  check_print.py              检查尺寸、越界、空白页、未转换标记、字体
  render_diagram.cjs          Mermaid → SVG → PNG
  render_pages.py             PDF 逐页渲染成 PNG，供逐页复核
references/
  typst-pitfalls.md           排版踩过的坑
  polish-and-review.md        内容润色与逐页审核清单
demo/
  print.json                  示例配置
  source/示例讲义.md          实例 Markdown，覆盖标题、列表、表格、公式、图片、流程图
  source/demo-figure.png      实例里引用的插图
docs/demo-page.png            单页截图
```

## 环境配置

需要 `pandoc`、`node`（含 npm）、系统 `python3`。

1. 安装 Python 依赖：

```zsh
python3 -m pip install httpx pillow pdfplumber pypdf pymupdf
```

2. 安装 Typst 编译器与流程图渲染依赖：

```zsh
sh scripts/setup_env.sh
```

脚本按当前平台从 Typst 官方发布页下载编译器到 `.tools/typst`，并把 `beautiful-mermaid` 与 `@resvg/resvg-js` 装进 `.render`。可传入目录参数改变编译器安装位置，用环境变量 `TYPST_VERSION` 指定版本。

3. 编译器查找顺序：`print.json` 的 `typst` 字段（相对路径按项目根解析）→ 环境变量 `OPEN_BOOK_TYPST` → `<skill 根>/.tools/typst` → `<项目根>/vendor/bin/typst` → 系统 `PATH`。按上面步骤安装后无需额外配置。

字体：正文默认 `Songti SC`，等宽默认 `Sarasa Mono SC`，在 `print.json` 里改。流程图渲染器按常见系统路径探测宋体、Noto CJK 与 DejaVu，缺字时用 `OPEN_BOOK_FONT_FILES` 补齐。

## 快速开始

```zsh
python3 scripts/build_print.py demo
python3 scripts/check_print.py demo/Print.pdf
python3 scripts/render_pages.py demo/Print.pdf .pages --dpi 150
```

构建自己的资料时，把 Markdown 放进 `<项目根>/source/`，在 `<项目根>/print.json` 写配置，然后对 `<项目根>` 运行 `build_print.py`。只生成指定章节时把章节名作为参数传入，加 `--no-guide` 不生成导览页。

## print.json

全部字段可选。

| 字段 | 作用 |
| --- | --- |
| `title` | 页眉显示的资料名，缺省「开卷资料」 |
| `output` | 输出文件名，缺省 `Print.pdf` |
| `chapters` | 章节顺序，值为 `source/` 下文件名去掉扩展名；缺省按文件名排序 |
| `titles` | 源文件缺一级标题时使用的章节标题，同时用于章节页标题与导览页 |
| `font`、`raw_font` | 正文与等宽字体 |
| `unnumbered_sections` | 不参与编号的小节标题，其下级标题一并取消编号 |
| `keyword_section` | 导览页关键词来源：取该小节内第一张表格的末列，按顿号、逗号与分号切分；缺省用二级标题 |
| `nowrap_patterns` | 整体不可断的片段正则，匹配到的文本包进不可断容器 |
| `typst`、`renderer` | Typst 编译器与流程图渲染脚本路径 |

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

- 标题里的手工序号（`一、`、`1.`、`1　`、`（一）`、`(1)`）会被剥掉，改用自动编号，每章二级标题从「一」重新开始。源文件序号一旦跳号，正文里的「第 N 节」交叉引用会错位，改完标题要逐条核对引用。
- 文字链接降级为纯文本，纸面无法点击，页内锚点在自动编号后也已失效。
- 图片支持两种写法：`![说明](地址)` 与 `[说明](地址.png)`。远程地址下载到 `assets/`，相对地址按 Markdown 所在目录（`source/`）解析后复制进 `assets/`，其余协议直接报错。链接写法的说明文字不进正文，只有 `![说明](地址)` 独立成段时 alt 文本才排成图注。
- 图片一律提升为独立块，段落里的图文混排按出现顺序交替排布，不丢内容。
- 表格单元格里的图片按行内图片排布，尺寸由单元格决定。
- `<u>` 标签转成下划线。
- Mermaid 代码块渲染成 PNG，`mindmap` 直接跳过。
- HTML 原始块（注释等）直接丢弃，其余未处理的块类型抛出异常。

## 检查与复核

`check_print.py` 报告页数与 A4 尺寸、越界字符、越界图片、几乎空白页、未转换的源码标记和实际用到的字体。`render_pages.py` 把页面渲染成 PNG，供 subagent 逐页查看。逐页审核清单见 [references/polish-and-review.md](references/polish-and-review.md)。

## 已知限制

- 跨栏表格用浮动 figure 承载，会沉到所在页的页底，可能落到无关标题下方，同页另一栏会留下大片空白。表格尽量留在单栏，只有最小字号下单栏也放不下才转通栏。`check_print.py` 只检测整页空白，栏级空白需要逐页复核。
- 图片按单栏宽度排布，宽高比很大的图缩到单栏后文字会偏小，这类素材适合改成流程图或拆成多张。
- 流程图的节点文字按整图宽度等比缩放，节点文字过长时缩到单栏后字会偏小，控制在五六个字以内。
- 超过标签下限的长句型单元格，末行可能只剩一两个字。
- 每章另起一页，章末页会留白。
