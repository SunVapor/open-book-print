import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from PIL import Image

PREFIX_PATTERNS = [
    r"^[一二三四五六七八九十百]+、\s*",
    r"^\d+[.．、]\s*",
    r"^\d+　\s*",
    r"^（[一二三四五六七八九十百]+）\s*",
    r"^\(\d+\)\s*",
]

PAGE_WIDTH_MM = 210.0
MARGIN_X_MM = 13.0
COLUMN_SEP_MM = 6.0
COLUMN_WIDTH_MM = (PAGE_WIDTH_MM - 2 * MARGIN_X_MM - COLUMN_SEP_MM) / 2
FULL_WIDTH_MM = PAGE_WIDTH_MM - 2 * MARGIN_X_MM
FONT_PT = 10.0
LEADING_EM = 0.505
EM_MM = FONT_PT * 0.3528
COLUMN_EM = COLUMN_WIDTH_MM / EM_MM
MAX_IMAGE_HEIGHT_MM = 60.0
MAX_DIAGRAM_HEIGHT_MM = 170.0
DIAGRAM_WIDE_ASPECT = 1.15
TABLE_FONT_PT = 8.5
MIN_TABLE_FONT_PT = 6.5
CJK_PUNCTUATION = "。？！：；，、"
# 中文可以在任意字之间断行，所以纯中文标签的不可断下限接近零，列宽被压到两三个字，
# 表头被拆成「项目／负责／人」。给每列补一个标签下限：取该列最长单元格宽度与
# LABEL_FLOOR_EM 的较小值，短标签整行排完，长文本列不会因此被撑宽。
LABEL_FLOOR_EM = 9.0

# 编号整体不可断：CJK 与数字之间可以断行，行尾会只剩一个「第」字。
# 需要保护的编号写法由 print.json 的 nowrap_patterns 给出，这里不内置任何具体学科的写法。
DEFAULT_UNNUMBERED = set()


def wrap_nowrap(match):
    # 包进不可断容器，匹配到的片段整体跟随行内。
    text = match.group(0)
    if re.search(r"[A-Za-z]", text):
        text = re.sub(r"\s+", " ", text)
    else:
        text = re.sub(r"\s+", "", text)
    return "#box[" + text + "]"


def resolve_typst(root, config):
    candidates = []
    for configured in (config.get("typst"), os.environ.get("OPEN_BOOK_TYPST")):
        if configured:
            path = Path(configured)
            candidates.append(path if path.is_absolute() else root / path)
    candidates.append(Path(__file__).resolve().parent.parent / ".tools" / "typst")
    candidates.append(root / "vendor" / "bin" / "typst")
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("typst")
    if found:
        return Path(found)
    raise RuntimeError("找不到 typst 编译器：运行 scripts/setup_env.sh 安装，或在 print.json 的 typst 字段写明路径")


def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def image_url(node):
    # 图片有两种写法：`![说明](地址)` 产出 Image 节点，`[说明](地址.png)` 产出 Link 节点。
    if node.get("t") not in {"Image", "Link"}:
        return None
    url = node["c"][2][0]
    path = urlsplit(url).path.lower()
    if path.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")):
        return url
    return None


def plain_text(inlines):
    parts = []
    for node in inlines:
        kind = node.get("t")
        if kind == "Str":
            parts.append(node["c"])
        elif kind in {"Space", "SoftBreak", "LineBreak"}:
            parts.append(" ")
        elif kind == "Math":
            parts.append(node["c"][1])
        elif kind in {"Strong", "Emph", "Underline"}:
            parts.append(plain_text(node["c"]))
        elif kind == "Link":
            parts.append(plain_text(node["c"][1]))
        elif kind in {"Para", "Plain"}:
            parts.append(plain_text(node["c"]))
    return "".join(parts)


def display_width(text):
    width = 0.0
    for char in text:
        if ord(char) > 0x2E80:
            width += 1.0
        elif char.isupper():
            width += 0.62
        elif char.isdigit():
            width += 0.55
        elif char == " ":
            width += 0.3
        else:
            width += 0.5
    return width


