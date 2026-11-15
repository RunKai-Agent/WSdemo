#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo '请使用sudo执行'; exit 1; }
umask 077
source_dir=$(cd "${1:?缺少仓库目录}" && pwd)
revision=$(git -C "$source_dir" rev-parse HEAD)
if [[ -f /opt/biaozheng/current/build-version.json ]] && systemctl is-active --quiet biaozheng; then
 current=$(python3 -c 'import json;print(json.load(open("/opt/biaozheng/current/build-version.json")).get("git_commit",""))')
 [[ $current != "$revision" ]] || { echo "当前已是提交 $revision，无需重复发布"; exit 0; }
fi
python3 "$source_dir/deploy/check-idle.py" /var/lib/biaozheng/data
available=$(df --output=avail -k /opt | tail -1)
(( available > 5*1024*1024 )) || { echo '至少需要5GiB可用空间'; exit 1; }
apt-get update
apt-get install -y --no-install-recommends curl ca-certificates xz-utils python3 git
tools_dir=/opt/biaozheng-build-tools
install -d -m 755 "$tools_dir"
if [[ ! -x $tools_dir/node24/bin/node ]]; then
 case $(uname -m) in x86_64) arch=x64;; aarch64|arm64) arch=arm64;; *) echo '不支持的CPU架构'; exit 1;; esac
 download_dir=$(mktemp -d)
 trap 'rm -rf -- "$download_dir"' EXIT
 curl --fail --location --proto '=https' --tlsv1.2 --max-time 180 https://nodejs.org/dist/latest-v24.x/SHASUMS256.txt -o "$download_dir/SHASUMS256.txt"
 filename=$(awk -v arch="$arch" '$2 ~ "^node-v24\\.[0-9]+\\.[0-9]+-linux-" arch "\\.tar\\.xz$" {print $2}' "$download_dir/SHASUMS256.txt")
 [[ $filename =~ ^node-v24\.[0-9]+\.[0-9]+-linux-(x64|arm64)\.tar\.xz$ ]] || { echo '无法确定官方Node 24下载文件'; exit 1; }
 curl --fail --location --proto '=https' --tlsv1.2 --max-time 300 "https://nodejs.org/dist/latest-v24.x/$filename" -o "$download_dir/$filename"
 (cd "$download_dir"; grep "  $filename$" SHASUMS256.txt | sha256sum -c -)
 mkdir "$download_dir/node"
 tar -xJf "$download_dir/$filename" --strip-components=1 -C "$download_dir/node"
 mv "$download_dir/node" "$tools_dir/node24"
 chmod -R a+rX,go-w "$tools_dir/node24"
 rm -rf -- "$download_dir"
 trap - EXIT
fi
export PATH="$tools_dir/node24/bin:$PATH"
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
bash "$source_dir/deploy/build-git-release.sh" "$source_dir" "$build_dir/release.tar.gz"
bash "$source_dir/deploy/install-ubuntu.sh" "$build_dir/release.tar.gz"
echo "GitHub部署完成：$revision；账号、密钥与案件数据保持在原数据目录。"
