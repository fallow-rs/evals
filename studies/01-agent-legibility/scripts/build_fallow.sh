#!/bin/sh
# Build the pinned Fallow release binary into target/.
# Expects a Fallow checkout at fallow-src/ (a git worktree of the Fallow repo).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export CARGO_INCREMENTAL=0 CARGO_PROFILE_DEV_DEBUG=0 MBX_DISABLE=1
export CARGO_TARGET_DIR="$ROOT/target"
cd "$ROOT/fallow-src"
cargo build --release -p fallow-cli --bin fallow
