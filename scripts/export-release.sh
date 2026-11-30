#!/usr/bin/env bash
#
# 发布包导出 + 泄露自检
#
# 作用：把本工程导出为一份可对外交付的 tar.gz，并自动拦截以下混入：
#   - 第三方/被分析仓库的代码（repo_storage/）
#   - 依赖目录与虚拟环境（venv/、node_modules/）
#   - 密钥文件、真实配置、数据库文件
#   - 构建产物（*.jar、target/、dist/、__pycache__/）
#   - 硬编码的 API Key / 令牌 / 私钥
#   - git 历史（.git/）
#
# 说明：产物为 tar.gz 而非 zip——macOS 自带 unzip 解压含中文文件名（部署文档.md）
#       的 zip 存在编码缺陷，tar 按字节透传 UTF-8 无此问题；Windows 端用
#       7-Zip / WinRAR 可正常解压 tar.gz。
# 依赖：git、tar、shasum（macOS / Linux 均可用）
#
# 用法：
#   scripts/export-release.sh                  # 导出到 dist/
#   scripts/export-release.sh -v v1.2.0        # 指定版本号
#   scripts/export-release.sh -o /tmp/out      # 指定输出目录
#   scripts/export-release.sh --allow-dirty    # 允许工作区存在未提交改动
#   scripts/export-release.sh --dry-run        # 只体检不产出
#
# 退出码：0 通过（可发布） / 1 存在阻断问题（产物已作废） / 2 参数或环境错误

set -Eeuo pipefail

# ---------------------------------------------------------------- 参数与常量

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION=""
OUT_DIR="$ROOT/dist"
ALLOW_DIRTY=0
DRY_RUN=0

usage() {
  sed -n '3,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -v|--version)   VERSION="${2:-}"; shift 2 ;;
    -o|--out)       OUT_DIR="${2:-}"; shift 2 ;;
    --allow-dirty)  ALLOW_DIRTY=1; shift ;;
    --dry-run)      DRY_RUN=1; shift ;;
    -h|--help)      usage ;;
    *) echo "未知参数：$1（用 -h 查看用法）" >&2; exit 2 ;;
  esac
done

[[ -z "$VERSION" ]] && VERSION="v$(date +%Y%m%d)"
case "$VERSION" in v*) ;; *) VERSION="v${VERSION}" ;; esac
NAME="codeagent-${VERSION}"

if [[ -t 1 ]]; then
  RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YEL=$'\033[1;33m'; BOLD=$'\033[1m'; RST=$'\033[0m'
else
  RED=""; GRN=""; YEL=""; BOLD=""; RST=""
fi

ERRORS=0; WARNINGS=0
die()  { echo "${RED}[FATAL]${RST} $*" >&2; exit 2; }
fail() { echo "  ${RED}[ERROR]${RST} $*"; ERRORS=$((ERRORS + 1)); }
warn() { echo "  ${YEL}[WARN ]${RST} $*"; WARNINGS=$((WARNINGS + 1)); }
ok()   { echo "  ${GRN}[ OK  ]${RST} $*"; }
head2(){ echo; echo "${BOLD}$*${RST}"; }

# ---------------------------------------------------------------- 0. 环境检查

command -v git    >/dev/null 2>&1 || die "缺少 git"
command -v tar   >/dev/null 2>&1 || die "缺少 tar"
command -v shasum >/dev/null 2>&1 || die "缺少 shasum"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "当前不在 git 仓库中"

head2 "0. 工作区状态"
DIRTY="$(git status --porcelain)"
if [[ -n "$DIRTY" ]]; then
  if [[ $ALLOW_DIRTY -eq 0 ]]; then
    echo "  以下改动尚未提交（git archive 只导出已提交内容，未提交部分会丢失）："
    echo "$DIRTY" | head -10 | sed 's/^/      /'
    [[ $(printf '%s\n' "$DIRTY" | grep -c .) -gt 10 ]] && echo "      ...（已省略）"
    die "请先提交改动，或加 --allow-dirty 明确接受。"
  fi
  warn "工作区有未提交改动，以下内容不会进入发布包："
  echo "$DIRTY" | head -10 | sed 's/^/        /'
