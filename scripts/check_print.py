import argparse
import re
from pathlib import Path

import pdfplumber

MARKER_PATTERNS = [
    r"\$\$",
    r"\\frac",
    r"\\sqrt",
    r"\\text\{",
    r"\*\*",
    r"```",
    r"^#{1,6}\s",
    r"<u>",
    r"</u>",
    r"ZZJOB",
    r"ZZBOX",
    r"mermaid",
]


def main():
    parser = argparse.ArgumentParser(description="检查打印版 PDF 的尺寸、越界、空白页和未转换标记")
    parser.add_argument("pdf", help="待检查的 PDF 路径")
    arguments = parser.parse_args()
    path = Path(arguments.pdf)

    with pdfplumber.open(path) as pdf:
        pages = pdf.pages
        text = "".join(page.extract_text() or "" for page in pages)
        outside_chars = [
            (index, char)
            for index, page in enumerate(pages, 1)
            for char in page.chars
            if char["x0"] < 0 or char["x1"] > page.width or char["top"] < 0 or char["bottom"] > page.height
        ]
        outside_images = [
            (index, image)
            for index, page in enumerate(pages, 1)
            for image in page.images
            if image["x0"] < 0 or image["x1"] > page.width or image["top"] < 0 or image["bottom"] > page.height
        ]
        a4 = all(abs(page.width - 595.28) < 1 and abs(page.height - 841.89) < 1 for page in pages)
        empty_pages = [
            index
            for index, page in enumerate(pages, 1)
            if len((page.extract_text() or "").strip()) < 20 and not page.images
        ]
        markers = [
            (index, line["text"])
            for index, page in enumerate(pages, 1)
            for line in page.extract_text_lines()
            if any(re.search(pattern, line["text"]) for pattern in MARKER_PATTERNS)
        ]
        fonts = {char["fontname"] for page in pages for char in page.chars}

    print(f"页数={len(pages)} A4={a4} 图片={sum(len(page.images) for page in pages)}")
    print(f"超出页面字符={len(outside_chars)} 超出页面图片={len(outside_images)}")
    print(f"几乎空白页={empty_pages}")
    print(f"未转换的源码标记={markers[:10]} 共 {len(markers)} 处")
    print(f"字体={sorted(fonts)}")

    for index, char in outside_chars[:5]:
        print("  越界字符", index, char["text"], round(char["x0"]), round(char["top"]))
    for index, image in outside_images[:5]:
        print("  越界图片", index, [round(image[key]) for key in ("x0", "x1", "top", "bottom")])


if __name__ == "__main__":
    main()
