# nock-zkml

**A real STARK proof of a neural-network inference, generated and verified with [nockchain](https://github.com/nockchain/nockchain)'s own zkVM — off-chain, via a ~160-line Hoon fork and zero Rust changes.**

All four inferences of a 2-layer MLP computing XOR, proved and verified on an Apple M2 (16 GB):

| input x | output [y, dot] | prove | verify | STARK proof |
|---|---|---|---|---|
| (0,0) | [0 0] | 4.80 s | 258 ms | 86,776 B |
| (0,1) | [1 1] | 4.83 s | 253 ms | 85,792 B |
| (1,0) | [1 1] | 4.83 s | 270 ms | 85,536 B |
| (1,1) | [0 2] | 4.98 s | 253 ms | 86,864 B |

The actual proofs are checked in under [`proofs/`](proofs/) (~86 KB each). `y` is the classification, `dot` the pre-activation sum, both public outputs of the proved statement `Nock(subject, formula) = product`.

## What this is (and isn't)

Nockchain's consensus is secured by a zkVM: a STARK prover/verifier over Nock computations (Goldilocks field, tip5 hashing), normally locked to the mining puzzle. This project forks the two arms that hardwire the puzzle so the same prover/verifier accept an arbitrary `[subject formula]` pair, then compiles a tiny quantized MLP — 2-2-1, step activations, weights `[[1 1],[1 1]]`, thresholds 1/2, output `h1 AND NOT h2` = XOR — into the fragment of Nock the zkVM's tables actually support, and proves its inference end to end.

Scope-honesty:

- **experimental proof-of-concept**, not a product;
- **off-chain and self-verified** — the proof is checked by nockchain's own STARK verifier arm, but nothing is posted on chain;
- **tiny model** — a 2-2-1 XOR network, not MNIST-scale (see *the scaling wall* below).

## Reproduce

```sh
git clone https://github.com/Quitx5454/nock-zkml && cd nock-zkml
./run.sh
```

`run.sh` performs exactly these steps (requirements: `rustup`, `python3`, `git`, ~10 GB disk):

```sh
# 1. pinned upstream checkout (the patch base)
git clone nockchain @ ae8cb257f1414a154b048b5f6496e96a260db14e   # into ./nockchain/

# 2. the fork
git apply patches/zkml-fork.patch                # 6 Hoon files, ~160 lines

# 3. toolchain + kernel  (the hoonc kernel compile is ~15 min, one-time)
cargo build --release -p hoonc
target/release/hoonc --new --data-dir target/hoonc-data \
  --output roswell.jam hoon/apps/roswell/roswell.hoon hoon
mv roswell.jam assets/roswell.jam
cargo build --release -p roswell

# 4. generate the circuit (runs the invariant checker) and prove
( cd inputs && python3 ../codegen/nockml2.py 2 )
./nockchain/target/release/roswell compute --nock inputs/mlp-10.jam
# -> %zkml-product [1 1] ... %zkml-verified %.y, proof written to zkml-proof.jam
```

The patch is verified to `git apply --check` cleanly against commit `ae8cb25`.

## The key technical finding: the provable fragment of Nock

Three facts about the zkVM, established by code reading plus per-opcode bisection (full evidence in [REPORT.md](REPORT.md)):

1. **The zkVM interprets Nock opcodes 0–8 only** — 9/10/11 crash in the trace interpreter (`fock`). Compiled Hoon uses 9/10/11 pervasively, so *compiled Hoon cannot be proven*; provable computations must be generated raw Nock.
2. **Opcode 0 (axis ≠ 1) is only sound against the boot subject.** The memory table's multiset argument covers only the boot `[subject formula]` trees, in every table version. This rules out subject-threaded recursion — i.e. **no loops**.
3. **The decode-multiset invariant**: the memory table credits each formula noun per *tree position* (0/1 flag) while the compute table counts *actual decode events*. A proof only verifies when every formula cell noun is evaluated exactly as often as it occurs — violated by reused subformulas, by nouns shared between evaluated code and untaken branches, and by loops.

The sound fragment is therefore **loop-free, branching, straight-line arithmetic circuits with globally unique formula nouns** — which quantized NN inference fits naturally. `codegen/nockml2.py` generates the network in that form (a private subject slot per input read, per-site salted constants) and statically checks all three invariants before proving.

The mining puzzle satisfies these constraints by construction (64 distinct clauses, each evaluated once, no subject changes), which is why the boundary was invisible until something else was pushed through the prover. `codegen/nockml.py` is the counter-example kept for documentation: a freely-looping variant of the same MLP with genuine recursive add/mul — it **proves** (18.9 s, 113 KB) but is *correctly rejected* by the verifier's linking checks. The verifier rejecting dozens of honest-but-inexpressible traces during this work is also decent evidence it is not a rubber stamp.

## The fork

| file | change |
|---|---|
| `hoon/common/stark/prover.hoon` | new `++prove-nock` — `+prove` minus the `puzzle-nock` derivation; takes `[version s f]` directly |
| `hoon/common/stark/verifier.hoon` | `+verify-inner` gains `custom=(unit [s=* f=*])`; new `++verify-nock` arms. Existing call sites (mining/consensus) unchanged |
| `hoon/common/nock-prover.hoon`, `nock-verifier.hoon` | thin wrappers |
| `hoon/apps/roswell/roswell.hoon`, `lib.hoon` | the `%compute` cause becomes: interpret → prove → verify → save proof (also fixes a pre-existing arity bug in `compute:lib`) |

No Rust changes: the existing `roswell compute --nock <file.jam>` CLI drives everything. The Rust zkVM jets hook only inner math arms, so the fork collides with nothing. Soundness of the forked statement: the proof binds `[s f]` and the product through the Fiat–Shamir challenges and the verifier's linking checks (size/dyck/leaf fingerprints vs. table terminals) — the same binding mining relies on, minus the puzzle provenance.

## The scaling wall, and the path forward

Because the fragment is loop-free, everything must unroll into unique-noun circuit form. An MNIST-scale MLP (784-dim quantized dot products as increment/branch chains) would push trace heights into the millions of rows; table heights pad to powers of two and the FRI domain is 64× the max height, so a single-proof MNIST inference is likely hours+/many GB on a laptop, if it fits at all. The realistic route is **many small per-neuron/per-layer proofs plus recursive composition** — the same direction nockchain's own Logos / ai-pow-zk work ([PR #145](https://github.com/nockchain/nockchain/pull/145)) and [Plonky3-recursion](https://github.com/nockchain/Plonky3-recursion) are taking for proof-of-useful-work. The honest fix for *general* Nock is upstream: extending the memory table to cover derived subjects and decode counts.

## Repository layout

```
patches/zkml-fork.patch   the fork (against nockchain @ ae8cb25)
codegen/nockml2.py        disciplined circuit codegen + invariant checker + jam serializer
codegen/nockml.py         looping variant (documents the fragment boundary)
inputs/mlp-*.jam          [version subject formula] nouns fed to roswell compute
proofs/proof-mlp-*.jam    the four recorded STARK proofs (evidence)
run.sh                    one-command reproduction
REPORT.md                 full research log: verification of prior claims, bisections, root causes
```

## Credit & license

This experiment stands entirely on the [nockchain](https://github.com/nockchain/nockchain) project's zkVM — their STARK prover, verifier, interpreter, and toolchain do all the heavy lifting; this repo contributes a small patch and a code generator. `patches/zkml-fork.patch` modifies nockchain source code, which is dual-licensed **MIT OR Apache-2.0** by its authors, and the patch is offered under those same terms. Everything else here (codegen, scripts, docs) is [MIT](LICENSE). Not affiliated with or endorsed by the nockchain project.