else
  ok "工作区干净"
fi
echo "  提交：$(git rev-parse --short HEAD)  版本：${VERSION}"

# ---------------------------------------------------------------- 1. 导出

TMPROOT="$(mktemp -d)"
TMPTAR="${TMPROOT}/${NAME}.tar.gz"
SCAN="${TMPROOT}/scan"
mkdir -p "$SCAN"
trap 'rm -rf "$TMPROOT"' EXIT

head2 "1. 导出源码快照"
git archive --format=tar.gz --prefix="${NAME}/" -o "$TMPTAR" HEAD
tar -xzf "$TMPTAR" -C "$SCAN"
PKG="${SCAN}/${NAME}"
LIST="${TMPROOT}/filelist.txt"
(cd "$PKG" && find . -type f | sed 's|^\./||' | LC_ALL=C sort) > "$LIST"
ok "已导出 $(printf '%s\n' "$(grep -c . "$LIST" || true)") 个文件"

# ---------------------------------------------------------------- 2. 禁入文件

head2 "2. 禁入文件检查（第三方代码 / 依赖 / 密钥 / 数据库 / 构建产物）"
FORBIDDEN=(
  '(^|/)repo_storage/'      # 被分析仓库的克隆，非本项目资产
  '(^|/)venv/' '(^|/)\.venv/'
  '(^|/)node_modules/'
  '(^|/)\.git/'
  '(^|/)__pycache__/' '(^|/)\.pytest_cache/'
  '(^|/)target/' '(^|/)dist/' '(^|/)build/'
  '\.(env|envrc)$'          # 真实配置（.env.example 不受影响）
  '\.db$' '\.db-' '\.db\.bak'
  '\.jar$' '\.class$' '\.pyc$' '\.pyo$'
  '\.log$'
  '\.pem$' '\.key$' '\.p12$' '\.pfx$' 'credentials.*\.json$'
  'id_rsa' 'id_ed25519'
  '\.codebuddy/' '\.cursor/' '\.trae/' '\.idea/' '\.vscode/'
  '(^|/)\.DS_Store$'
)
fhits=0
while IFS= read -r pat; do
  m="$(grep -E "$pat" "$LIST" 2>/dev/null || true)"
  if [[ -n "$m" ]]; then
    fail "命中禁入模式 ${pat}（$(printf '%s\n' "$m" | grep -c .) 项）"
    printf '%s\n' "$m" | head -5 | sed 's/^/          /'
    fhits=$((fhits + 1))
  fi
done < <(printf '%s\n' "${FORBIDDEN[@]}")
[[ $fhits -eq 0 ]] && ok "无禁用内容混入"

# ---------------------------------------------------------------- 3. 必需文件

head2 "3. 交付完整性检查"
REQUIRED=(
  "LICENSE" "THIRD_PARTY.md" "README.md" "CHANGELOG.md" "CONTRIBUTING.md" "SECURITY.md"
  "backend/requirements.txt" "backend/.env.example"
  "frontend/package.json" "frontend/package-lock.json"
  "spoon-analyzer/pom.xml" "spoon-analyzer/README.md"
  "docs/ARCHITECTURE.md" "部署文档.md"
)
missing=0
for f in "${REQUIRED[@]}"; do
  if ! grep -qxF "$f" "$LIST"; then
    fail "缺失必需文件：${f}"
    missing=$((missing + 1))
  fi
