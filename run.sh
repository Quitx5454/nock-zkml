#!/bin/bash
# nock-zkml: reproduce the STARK-proved XOR-MLP inferences end to end.
#
# What this does:
#   1. clone nockchain at the pinned commit into ./nockchain (gitignored)
#   2. apply patches/zkml-fork.patch (the ~160-line Hoon fork)
#   3. build hoonc, compile the roswell kernel (~15 min, one-time), build roswell
#   4. regenerate the circuit inputs and prove+verify all four XOR inferences
#
# Requirements: rustup (the repo pins its own nightly), python3, git, ~10 GB disk.
set -euo pipefail
cd "$(dirname "$0")"

PIN=ae8cb257f1414a154b048b5f6496e96a260db14e

# 1. pinned nockchain checkout
if [ ! -d nockchain ]; then
  mkdir nockchain && cd nockchain
  git init -q && git remote add origin https://github.com/nockchain/nockchain.git
  git fetch --depth 1 origin "$PIN"
  git checkout -q FETCH_HEAD
  cd ..
fi

# 2. apply the fork
cd nockchain
if git apply --check ../patches/zkml-fork.patch 2>/dev/null; then
  git apply ../patches/zkml-fork.patch
  echo "patch applied"
else
  echo "patch already applied (or does not apply) - continuing"
fi

# 3. build toolchain + kernel + runner
cargo build --release -p hoonc
if [ ! -f assets/roswell.jam ]; then
  echo ">>> compiling roswell kernel with hoonc (~15 min, one-time)"
  rm -rf target/hoonc-data
  target/release/hoonc --new --data-dir target/hoonc-data \
    --output roswell.jam hoon/apps/roswell/roswell.hoon hoon
  mkdir -p assets && mv roswell.jam assets/roswell.jam
fi
cargo build --release -p roswell
cd ..

# 4. regenerate inputs (also runs the table-invariant checker) and prove
( cd inputs && python3 ../codegen/nockml2.py 2 )
mkdir -p proofs
for c in 00 01 10 11; do
  echo "=== proving XOR MLP inference x=(${c:0:1},${c:1:1}) ==="
  ( cd nockchain && time ./target/release/roswell compute --nock "../inputs/mlp-$c.jam" )
  mv nockchain/zkml-proof.jam "proofs/proof-mlp-$c.jam"
  echo "STARK proof saved: proofs/proof-mlp-$c.jam"
done
echo "all four inferences proved and verified"