def inline_width(inlines):
    total = 0.0
    for node in inlines:
        kind = node.get("t")
        if kind == "Math":
            total += max(1.2, display_width(node["c"][1]) * 0.55)
        elif kind == "Link":
            total += inline_width(node["c"][1])
        elif kind in {"Strong", "Emph", "Underline"}:
            total += inline_width(node["c"])
        elif kind in {"Para", "Plain"}:
            total += inline_width(node["c"])
        else:
            total += display_width(plain_text([node]))
    return total


def unbreakable_width(text):
    longest = 0.0
    current = 0.0
    for char in text:
        if ord(char) > 0x2E80 or char.isspace() or char in "、，,。":
            longest = max(longest, current)
            current = 0.0
            continue
        current += display_width(char)
    return max(longest, current)


def inline_floor(inlines):
    longest = 0.0
    for node in inlines:
        kind = node.get("t")
        if kind == "Math":
            longest = max(longest, max(1.5, display_width(node["c"][1]) * 0.55))
        elif kind == "Link":
            longest = max(longest, inline_floor(node["c"][1]))
        elif kind in {"Strong", "Emph", "Underline"}:
            longest = max(longest, inline_floor(node["c"]))
        elif kind in {"Para", "Plain"}:
            longest = max(longest, inline_floor(node["c"]))
        else:
            longest = max(longest, unbreakable_width(plain_text([node])))
    return longest


def strip_prefix(text):
    for pattern in PREFIX_PATTERNS:
        match = re.match(pattern, text)
        if match:
            return text[match.end():]
    return text


def drop_leading_characters(inlines, count):
    result = []
    remaining = count
    for node in inlines:
        if remaining <= 0:
            result.append(node)
            continue
        if node.get("t") == "Str":
            text = node["c"]
            if len(text) <= remaining:
                remaining -= len(text)
                continue
            result.append({"t": "Str", "c": text[remaining:]})
            remaining = 0
            continue
        if node.get("t") in {"Space", "SoftBreak", "LineBreak"}:
            remaining -= 1
            continue
        result.append(node)
        remaining = 0
    while result and result[0].get("t") == "Space":
        result.pop(0)
    return result


def trim_heading(inlines):
    text = plain_text(inlines)
    stripped = strip_prefix(text)
    if stripped == text:
        return inlines, text
    return drop_leading_characters(inlines, len(text) - len(stripped)), stripped


def merge_underline(inlines):
    result = []
    buffer = None
    for node in inlines:
        if node.get("t") == "RawInline" and node["c"][0] == "html":
            marker = node["c"][1].strip().lower()
            if marker == "<u>":
                buffer = []
                continue
            if marker == "</u>" and buffer is not None:
                result.append({"t": "Underline", "c": buffer})
                buffer = None
                continue
            continue
        if buffer is not None:
            buffer.append(node)
        else:
            result.append(node)
    if buffer is not None:
        result.extend(buffer)
    return result


def boxed_inner(source):
    inner = source.strip()
    if inner.startswith("\\boxed{") and inner.endswith("}"):
        return inner[len("\\boxed{"):-1]
    return inner


def last_text(inlines):
    for node in reversed(inlines):
        kind = node.get("t")
        if kind == "Str":
            return node["c"]
        if kind in {"Space", "SoftBreak", "LineBreak"}:
            return " "
        if kind in {"Strong", "Emph", "Underline"}:
            return last_text(node["c"])
    return ""


def drop_space_after_punctuation(inlines):
    result = []
    for index, node in enumerate(inlines):
        if node.get("t") == "Space" and index > 0:
            previous = inlines[index - 1]
            if previous.get("t") in {"Strong", "Emph", "Underline"} and last_text(previous["c"])[-1:] in CJK_PUNCTUATION:
                continue
            if previous.get("t") == "Str" and previous["c"][-1:] in CJK_PUNCTUATION:
                continue
        result.append(node)
    return result


