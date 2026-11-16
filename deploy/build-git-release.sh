#!/usr/bin/env bash
# Build exactly the committed checkout, never a dirty live application directory.
set -euo pipefail
source_dir=$(cd "${1:?用法：bash build-git-release.sh 仓库目录 输出包}" && pwd)
output=$(python3 -c 'import pathlib,sys;print(pathlib.Path(sys.argv[1]).resolve())' "${2:?缺少输出包路径}")
revision=$(git -C "$source_dir" rev-parse HEAD)
node -e 'const [a,b]=process.versions.node.split(".").map(Number);if(!(a>=24||(a===22&&b>=12)))process.exit(1)' || { echo '构建需要Node 24，或22.12以上的22版本'; exit 1; }
if [[ $EUID == 0 ]]; then
 cache_root=${BIAOZHENG_BUILD_CACHE:-/var/cache/biaozheng/build}
else
 cache_root=${BIAOZHENG_BUILD_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/biaozheng/build}
fi
cache_root=$(python3 -c 'import pathlib,sys;print(pathlib.Path(sys.argv[1]).resolve())' "$cache_root")
mkdir -p "$cache_root/frontend"
if [[ ${BIAOZHENG_BUILD_CACHE_LOCKED:-0} != 1 ]]; then
 exec python3 "$source_dir/deploy/dependency-cache.py" lock "$cache_root/build.lock" bash "$source_dir/deploy/build-git-release.sh" "$source_dir" "$output"
fi
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
git -C "$source_dir" archive "$revision" | tar -x -C "$build_dir"
cd "$build_dir/frontend"
dependencies=$(python3 "$source_dir/deploy/dependency-cache.py" frontend "$build_dir/frontend" "$cache_root/frontend")
ln -s "$dependencies" node_modules
NODE_OPTIONS=--max-old-space-size=512 npm run build
cd "$build_dir"
python3 -m scripts.package_demo --dist frontend/dist --output "$output" --revision "$revision" --node-version "$(node --version)"
echo "已构建提交 $revision"
