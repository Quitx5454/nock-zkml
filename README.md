# nock-zkml

**STARK-proved neural-network inference on [nockchain](https://github.com/nockchain/nockchain)'s own zkVM — off-chain, via a ~160-line Hoon fork and zero Rust changes.**

**Round 2** replaces round 1's circuit encoding with *advice-witnessed constraint circuits*: the per-MAC cost drops from exponential in fan-in to **~10–14 trace rows, linear**, verified end-to-end up to a full 784-input MNIST-width binarized neuron in a single proof. Full research logs: [REPORT2.md](REPORT2.md) (round 2) and [REPORT.md](REPORT.md) (round 1).

**Round 3 — full MNIST, chunked & chained.** An actual trained binarized 784-16-10 MLP (**85.56 % honest test accuracy**) classifying an actual MNIST digit, proved as **17 STARK proofs chained by public I/O**: 16 layer-1 proofs (one 784→1 neuron each) + 1 layer-2 proof (16→10 accumulators). All 17 verify with public valid-flag 0; the chain check confirms layer-1's 16 activation bits equal layer-2's audited input region and the on-chain argmax equals the plaintext prediction (class 7); a single-advice-slot tamper flips the valid-flag to 1. **102 min total prover compute, ~9.9 MB proof material.** Full artifacts, table, and reproduce steps: [mnist/](mnist/) — [mnist/RESULTS.md](mnist/RESULTS.md).

**For the nockchain zkVM teams:** [FINDINGS.md](FINDINGS.md) collects the prover/verifier observations from this experiment — a superlinear prover phase past trace height 2^14, the unpopulated v0/v1 per-row input column, and the exact provable-fragment boundary — written up as data points, not change requests.

All measured on an Apple M2 / 16 GB, v2 (current mining) tables, `log-expand-factor 6`, `security-level 50`:

| circuit (binarized, ±1 weights) | trace heights [mem, compute] | prove | verify | proof | peak RSS |
|---|---|---|---|---|---|
| XOR MLP 2-2-1 — round-1 encoding | [256, 128] | 4.9 s | 256 ms | 86.8 KB | – |
| XOR MLP 2-2-1 — round-2 encoding | [512, 256] | 9.7 s | 256 ms | 102.7 KB | 1.4 GB |
| 16→4 (64 MACs) | [2048, 2048] | 39.9 s | 253 ms | 154.6 KB | 1.7 GB |
| 64→8 (512 MACs) | [16384, 8192] | 341 s | 276 ms | 624.7 KB | 6.7 GB |
| **784→1 — one MNIST-width neuron** | [16384, 8192] | **397 s** | 267 ms | 626.6 KB | 7.0 GB |
| 64→16 (1024 MACs) | [32768, 16384] | 829 s | 319 ms | 1.16 MB | 7.2 GB |
| 64→8 **+ 4 packed XOR inferences** | [16384, 8192] | 353 s (+4.6%) | 263 ms | 625.9 KB (unchanged) | 7.7 GB |
| 256→16→10 (4256 MACs) | [131072, 65536] | **DNF > 2 h** (see below) | – | – | 1.65 GB flat |

Yes, the round-2 XOR is *slower* than round 1's: the advice machinery has fixed overhead that dominates at toy scale. The point is the asymptotics — round 1's encoding could not express any real neuron at all (analytic cost, fan-in *n* ⇒ ~17·2ⁿ cells: fan-in 16 ≈ 1.1 M cells; fan-in 784 ≈ 10²³⁸), round 2 does 784 MACs in one [16384]-row proof.

## What this is (and isn't)

Nockchain's consensus is secured by a zkVM: a STARK prover/verifier over Nock computations (Goldilocks field, tip5 hashing), normally locked to the mining puzzle. This project forks the two arms that hardwire the puzzle so the same prover/verifier accept an arbitrary `[subject formula]` pair, then compiles binarized neural-network inference into the fragment of Nock the zkVM's tables actually support.

Scope-honesty:

- **experimental proof-of-concept**, not a product;
- **off-chain and self-verified** — the proof is checked by nockchain's own STARK verifier arm, but nothing is posted on chain;
- **verifiable inference, not private inference** — the subject (inputs, weights-as-indicator-data, witnesses) and formula are public inputs to the verifier. Nothing here hides the model or the data;
- **MNIST-scale is reachable only chunked** — one full-width neuron per proof works today (~397 s each ⇒ a 784→16→10 BNN ≈ 17 proofs ≈ 1.8 h); a single-proof MNIST needs upstream prover fixes (see REPORT2 §10).

## Round 2: the corrected fragment law

Round 1 established the provable fragment empirically and derived the discipline "every formula cell noun globally unique". Round 2 shows that rule is **sufficient but over-conservative**. The actual law enforced by the tables (all versions) is per-*position* decode counting:

> For every cell noun *n* in the formula tree:
> `#positions(n) × [n ever decoded] == #decode-events(n)`.

So **sharing is legal wherever every occurrence is evaluated exactly once — i.e. everywhere outside `op6` branches**. Six probe programs back this (all prove *and* verify; jams in [`probes/`](probes/)): duplicate reads, reads shared across formulas, exact duplicate subformulas, duplicate `INC`-chains, and even subject/formula noun collisions (round 1's collision failure was an unequal-evaluation case, not the collision itself). Two more facts that matter at scale: `op0` may read the same axis any number of times (the memory table carries per-axis counts), and axes are field elements, so subjects must be *balanced* trees, not deep right-nested lists.

## Round 2: advice-witnessed circuits (`codegen/nockml3.py`)

Instead of *computing* the network in the formula — where every reuse of a computed value must duplicate its subtree, which is what made round-1 costs exponential — every intermediate value (accumulator partials, activation bits, range-check partials) is a **witness in the boot subject**, and the formula is a flat constraint checker evaluated by **one grand `op5`**, with no `op6` anywhere:

```
subject = [ slots-tree   mirror-tree ]           (axes 2, 3)
formula = [ [5 LHS-tuple [0 3]]  output-reads ]
```

The LHS is a balanced cons tree of O(1)-cost check expressions (`op0` reads, `op4` increment chains, `op5` equalities); `[0 3]` reads a *mirror* region of the subject shaped exactly like it, holding the value each check must produce. A mirror leaf is also *storage*: later checks read it by axis, and since `op5` yields 0/1, advice defined by an equality check is a **bit by construction** — bit range checks are free. A binary MAC is two checks whose mirror targets are `x`/`¬x`; **a −1 weight is just swapping the two targets**. Step thresholds are proven by witnessing the bits of `z = s + 2^m − t` with a forced recomposition chain. The formula is a deterministic public function of the network alone (verified: identical across inputs); inputs, weights and 99% of mirror leaves are auditor-checkable by an O(|subject|) scan, and tampering with any witness flips the public valid-flag (tested). Details and soundness argument: REPORT2 §4.

## Round 2: measured cost model, and where the wall actually is

```
memory height  = pad2(#cells(subject) + #cells(formula) + 1)
compute height = pad2(#formula evaluations + 1)
prove time     ≈ 20 ms × memory height     (linear up to 2^14)
verify time    ≈ 250–320 ms                (flat)
```

The model is exact on every run in the table above. The surprise: **the wall is a superlinear prover phase, not RAM and not trace size.** Measured per-row cost: 20.8 ms @2^14 → 25.3 ms @2^15 (+22 % over linear) → DNF in 2 h @2^17, CPU-bound with RSS flat at 1.65 GB and zero swap. Practical single-proof envelope on this machine: 2^14 comfortable, 2^15 usable, 2^17 out. Because heights pad to powers of two, capacity under the boundary is nearly free — packing 4 extra XOR inferences into the 64→8 proof left heights and proof size unchanged (+4.6 % prove time).

## Round 2: the v0/v1 loop question — answered, No

Round 1 left open whether the older v0/v1 tables (whose memory table has a per-row `input` column) support derived subjects, i.e. loops. Tested: a loop-free MLP verifies under v0/v1/v2 alike; the looping variant and an isolated derived-subject `op0` fail **identically** under all three versions (`Nock 0 multiset` / `decode multiset terminal comparison check failed`). Root cause in code: v0/v1's `++build` is byte-identical to v2's — the op0 multiset is keyed to the boot subject only, and `++extend` fills the per-row `input` column of every row with the same boot-subject fingerprint. The plumbing for generality exists and is never fed. Matrix jams in [`probes/`](probes/); analysis in REPORT2 §2.

## Reproduce

```sh
git clone https://github.com/Quitx5454/nock-zkml && cd nock-zkml
./run.sh        # round-1 pipeline: pinned checkout, patch, build, prove XOR
```

`run.sh` sets up the pinned nockchain checkout (`ae8cb25`), applies `patches/zkml-fork.patch` (~160 lines of Hoon, no Rust changes; applies cleanly with `git apply --check`), builds `hoonc` + the roswell kernel (~15 min one-time) and `roswell`. Round 2 then runs through the same binary:

```sh
cd inputs
python3 ../codegen/nockml3.py xor            # 4 XOR proofs, round-2 encoding
python3 ../codegen/nockml3.py net 64 8       # random ±1-weight 64->8 net
python3 ../codegen/nockml3.py net 784 1      # one MNIST-width neuron (~7 min)
python3 ../codegen/nockml3.py pack           # the packing demo
python3 ../codegen/nockml3.py stats          # predicted heights, no proving
# or feed any checked-in circuit directly:
../nockchain/target/release/roswell compute --nock nn3-784-1.jam
```

`nockml3.py` builds each circuit, runs an exact static checker for the table invariants (the per-position decode law), proves, verifies, and reports heights/timings/RSS. Set `ROSWELL=/path/to/roswell` if your binary lives elsewhere.

## Round 1 (kept for the record)

Round 1 proved the pipeline itself: all four inferences of a 2-2-1 step-activation MLP computing XOR, generated by `codegen/nockml2.py` under the conservative unique-noun discipline:

| input x | output [y, dot] | prove | verify | STARK proof |
|---|---|---|---|---|
| (0,0) | [0 0] | 4.80 s | 258 ms | 86,776 B |
| (0,1) | [1 1] | 4.83 s | 253 ms | 85,792 B |
| (1,0) | [1 1] | 4.83 s | 270 ms | 85,536 B |
| (1,1) | [0 2] | 4.98 s | 253 ms | 86,864 B |

Its three findings stand (with round-2 refinements in parentheses):

1. **The zkVM interprets Nock opcodes 0–8 only** — 9/10/11 crash in the trace interpreter (`fock`), so compiled Hoon cannot be proven; provable computations must be generated raw Nock.
2. **Opcode 0 (axis ≠ 1) is only sound against the boot subject** — no subject-threaded recursion, no loops. (Round 2: confirmed for v0/v1 as well, root-caused.)
3. **The decode-multiset invariant** rules out data-dependent re-evaluation. (Round 2: sharpened to the per-position law above — equal-count sharing is legal.)

`codegen/nockml.py` remains the documented counter-example: a freely-looping variant that **proves** (18.9 s, 113 KB) but is *correctly rejected* by the verifier's linking checks. The verifier rejecting dozens of honest-but-inexpressible traces across both rounds is decent evidence it is not a rubber stamp.

## The fork

| file | change |
|---|---|
| `hoon/common/stark/prover.hoon` | new `++prove-nock` — `+prove` minus the `puzzle-nock` derivation; takes `[version s f]` directly |
| `hoon/common/stark/verifier.hoon` | `+verify-inner` gains `custom=(unit [s=* f=*])`; new `++verify-nock` arms. Existing call sites (mining/consensus) unchanged |
| `hoon/common/nock-prover.hoon`, `nock-verifier.hoon` | thin wrappers |
| `hoon/apps/roswell/roswell.hoon`, `lib.hoon` | the `%compute` cause becomes: interpret → prove → verify → save proof (also fixes a pre-existing arity bug in `compute:lib`) |

No Rust changes: the existing `roswell compute --nock <file.jam>` CLI drives everything. The Rust zkVM jets hook only inner math arms, so the fork collides with nothing. Soundness of the forked statement: the proof binds `[s f]` and the product through the Fiat–Shamir challenges and the verifier's linking checks (size/dyck/leaf fingerprints vs. table terminals) — the same binding mining relies on, minus the puzzle provenance.

## Repository layout

```
patches/zkml-fork.patch     the fork (against nockchain @ ae8cb25)
codegen/nockml3.py          round 2: advice-witnessed codegen + exact invariant checker + runner
codegen/nockml2.py          round 1: unique-noun codegen + invariant checker
codegen/nockml.py           looping variant (documents the fragment boundary)
inputs/nn3-*.jam            round-2 circuits ([version subject formula] nouns)
inputs/pack-*.jam           the packing demo pair
inputs/mlp-*.jam            round-1 XOR circuits
probes/p1..p6.jam           the sharing-law probes
probes/*-v0.jam, *-v1.jam   the v0/v1 loop-question matrix
proofs/                     recorded STARK proofs (round 1 XOR ×4; round 2:
                            xor-11, 64→16, 784→1)
run.sh                      one-command round-1 reproduction
REPORT.md / REPORT2.md      full research logs
```

## Credit & license

This experiment stands entirely on the [nockchain](https://github.com/nockchain/nockchain) project's zkVM — their STARK prover, verifier, interpreter, and toolchain do all the heavy lifting; this repo contributes a small patch and a code generator. `patches/zkml-fork.patch` modifies nockchain source code, which is dual-licensed **MIT OR Apache-2.0** by its authors, and the patch is offered under those same terms. Everything else here (codegen, scripts, docs) is [MIT](LICENSE). Not affiliated with or endorsed by the nockchain project.
