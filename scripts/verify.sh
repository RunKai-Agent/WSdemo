#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
.venv/bin/python -W error::ResourceWarning -m unittest discover -s tests -v
.venv/bin/python -m compileall -q backend scripts
