#!/usr/bin/env bash
# Query locally; contact apt only for packages that are actually absent.
set -euo pipefail
missing=()
for package in "$@"; do
 [[ $(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true) == 'install ok installed' ]] || missing+=("$package")
done
if (( ${#missing[@]} )); then
 echo "安装缺少的系统依赖：${missing[*]}"
 apt-get update
 apt-get install -y --no-install-recommends "${missing[@]}"
else
 echo '系统依赖已满足，跳过软件源更新和安装。'
fi
