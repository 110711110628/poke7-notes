#!/bin/bash
# 把本仓库推到 GitHub（适配 ghfast 代理）
#
# 背景：家服务器的 git 配置把 https://github.com/ 重写到 ghfast.top 代理。
#       代理能"创建"ref，但不能"更新"已存在的 ref（报 cannot lock ref）。
#       所以这里走：推临时分支 → 用 API 把 main 指过去 → 删临时分支。
#
# 用法:
#   ./scripts/misc/push-ghfast.sh                 # 推当前 main
#   ./scripts/misc/push-ghfast.sh <分支名>
#
# 依赖: curl, git；凭据取自 ~/.git-credentials（credential.helper=store）
set -u

BRANCH="${1:-main}"
REPO_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_DIR"

# ---- 凭据 ----
CRED="${HOME}/.git-credentials"
[ -f "$CRED" ] || { echo "[!] 找不到 $CRED"; exit 1; }
TOK=$(python3 -c "
import re, sys
for line in open('$CRED').read().strip().splitlines():
    m = re.match(r'https://[^:]+:([^@]+)@', line)
    if m:
        print(m.group(1)); break
")
[ -n "${TOK:-}" ] || { echo "[!] 未取到 token"; exit 1; }

# ---- 远端地址（从 origin 推出来）----
REMOTE=$(git remote get-url origin 2>/dev/null)
[ -n "$REMOTE" ] || { echo "[!] 没有 origin 远端"; exit 1; }
OWNER_REPO=$(echo "$REMOTE" | sed -E 's#.*github\.com[:/]+##; s#\.git$##')
echo "==> 目标: $OWNER_REPO  分支: $BRANCH"

# ---- 1) 推临时分支（代理允许创建）----
TMP="staging-$(date +%s)"
echo "==> ① 推临时分支 $TMP"
GIT_TERMINAL_PROMPT=0 git push origin "HEAD:refs/heads/$TMP" || exit 1

# ---- 2) API 把目标分支指过去 ----
SHA=$(git rev-parse HEAD)
echo "==> ② API 更新 $BRANCH -> ${SHA:0:12}"
curl -s --max-time 30 -X PATCH \
     -H "Authorization: token $TOK" -H "Accept: application/vnd.github+json" \
     -d "{\"sha\":\"$SHA\",\"force\":true}" \
     "https://api.github.com/repos/$OWNER_REPO/git/refs/heads/$BRANCH" \
  | python3 -c "
import sys, json
d = json.load(sys.stdin)
if d.get('object'):
    print('    OK:', d['ref'], '->', d['object']['sha'][:12])
else:
    print('    失败:', d.get('message')); sys.exit(1)
" || exit 1

# ---- 3) 删临时分支 ----
echo "==> ③ 清理临时分支"
curl -s -o /dev/null -w "    HTTP %{http_code}\n" --max-time 30 -X DELETE \
     -H "Authorization: token $TOK" \
     "https://api.github.com/repos/$OWNER_REPO/git/refs/heads/$TMP"

echo "==> 完成: https://github.com/$OWNER_REPO"