done
[[ $missing -eq 0 ]] && ok "必需文件齐全（$(printf '%s\n' "${#REQUIRED[@]}") 项）"

# ---------------------------------------------------------------- 4. 敏感串

head2 "4. 硬编码凭证扫描"
SECRET_RE='sk-[A-Za-z0-9]{20,}|sk-ant-[A-Za-z0-9_-]{24,}|AKIA[0-9A-Z]{16}|LTAI[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|xox[baprs]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
# 排除：示例配置模板、本脚本自身（内含上述正则字面量）
shits="$(grep -rEIn "$SECRET_RE" "$PKG" 2>/dev/null \
         | grep -vE '/\.env\.example:|/scripts/export-release\.sh:' || true)"
if [[ -n "$shits" ]]; then
  fail "疑似硬编码密钥/令牌（$(printf '%s\n' "$shits" | grep -c .) 处，仅显示位置不显示内容）"
  printf '%s\n' "$shits" | awk -F: '{print "          " $1 ":" $2}' | head -10
else
  ok "未发现硬编码凭证"
fi

# ---------------------------------------------------------------- 5. 弱告警

head2 "5. 需要人工确认的项"
SOFT_RE='(password|passwd|secret|api_?key|token)[[:space:]]*[:=][[:space:]]*["'"'"'][^"'"'"']{8,}["'"'"']'
soft="$(grep -rEIn "$SOFT_RE" "$PKG" 2>/dev/null \
        | grep -vE '/\.env\.example:|/scripts/export-release\.sh:|\.md:' || true)"
if [[ -n "$soft" ]]; then
  warn "疑似明文口令赋值（$(printf '%s\n' "$soft" | grep -c .) 处）"
  printf '%s\n' "$soft" | awk -F: '{print "          " $1 ":" $2}' | head -10
else
  ok "无明文口令"
fi

PRIV_RE='/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\Users\\'
priv="$(grep -rEIn "$PRIV_RE" "$PKG" 2>/dev/null \
        | grep -vE '/scripts/export-release\.sh:' || true)"
if [[ -n "$priv" ]]; then
  warn "含本机绝对路径（$(printf '%s\n' "$priv" | grep -c .) 处，建议改为相对路径）"
  printf '%s\n' "$priv" | awk -F: '{print "          " $1 ":" $2}' | head -10
else
  ok "无本机私有路径"
fi

# ---------------------------------------------------------------- 6. 许可证

head2 "6. 许可证合规"
grep -qi 'MIT License' "${PKG}/LICENSE" 2>/dev/null \
  && ok "LICENSE 为 MIT，随包保留版权声明即满足义务" \
  || fail "LICENSE 缺失或非 MIT，请先确认再分发"
grep -q 'CeCILL' "${PKG}/THIRD_PARTY.md" 2>/dev/null \
  && ok "THIRD_PARTY.md 已声明 Spoon(CeCILL-C) / JDT(EPL-2.0) 义务" \
  || warn "THIRD_PARTY.md 未声明 Spoon 许可证，分发 jar 前务必核对"

# ---------------------------------------------------------------- 7. 产出

head2 "7. 汇总"
SIZE="$(du -sh "$TMPTAR" 2>/dev/null | awk '{print $1}')"
SHA="$(shasum -a 256 "$TMPTAR" | awk '{print $1}')"
echo "  文件数：$(grep -c . "$LIST")    包大小：${SIZE:-未知}"
echo "  SHA256：${SHA}"

if [[ $ERRORS -gt 0 ]]; then
  echo
  echo "${RED}✗ 未通过：${ERRORS} 项阻断问题、${WARNINGS} 项待确认。发布包已作废，未写入 ${OUT_DIR}${RST}"
  exit 1
fi

if [[ $DRY_RUN -eq 1 ]]; then
  echo
  echo "${GRN}✓ 体检通过${RST}（${WARNINGS} 项待确认）。--dry-run 模式，未产出文件。"
  exit 0
fi

mkdir -p "$OUT_DIR"
mv "$TMPTAR" "${OUT_DIR}/${NAME}.tar.gz"
printf '%s  %s\n' "$SHA" "${NAME}.tar.gz" > "${OUT_DIR}/${NAME}.sha256"
echo
echo "${GRN}✓ 通过${RST}（${WARNINGS} 项待确认），已产出："
echo "    ${OUT_DIR}/${NAME}.tar.gz"
echo "    ${OUT_DIR}/${NAME}.sha256"
[[ $WARNINGS -gt 0 ]] && echo "${YEL}  提示：上架前请人工核对上述 WARN 项。${RST}"
