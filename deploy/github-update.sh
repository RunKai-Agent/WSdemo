#!/usr/bin/env bash
# Operator-triggered update. No cron, webhook, PAT in URLs, or background auto-restart.
set -euo pipefail
main() {
 [[ $EUID == 0 ]] || { echo '请使用sudo执行'; return 1; }
 source /etc/os-release
 [[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo '此入口支持Ubuntu 24.04'; return 1; }
 umask 077
 exec 9>/run/lock/biaozheng-github-update.lock
 flock -n 9 || { echo '已有更新进程，请等待完成'; return 1; }
 local source_dir branch
 source_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
 branch=${1:-main}
 git -C "$source_dir" check-ref-format --branch "$branch" >/dev/null
 [[ $(git -C "$source_dir" branch --show-current) == "$branch" ]] || { echo '当前检出分支不匹配，请先明确切换目标分支'; return 1; }
 [[ -z $(git -C "$source_dir" status --porcelain --untracked-files=normal) ]] || { echo '服务器仓库存在本地改动，拒绝覆盖；请先处理后重试'; return 1; }
 git -C "$source_dir" pull --ff-only origin "$branch"
 # The release body comes from the fetched commit; the source is never served over HTTP.
 bash "$source_dir/deploy/github-release.sh" "$source_dir"
}
main "$@"
