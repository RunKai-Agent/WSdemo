#!/usr/bin/env bash
# Build exactly the committed checkout, never a dirty live application directory.
set -euo pipefail
source_dir=$(cd "${1:?用法：bash build-git-release.sh 仓库目录 输出包}" && pwd)
output=$(python3 -c 'import pathlib,sys;print(pathlib.Path(sys.argv[1]).resolve())' "${2:?缺少输出包路径}")
revision=$(git -C "$source_dir" rev-parse HEAD)
node -e 'const [a,b]=process.versions.node.split(".").map(Number);if(!(a>=24||(a===22&&b>=12)))process.exit(1)' || { echo '构建需要Node 24，或22.12以上的22版本'; exit 1; }
build_dir=$(mktemp -d)
trap 'rm -rf -- "$build_dir"' EXIT
git -C "$source_dir" archive "$revision" | tar -x -C "$build_dir"
cd "$build_dir/frontend"
npm ci --ignore-scripts --no-audit --no-fund --cache "$build_dir/npm-cache"
NODE_OPTIONS=--max-old-space-size=512 npm run build
cd "$build_dir"
python3 -m scripts.package_demo --dist frontend/dist --output "$output" --revision "$revision" --node-version "$(node --version)"
echo "已构建提交 $revision"