class Project:
    def __init__(self, root, config):
        self.root = Path(root).resolve()
        self.source = self.root / "source"
        self.assets = self.root / "assets"
        self.output = self.root / "output"
        self.typst = resolve_typst(self.root, config)
        self.renderer = Path(config.get("renderer", Path(__file__).resolve().parent / "render_diagram.cjs"))
        self.title = config.get("title", "开卷资料")
        self.font = config.get("font", "Songti SC")
        self.raw_font = config.get("raw_font", "Sarasa Mono SC")
        self.unnumbered = set(config.get("unnumbered_sections") or DEFAULT_UNNUMBERED)
        self.nowrap_patterns = []
        for pattern in config.get("nowrap_patterns") or []:
            try:
                self.nowrap_patterns.append(re.compile(pattern))
            except re.error as error:
                raise RuntimeError(f"nowrap_patterns 里的正则无法编译：{pattern}") from error
        self.titles = config.get("titles") or {}
        self.keyword_section = config.get("keyword_section")
        self.output_name = config.get("output", "Print.pdf")

    def download(self, url):
        parts = urlsplit(url)
        suffix = Path(unquote(parts.path)).suffix.lower()
        name = hashlib.sha256(parts.path.encode()).hexdigest()[:24] + suffix
        path = self.assets / name
        if not path.exists():
            if parts.scheme in {"http", "https"}:
                response = httpx.get(url, follow_redirects=True, timeout=60)
                response.raise_for_status()
                path.write_bytes(response.content)
            elif not parts.scheme:
                # 相对地址按 Markdown 所在目录解析，即 <项目根>/source/。
                origin = (self.source / unquote(parts.path)).resolve()
                if not origin.is_file():
                    raise RuntimeError(f"找不到本地图片 {origin}")
                shutil.copyfile(origin, path)
            else:
                raise RuntimeError(f"不支持的图片地址 {url}")
        if suffix == ".svg":
            rendered = path.with_suffix(".png")
            if not rendered.exists():
                subprocess.run(["node", str(self.renderer), str(path), str(rendered)], check=True)
            path = rendered
        return url, path


