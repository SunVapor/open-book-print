import argparse
from pathlib import Path

import fitz


def main():
    parser = argparse.ArgumentParser(description="把 PDF 逐页渲染成 PNG，用于逐页复核")
    parser.add_argument("pdf", help="待渲染的 PDF 路径")
    parser.add_argument("out", help="输出目录")
    parser.add_argument("--dpi", type=int, default=150, help="渲染分辨率，缺省 150")
    parser.add_argument("--pages", help="只渲染指定页码，逗号分隔，例如 1,3,5")
    arguments = parser.parse_args()

    document = fitz.open(arguments.pdf)
    directory = Path(arguments.out)
    directory.mkdir(parents=True, exist_ok=True)
    wanted = {int(item) for item in arguments.pages.split(",")} if arguments.pages else None
    count = 0
    for number, page in enumerate(document, 1):
        if wanted and number not in wanted:
            continue
        page.get_pixmap(dpi=arguments.dpi).save(directory / f"page-{number:02d}.png")
        count += 1
    print(f"已渲染 {count} 页到 {directory}")


if __name__ == "__main__":
    main()
