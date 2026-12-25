#!/bin/sh
# 安装本 skill 依赖的 Typst 编译器与流程图渲染依赖。
# 用法：sh scripts/setup_env.sh [typst 安装目录]
set -eu

SKILL_ROOT=$(cd "$(dirname "$0")/.." && pwd)
TYPST_VERSION=${TYPST_VERSION:-0.15.1}
INSTALL_DIR=${1:-$SKILL_ROOT/.tools}

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) ASSET=typst-aarch64-apple-darwin.tar.xz ;;
  Darwin-x86_64) ASSET=typst-x86_64-apple-darwin.tar.xz ;;
  Linux-aarch64|Linux-arm64) ASSET=typst-aarch64-unknown-linux-musl.tar.xz ;;
  Linux-x86_64) ASSET=typst-x86_64-unknown-linux-musl.tar.xz ;;
  *) echo "不支持的平台：$(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac

mkdir -p "$INSTALL_DIR"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "下载 Typst ${TYPST_VERSION}（${ASSET}）"
curl -fsSL -o "$WORK/typst.tar.xz" "https://github.com/typst/typst/releases/download/v${TYPST_VERSION}/${ASSET}"
tar xJf "$WORK/typst.tar.xz" -C "$WORK"
cp "$WORK/${ASSET%.tar.xz}/typst" "$INSTALL_DIR/typst"
"$INSTALL_DIR/typst" --version

echo "安装流程图渲染依赖到 ${SKILL_ROOT}/.render"
npm install --prefix "$SKILL_ROOT/.render" beautiful-mermaid@1.1.3 @resvg/resvg-js@2.6.2

echo
echo "完成。在项目根目录的 print.json 里写明 typst 路径，或导出环境变量："
echo "  export OPEN_BOOK_TYPST=${INSTALL_DIR}/typst"