class Emitter:
    def __init__(self, project, images):
        self.project = project
        self.images = images
        self.jobs = []
        self.rendered = {}
        self.stats = {"tables": 0, "wide_tables": 0, "images": 0, "wide_images": 0, "flowcharts": 0, "skipped_mindmaps": 0}
        self.enum_counter = 0
        self.unnumbered_depth = 0

    def prepare_inlines(self, inlines):
        prepared = []
        for node in merge_underline(drop_space_after_punctuation(inlines)):
            kind = node.get("t")
            if kind == "RawInline" and node["c"][0] == "tex":
                inner = boxed_inner(node["c"][1])
                prepared.append({"t": "Str", "c": "ZZBOXX"})
                prepared.append({"t": "Math", "c": [{"t": "InlineMath"}, inner]})
                prepared.append({"t": "Str", "c": "ZZBOXY"})
                continue
            if kind == "Underline":
                prepared.append({"t": "Underline", "c": self.prepare_inlines(node["c"])})
                continue
            if kind in {"Strong", "Emph"}:
                prepared.append({"t": kind, "c": self.prepare_inlines(node["c"])})
                continue
            url = image_url(node)
            if url:
                # Typst 读不到远程地址，图片一律改写为已下载到 assets/ 的本地文件。
                local = "../assets/" + self.images[url].name
                prepared.append({"t": "Image", "c": [node["c"][0], self.prepare_inlines(node["c"][1]), [local, node["c"][2][1]]]})
                continue
            if kind == "Link":
                # 纸面无法点击链接，页内锚点在自动编号后也已经失效，只保留链接文字。
                prepared.extend(self.prepare_inlines(node["c"][1]))
                continue
            prepared.append(node)
        return prepared

    def job(self, inlines):
        index = len(self.jobs)
        self.jobs.append(self.prepare_inlines(inlines))
        return f"ZZJOB{index:05d}ZZ"

    def convert_jobs(self):
        blocks = []
        for index, inlines in enumerate(self.jobs):
            blocks.append({"t": "Plain", "c": [{"t": "Str", "c": f"ZZJOB{index:05d}ZZ"}]})
            blocks.append({"t": "Para", "c": inlines})
        document = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": blocks}
        result = subprocess.run(
            ["pandoc", "-f", "json", "-t", "typst", "--wrap=none"],
            input=json.dumps(document, ensure_ascii=False),
            capture_output=True,
            text=True,
            check=True,
        )
        chunks = re.split(r"^ZZJOB\d{5}ZZ$", result.stdout, flags=re.M)
        rendered = [chunk.strip("\n") for chunk in chunks[1:]]
        if len(rendered) != len(self.jobs):
            raise RuntimeError(f"段落转换数量不一致 {len(rendered)} != {len(self.jobs)}")
        for index, text in enumerate(rendered):
            text = re.sub(
                r"ZZBOXX\s*(.*?)\s*ZZBOXY",
                lambda match: "#box(stroke: 0.5pt, inset: 3pt, " + match.group(1) + ")",
                text,
                flags=re.S,
            )
            # 编号在 CJK 与数字之间可以断行，行尾只剩一个「第」字。
            # 按 nowrap_patterns 把匹配到的片段包进不可断容器。
            for pattern in self.project.nowrap_patterns:
                text = pattern.sub(wrap_nowrap, text)
            self.rendered[f"ZZJOB{index:05d}ZZ"] = text

    def substitute(self, text):
        return re.sub(r"ZZJOB\d{5}ZZ", lambda match: self.rendered[match.group(0)], text)

    def image_markup(self, path, wide, diagram):
        with Image.open(path) as picture:
            width, height = picture.size
        aspect = width / height
        if diagram:
            # 流程图的节点文字按整图宽度等比缩放。窄高图放进单栏时文字仍然可读，
            # 宽扁图需要整页宽度。所以先按单栏宽度排，高度超限时缩到高度上限，
            # 只有宽度确实超过单栏时才转通栏。
            target_width = COLUMN_WIDTH_MM
            target_height = target_width / aspect
            if target_height > MAX_DIAGRAM_HEIGHT_MM:
                target_height = MAX_DIAGRAM_HEIGHT_MM
                target_width = target_height * aspect
            if target_width < COLUMN_WIDTH_MM * 0.98 and aspect > DIAGRAM_WIDE_ASPECT:
                target_width = FULL_WIDTH_MM
                target_height = target_width / aspect
                if target_height > MAX_DIAGRAM_HEIGHT_MM:
                    target_height = MAX_DIAGRAM_HEIGHT_MM
                    target_width = target_height * aspect
            wide = target_width > COLUMN_WIDTH_MM
        else:
            # 普通图片一律留在正文流里按单栏排布。跨栏要靠浮动 figure，会漂到页底，
            # 图注与上下文文字都会跟图片分离，图文混排的顺序也会被打乱。
            target_width = COLUMN_WIDTH_MM
            target_height = target_width / aspect
            if target_height > MAX_IMAGE_HEIGHT_MM:
                target_height = MAX_IMAGE_HEIGHT_MM
                target_width = target_height * aspect
            wide = False
        markup = f'#image("../assets/{path.name}", width: {target_width:.1f}mm)'
        if wide:
            self.stats["wide_images"] += 1
            return (
                "#figure(\n  align(center)[" + markup + "],\n"
                '  placement: bottom,\n  scope: "parent",\n)'
            )
        self.stats["images"] += 1
        return "#align(center)[" + markup + "]"

    def table_markup(self, block):
        data = block["c"]
        columns = len(data[2])
        head_rows = data[3][1]
        body_rows = data[4][0][3]
        rows = head_rows + body_rows
        widths = [0.0] * columns
        floors = [0.0] * columns
        for row in rows:
            for index, cell in enumerate(row[1]):
                groups = [inner["c"] for inner in cell[4] if inner.get("t") in {"Para", "Plain"}]
                flat = [node for group in groups for node in group]
                widths[index] = max(widths[index], inline_width(flat))
                floors[index] = max(floors[index], inline_floor(flat))
        for index in range(columns):
            floors[index] = max(floors[index], min(widths[index], LABEL_FLOOR_EM))
        self.stats["tables"] += 1
        font = TABLE_FONT_PT
        padding = columns * 1.4
        required = sum(floors) + padding
        column_em = COLUMN_WIDTH_MM / EM_MM
        full_em = FULL_WIDTH_MM / EM_MM
        # 通栏表格用浮动 figure 承载，会漂离它所属的标题，阅读顺序错乱。
        # 因此只按列宽下限需求判断：最小字号下单栏放得下就留在单栏，放不下才转通栏。
        wide = columns >= 6 or required > column_em * (FONT_PT / MIN_TABLE_FONT_PT)
        target_em = full_em if wide else column_em
        if required > target_em * (FONT_PT / font):
            font = max(MIN_TABLE_FONT_PT, FONT_PT * target_em / required)
        available = target_em * (FONT_PT / font)
        flexible = [min(max(width, 6.0), 26.0) for width in widths]
        total = sum(flexible)
        shares = [weight / total * available for weight in flexible]
        for index in range(columns):
            shares[index] = max(shares[index], floors[index] + 1.2)
        overflow = sum(shares) - available
        if overflow > 0:
            open_indexes = [index for index in range(columns) if shares[index] > floors[index] + 1.2]
            reducible = sum(shares[index] - floors[index] - 1.2 for index in open_indexes)
            if reducible > 0:
                for index in open_indexes:
                    shares[index] -= overflow * (shares[index] - floors[index] - 1.2) / reducible
        spec = ", ".join(f"{share * font:.2f}pt" for share in shares)
        cells = []
        for row_index, row in enumerate(rows):
            rendered = []
            for cell in row[1]:
                groups = [inner["c"] for inner in cell[4] if inner.get("t") in {"Para", "Plain"}]
                flat = [node for group in groups for node in group]
                token = self.job(flat)
                if row_index < len(head_rows):
                    rendered.append(f"[#strong[{token}]]")
                else:
                    rendered.append(f"[{token}]")
            cells.append("      " + ", ".join(rendered) + ",")
        header = "\n".join(cells[: len(head_rows)])
        body = "\n".join(cells[len(head_rows):])
        table_lines = [
            "table(",
            f"  columns: ({spec}),",
            "  inset: (x: 3pt, y: 4pt),",
            "  align: (left + top,) * " + str(columns) + ",",
            "  stroke: none,",
            "  table.hline(stroke: 0.7pt),",
            "  table.header(",
            header,
            "    table.hline(stroke: 0.4pt),",
            "  ),",
            body,
            "  table.hline(stroke: 0.7pt),",
            ")",
        ]
        table = "\n".join(table_lines)
        if wide:
            self.stats["wide_tables"] += 1
            # placement: auto 会把跨栏表格浮动到页首，排在它所属的标题之前，阅读顺序错乱。
            # 固定到页底，表格留在所属标题之后。
            return (
                "#figure(\n  align(center)[#set text(size: " + f"{font}pt" + ")\n#" + table + "],\n"
                '  placement: bottom,\n  scope: "parent",\n)'
            )
        return (
            f"#block(breakable: true)[#set text(size: {font}pt)\n"
            f"#set table.cell(breakable: false)\n#" + table + "\n]"
        )

    def list_markup(self, block, depth=0):
        ordered = block["t"] == "OrderedList"
        items = block["c"][1] if ordered else block["c"]
        function = "enum" if ordered else "list"
        if ordered and depth == 0:
            self.enum_counter += 1
            start = self.enum_counter
            self.enum_counter += len(items) - 1
            # 顶层有序列表用「1)」，与三级标题的「1.」区分开，否则两者同形，层级读不出来。
            head = f'#{function}(start: {start}, numbering: "1)",'
        elif ordered:
            head = f'#{function}(numbering: "a.",'
        else:
            head = f"#{function}("
        lines = [head]
        for item in items:
            parts = []
            for inner in item:
                kind = inner.get("t")
                if kind in {"Para", "Plain"}:
                    parts.append(self.job(inner["c"]))
                elif kind in {"OrderedList", "BulletList"}:
                    parts.append(self.list_markup(inner, depth + 1))
            body = "\n\n".join(part for part in parts if part)
            lines.append(f"  {function}.item([\n{body}\n  ]),")
        lines.append(")")
        return "\n".join(lines)

    def heading_markup(self, block):
        level, _, inlines = block["c"]
        trimmed, title = trim_heading(inlines)
        title = title.strip()
        self.enum_counter = 0
        if title in self.project.unnumbered:
            self.unnumbered_depth = level
            token = self.job(inlines)
            return f"#heading(level: {level}, numbering: none)[{token}]"
        if self.unnumbered_depth and level > self.unnumbered_depth:
            token = self.job(inlines)
            return f"#heading(level: {level}, numbering: none)[{token}]"
        if self.unnumbered_depth and level <= self.unnumbered_depth:
            self.unnumbered_depth = 0
        token = self.job(trimmed)
        if not title:
            return f"#heading(level: {level}, numbering: none)[{token}]"
        return f"#heading(level: {level})[{token}]"

    def blocks(self, blocks):
        output = []
        index = 0
        while index < len(blocks):
            block = blocks[index]
            kind = block.get("t")
            if kind == "Header" and block["c"][0] == 1:
                inlines = block["c"][2]
                token = self.job(inlines)
                pieces = [f'#text(size: 15pt, weight: "bold")[{token}]']
                if index + 1 < len(blocks) and blocks[index + 1].get("t") == "Para":
                    following = blocks[index + 1]
                    if not any(image_url(node) for node in following["c"]) and len(plain_text(following["c"])) <= 60:
                        pieces.append(f"#v(2pt)#text(size: 9pt)[{self.job(following['c'])}]")
                        index += 1
                output.append(
                    "#figure(\n  block(width: 100%, align(left)[\n    #set par(first-line-indent: 0pt)\n    "
                    + "\n    ".join(pieces)
                    + '\n  ]),\n  placement: top,\n  scope: "parent",\n)'
                )
                index += 1
                continue
            index += 1
            if kind == "Header":
                output.append(self.heading_markup(block))
                continue
            if kind == "CodeBlock" and "mermaid" in block["c"][0][1]:
                code = block["c"][1]
                if code.lstrip().startswith("mindmap"):
                    self.stats["skipped_mindmaps"] += 1
                    continue
                digest = hashlib.sha256((code + "typst-v1").encode()).hexdigest()[:24]
                source = self.project.assets / (digest + ".mmd")
                png = self.project.assets / (digest + ".png")
                source.write_text(code, encoding="utf-8")
                if not png.exists():
                    subprocess.run(["node", str(self.project.renderer), str(source), str(png)], check=True)
                with Image.open(png) as picture:
                    aspect = picture.width / picture.height
                output.append(self.image_markup(png, aspect > DIAGRAM_WIDE_ASPECT, True))
                self.stats["flowcharts"] += 1
                continue
            if kind == "CodeBlock" and not block["c"][0][1] and re.match(r"(?:[-*+] |\d+\. )", block["c"][1]):
                converted = subprocess.run(
                    ["pandoc", "-f", "markdown", "-t", "json"],
                    input=block["c"][1],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                output.append(self.blocks(json.loads(converted.stdout)["blocks"]))
                continue
            if kind == "Table":
                output.append(self.table_markup(block))
                continue
            if kind in {"OrderedList", "BulletList"}:
                output.append(self.list_markup(block))
                continue
            if kind == "Figure":
                # `![说明](地址)` 独立成段时 pandoc 产出 Figure 块，图片在 body 里，alt 文本在 caption 里。
                output.append(self.blocks(block["c"][2]))
                inlines = [
                    node
                    for group in block["c"][1][1]
                    if group.get("t") in {"Para", "Plain"}
                    for node in group["c"]
                ]
                if plain_text(inlines).strip():
                    output.append("#align(center)[#text(size: 8.5pt)[" + self.job(inlines) + "]]")
                continue
            if kind in {"Para", "Plain"}:
                output.extend(self.paragraph_markup(block["c"]))
                continue
            if kind == "RawBlock":
                continue
            raise RuntimeError(f"未处理的块类型 {kind}")
        return "\n\n".join(part for part in output if part)

    def paragraph_markup(self, inlines):
        # 段落里的图片一律提升为独立块，按出现顺序与文字交替排布，图文混排不丢内容。
        segments = []
        text = []
        for node in inlines:
            url = image_url(node)
            if url is None:
                text.append(node)
                continue
            if text:
                segments.append(("text", text))
                text = []
            segments.append(("image", url))
        if text:
            segments.append(("text", text))
        if not any(kind == "image" for kind, _ in segments):
            return [self.job(inlines)]
        parts = []
        for kind, value in segments:
            if kind == "text":
                if plain_text(value).strip():
                    parts.append(self.job(value))
                continue
            path = self.images[value]
            parts.append(self.image_markup(path, False, False))
        return parts

    def chapter(self, name, document, page_break=True):
        self.enum_counter = 0
        self.unnumbered_depth = 0
        blocks = document["blocks"]
        if not blocks or blocks[0].get("t") != "Header" or blocks[0]["c"][0] != 1:
            title = self.project.titles.get(name, name)
            heading = {"t": "Header", "c": [1, ["", [], []], [{"t": "Str", "c": title}]]}
            blocks = [heading] + blocks
        body = self.blocks(blocks)
        # 没有导览页时文档从第一章开始，章首的分页符会留下一整页空白。
        head = "#pagebreak()\n" if page_break else ""
        return f'{head}#label("chap-{name}")\n#counter(heading).update(0)\n\n' + body

    def guide_markup(self, names, titles, keywords):
        rows = []
        for name in names:
            joined = "、".join(keywords.get(name, []))
            rows.append(
                f'    [{titles[name]}], [#context {{ query(label("chap-{name}")).first().location().page() }}], [{joined}],'
            )
        lines = [
            "#figure(",
            "  align(center)[",
            '    #text(size: 16pt, weight: "bold")[快速导览]',
            "    #v(2pt)",
            "    #text(size: 9pt)[按章节标注起始页码与内容关键词]",
            "    #v(6pt)",
            "    #table(",
            "      columns: (auto, auto, 1fr),",
            "      inset: (x: 4pt, y: 3pt),",
            "      align: (left, center, left),",
            "      stroke: none,",
            "      table.hline(stroke: 0.7pt),",
            "      table.header(",
            "        [#strong[章节]], [#strong[起始页]], [#strong[内容关键词]],",
            "        table.hline(stroke: 0.4pt),",
            "      ),",
            "\n".join(rows),
            "      table.hline(stroke: 0.7pt),",
            "    )",
            "  ],",
            "  placement: top,",
            '  scope: "parent",',
            ")",
        ]
        return "\n".join(lines)


PREAMBLE = """#let cjk-number(n) = {{
  let digits = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九")
  if n < 10 {{ digits.at(n) }}
  else if n < 20 {{ "十" + (if n == 10 {{ "" }} else {{ digits.at(calc.rem(n, 10)) }}) }}
  else {{ digits.at(calc.floor(n / 10)) + "十" + (if calc.rem(n, 10) == 0 {{ "" }} else {{ digits.at(calc.rem(n, 10)) }}) }}
}}

#let doc-title = {title}

#set page(
  paper: "a4",
  margin: (x: {margin}mm, y: 14mm),
  columns: 2,
  header: context {{
    if counter(page).get().first() > 1 [
      #set text(size: 8pt)
      #doc-title
      #h(1fr)
      #counter(page).display()
    ]
  }},
)

#set text(font: "{font}", size: {size}pt, lang: "zh", overhang: false)
#set columns(gutter: {gutter}mm)
#set par(leading: {leading}em, spacing: 0.55em, justify: false, first-line-indent: (amount: 2em, all: true))
#show math.text: set text(font: "{font}")
#show math.equation.where(block: true): it => layout(size => {{
  let measured = measure(it)
  if measured.width > size.width {{
    let factor = size.width / measured.width
    scale(x: factor * 100%, y: factor * 100%, origin: left + horizon, reflow: true, it)
  }} else {{ it }}
}})
#set heading(numbering: (..levels) => {{
  let level = levels.len()
  let value = levels.at(level - 1)
  if level == 2 {{ cjk-number(value) + "、" }}
  else if level == 3 {{ str(value) + "." }}
  else {{ "(" + str(value) + ")" }}
}})
#show heading.where(level: 2): it => block(
  width: 100%,
  fill: luma(212),
  inset: (x: 4pt, y: 2.5pt),
  radius: 0pt,
  breakable: false,
  above: 0.9em,
  below: 0.45em,
)[#set text(weight: "bold", size: 12pt)
  #set par(first-line-indent: 0pt)
  #it]
#show heading.where(level: 3): it => block(
  width: 100%,
  fill: luma(232),
  inset: (x: 4pt, y: 2pt),
  radius: 0pt,
  breakable: false,
  above: 0.8em,
  below: 0.4em,
)[#set text(weight: "bold", size: 10.5pt)
  #set par(first-line-indent: 0pt)
  #it]
#show heading.where(level: 4): it => block(
  width: 100%,
  stroke: (left: 2pt + luma(120)),
  inset: (x: 4pt, y: 1.5pt),
  breakable: false,
  above: 0.7em,
  below: 0.35em,
)[#set text(weight: "bold", size: 10pt)
  #set par(first-line-indent: 0pt)
  #it]
#show raw: set text(font: "{raw_font}", size: 8.5pt)
"""


def chapter_keywords(document, project):
    blocks = document["blocks"]
    sections = []
    for block in blocks:
        if block.get("t") == "Header" and block["c"][0] == 2:
            title = strip_prefix(plain_text(block["c"][2])).strip()
            if title and title not in project.unnumbered:
                sections.append(title)
    keywords = []
    if project.keyword_section:
        for index, block in enumerate(blocks):
            if block.get("t") == "Header" and project.keyword_section in plain_text(block["c"][2]):
                for following in blocks[index + 1:]:
                    if following.get("t") == "Header":
                        break
                    if following.get("t") != "Table":
                        continue
                    data = following["c"]
                    head_rows = data[3][1]
                    body_rows = data[4][0][3]
                    for row in body_rows if head_rows else head_rows + body_rows:
                        cell = row[1][-1]
                        pieces = [plain_text(group["c"]) for group in cell[4] if group.get("t") in {"Para", "Plain"}]
                        text = "".join(pieces)
                        for piece in re.split(r"[、，,；;]", text):
                            piece = piece.strip()
                            if piece and piece not in keywords:
                                keywords.append(piece)
                    break
                break
    return keywords or sections


def load_config(root):
    path = Path(root) / "print.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def build(root, names=None, with_guide=True):
    config = load_config(root)
    project = Project(root, config)
    project.assets.mkdir(exist_ok=True)
    project.output.mkdir(exist_ok=True)
    ordered = names or config.get("chapters") or sorted(path.stem for path in project.source.glob("*.md"))
    documents = {}
    urls = set()
    for name in ordered:
        converted = subprocess.run(
            ["pandoc", "-f", "markdown", "-t", "json", str(project.source / (name + ".md"))],
            capture_output=True,
            text=True,
            check=True,
        )
        doc = json.loads(converted.stdout)
        documents[name] = doc
        urls.update(url for node in walk(doc) if (url := image_url(node)))
    with ThreadPoolExecutor(max_workers=8) as pool:
        images = dict(pool.map(project.download, urls))
    print(f"已保存 {len(images)} 个图片文件", flush=True)

    emitter = Emitter(project, images)
    titles = {}
    keywords = {}
    for name in ordered:
        blocks = documents[name]["blocks"]
        if blocks and blocks[0].get("t") == "Header" and blocks[0]["c"][0] == 1:
            titles[name] = plain_text(blocks[0]["c"][2]).strip()
        else:
            titles[name] = project.titles.get(name, name)
        keywords[name] = chapter_keywords(documents[name], project)

    parts = []
    if with_guide:
        parts.append(emitter.guide_markup(ordered, titles, keywords))
    for index, name in enumerate(ordered):
        parts.append(emitter.chapter(name, documents[name], page_break=with_guide or index > 0))
    body = "\n\n".join(parts)
    emitter.convert_jobs()
    body = emitter.substitute(body)

    preamble = PREAMBLE.format(
        margin=MARGIN_X_MM,
        gutter=COLUMN_SEP_MM,
        size=FONT_PT,
        leading=f"{LEADING_EM:.3f}",
        title=json.dumps(project.title, ensure_ascii=False),
        font=project.font,
        raw_font=project.raw_font,
    )
    typ_path = project.output / "Book.typ"
    typ_path.write_text(preamble + "\n" + body + "\n", encoding="utf-8")
    pdf_path = project.output / "Book.pdf"
    subprocess.run([str(project.typst), "compile", "--root", str(project.root), str(typ_path), str(pdf_path)], check=True)
    print(json.dumps(emitter.stats, ensure_ascii=False), flush=True)

    from pypdf import PdfReader

    pages = len(PdfReader(str(pdf_path)).pages)
    target = project.root / project.output_name
    target.write_bytes(pdf_path.read_bytes())
    print(f"已生成 {target.name}，共 {pages} 页")
    return target


def main():
    parser = argparse.ArgumentParser(description="把 source/ 下的 Markdown 编译成 A4 双栏打印版 PDF")
    parser.add_argument("root", help="项目根目录，包含 source/ 与 assets/")
    parser.add_argument("names", nargs="*", help="只生成指定章节，缺省生成全部")
    parser.add_argument("--no-guide", action="store_true", help="不生成导览页")
    arguments = parser.parse_args()
    build(arguments.root, arguments.names or None, with_guide=not arguments.no_guide)


if __name__ == "__main__":
    main()
