# zkML on Nock — Experimental PoC Report

**Goal**: generate a real STARK proof of an ML inference using Nockchain's own zkVM
prover (off-chain, self-verified). Status: see "Results" at the bottom.

## 1. Verification of prior research (against nockchain @ HEAD ae8cb25, 2026-07-22)

| Claim | Verdict |
|---|---|
| `+prove` in `hoon/common/stark/prover.hoon` proves arbitrary Nock via `fink:fock` | **Confirmed** — `prove` computes `(puzzle-nock header nonce pow-len)` then `(fink:fock [s f])` and feeds `generate-proof:prove-door`, which is fully general over `[s f]`. |
| Every entrypoint hard-wired to the mining puzzle | **Confirmed** — `prover-input` is `[version header nonce pow-len]`; roswell's causes all run over `puzzles-list`. No public API takes `[s f]`. |
| Verifier wired only into consensus | **Confirmed, and stronger**: `verify-inner` (verifier.hoon) *re-derives* `[s f]` from the `%puzzle` proof object via `puzzle-nock`, so the verifier must be forked too, not just the prover. |
| mnist-hoon computes MNIST MLP inference, no STARK | **Confirmed** (sigilante/mnist-hoon, last push 2024-05; lagoon/nn/onnx libs, zero proving code). |
| PR #145 Logos / ai-pow-zk + Plonky3-recursion = ML-as-PoUW frontier | **Confirmed** — PR #145 "ai-pow-puzzle: Logos proposal" open & active (updated 2026-07-22); nockchain/Plonky3-recursion active. Aimed at consensus, not dev tooling. |
| hoonc compiles Hoon→jam; Goldilocks field | **Confirmed** — `p = 2^64 − 2^32 + 1` (`belt`), default config `log-expand-factor=6, security-level=50`. |

### New findings the prior research missed

1. **The zkVM's Nock is a subset: opcodes 0–8 only.** `++interpret` in
   `hoon/common/ztd/eight.hoon` (fock) crashes (`!!`) on opcodes 9, 10 and 11.
   Compiled Hoon uses 9/10/11 pervasively (every arm pull is a 9), so **you cannot
   prove compiled Hoon** — including mnist-hoon — as-is. The provable computation
   must be hand-built raw Nock 0–8. This is the single biggest correction: the path
   "compile mnist-hoon with hoonc, feed to +prove" does not exist. Recursion/loops
   are still possible via opcode 2 (formula-in-subject trick).
2. **Jets are safe to fork around**: the Rust jets in `crates/zkvm-jetpack` hook
   inner math arms (field ops, NTT, tip5, FRI, `evaluate-deep`,
   `eval-composition-poly`, table builders) — *not* `+prove`/`+verify-inner`/
   `puzzle-nock`. Adding new outer arms doesn't collide with any jet.
3. **`roswell compute <file.jam>` already exists** on the Rust side (cues an
   arbitrary noun, pokes `%compute`), so the whole fork can live in Hoon; zero Rust
   changes. (The stock `%compute` handler was actually broken — it called
   `(fink:fock [s f] ~)`, an arity bug.)
4. `assets/roswell.jam` is not checked in; the kernel must be compiled locally with
   `hoonc` (built from `crates/hoonc`).

## 2. The fork (6 Hoon files, ~160 lines, no Rust changes)

| File | Change |
|---|---|
| `hoon/common/stark/prover.hoon` | New `++prove-nock` `\|= [version s=* f=*]` — identical to `+prove` minus `puzzle-nock`; pushes a zeroed `%puzzle` header/nonce, `len=0`. |
| `hoon/common/stark/verifier.hoon` | `+verify-inner` gains `custom=(unit [s=* f=*])`; when set, skips `puzzle-nock` re-derivation. New `++verify-nock` (door + top level). All existing call sites unchanged. |
| `hoon/common/nock-prover.hoon` | `++prove-nock` wrapper. |
| `hoon/common/nock-verifier.hoon` | `++verify-nock` wrapper. |
| `hoon/apps/roswell/{roswell,lib}.hoon` | `%compute` cause now: fink → `prove-nock` (%2 tables) → `verify-nock` → emit `zkml-proof.jam` + exit code. |

**Soundness note**: the proof binds `[s f]` and the product through
`augment-challenges` and the verifier's `linking-checks` (size/dyck/leaf
fingerprints of subject, formula, product vs. table terminals), so a forked
verifier given `[s f]` as arguments checks exactly the statement
"Nock(s, f) = prod" — same guarantees as mining, minus the puzzle provenance.

## 3. The ML computation (`codegen/nockml.py`)

A quantized MLP **2-2-1 with step activations computing XOR** — the canonical
"needs a hidden layer" network — expressed in pure Nock 0–8 with *genuine*
arithmetic (recursive add / mul-by-repeated-addition / ≥-comparison loops via
opcode 2), not boolean shortcuts:

- subject = `[x1 x2]`, weights/thresholds are constants in the formula
- `dot = 2·x1 + 2·x2` (real `MUL`/`ADD` loop formulas)
- `h1 = step(dot − 2)` (OR neuron), `h2 = step(dot − 4)` (AND neuron)
- `y = step(h1 − h2)` → XOR
- opcode 8 pins intermediate activations onto the subject (real dataflow)

Reference interpreter (same 0–8 subset, loobean-checked op 6) validates the truth
table; trace cost 102–354 Nock formula evaluations per inference — the same order
as the mining puzzle (`pow-len` 64). `[s f]` is serialized with a from-scratch
Python `jam` and fed to `roswell compute`.

### 3b. Discovery: v2 tables are puzzle-specialized (op0 soundness gap for general Nock)

First end-to-end run (v2 tables, the current mining version): proof generated in
**18.9 s (~113 KB)** but verification failed `decode multiset terminal comparison
check` / `Nock 0 multiset ... check`. Per-opcode bisection showed every case where
opcode 0 slots into a subject **other than the boot subject** fails (op8/op7/op2
with changed subjects), while identical programs that never slot into a derived
subject verify fine.

Root cause (code-level): in `hoon/common/v2/table/prover/memory.hoon` the op0
multiset entries all use a single `input` fingerprint computed from `s.return`
(the boot subject), whereas the compute table (`update-mset`) fingerprints each
row's actual subject. In `v0-v1/table/prover/memory.hoon` the fingerprint comes
from a per-row `input` column (`input-idx 14`). i.e. **the v2 rewrite specialized
the memory table to the mining puzzle** (where op0 only ever touches the boot
subject); v0/v1 tables remain fully general. For zkML use the proof version must
be %0/%1.

### 3c. Discovery: the decode-multiset invariant (why "safe" programs still failed)

Even boot-subject-only programs failed the `decode multiset` check. Bisection to a
minimal case (`[6 [5 [0 2] [0 2]] [0 3] [4 [0 3]]]` fails; the same with constant
branches passes) plus reading both tables' mega-extend code gives the law:

> the memory table credits each **tree position** of a formula noun with a 0/1
> flag (`?:((~(has by decodes.return) ...) 1 0)`), while the compute table counts
> **actual decode events**. A proof only verifies when, for every cell noun `n` in
> the formula tree: `#positions(n) x [n ever decoded] == #decode-events(n)`.

Violated by: a noun occurring both in evaluated code and in an untaken op6
branch; any reused subformula evaluated a different number of times than it
occurs; **loops** (same formula noun evaluated many times); even a constant
`[1 0]` colliding with the subject noun `[1 0]`. The mining puzzle — 64
structurally distinct clauses, each evaluated exactly once, no subject changes —
satisfies all of this by construction, which is why none of it was ever hit.

**The provable fragment of Nock (tables as shipped, all versions):**
1. op0 with axis != 1 only against the boot subject (no subject-threaded loops);
2. loop-free — every formula node evaluated at most once;
3. every formula-tree cell noun globally unique (or evaluated exactly once per
   occurrence), disjoint from untaken branches.

i.e. **straight-line branching arithmetic circuits** — which quantized NN
inference happily fits.

## 4. Results — WORKING END-TO-END

`nockml2.py` regenerates the XOR MLP under that discipline: private subject slot
per input read (right-nested list, axis `2^(j+2)-2`), constants derived from
per-site salted `[5 [1 s+1] [4 [1 s]]]` seeds (all nouns globally unique — a
static checker enforces the three invariants before proving). Network: 2-2-1,
step activations, weights [[1 1],[1 1]], thresholds 1/2, output = h1 AND NOT h2;
public output `[y dot]`.

All four inferences prove **and verify** with the v2 (current mining) tables on
an Apple M2 / 16 GB:

| x | product [y dot] | prove | verify | proof |
|---|---|---|---|---|
| (0,0) | [0 0] | 4.84 s | 256 ms | 86,776 B |
| (0,1) | [1 1] | 4.93 s | 258 ms | 85,792 B |
| (1,0) | [1 1] | 4.88 s | 250 ms | 85,534 B |
| (1,1) | [0 2] | 4.89 s | 258 ms | 86,860 B |

The freely-looping variant (`nockml.py`, subject-threaded recursion, genuine
add/mul loops) **proves** (18.9 s, 113 KB) but is *correctly rejected* by the
verifier's linking checks — the trace is outside the tables' provable fragment.
Those dozens of rejections of honest-but-inexpressible traces are also decent
evidence the verifier is not a rubber stamp.

## 5. Feasibility verdict

**YES — proven by construction**, with a fragment caveat:

- Proving an ML inference with Nockchain's own zkVM off-chain works today with a
  ~160-line Hoon fork and zero Rust changes. Cost for a tiny MLP: ~5 s / ~87 KB /
  laptop-class hardware. The pipeline (hoonc kernel ~15 min compile, one-time) is
  the main friction.
- The zkVM's *sound* fragment is much narrower than "arbitrary Nock": loop-free,
  boot-subject-only-op0, unique-noun circuits. Scaling to e.g. MNIST-size MLPs
  means unrolling everything into that form: dot products of 784-dim quantized
  vectors as increment/branch chains would blow up trace height (millions of
  rows); table heights pad to powers of 2 and FRI domain = 64x max height, so a
  real MNIST inference is likely hours+/many GB on a laptop, if it fits at all.
  A realistic path is many small proofs (per-neuron/per-layer) — which is
  exactly the recursive-composition direction the team's Logos/ai-pow-zk work
  (PR #145, Plonky3-recursion) is taking for proof-of-useful-work.
- mnist-hoon is *not* directly provable (compiled Hoon = opcodes 9/10/11).

## 6. Artifacts

- `patches/zkml-fork.patch` — the full nockchain fork (6 Hoon files, ~160 lines)
- `codegen/nockml2.py` — disciplined codegen + invariant checker + jam serializer
- `inputs/mlp-*.jam` — `[version subject formula]` inputs for `roswell compute --nock`
- `proofs/proof-mlp-*.jam` — the four recorded STARK proofs (~86 KB each)
- `codegen/nockml.py` — the looping variant (documents the fragment boundary)
- build: `cargo build --release -p hoonc`; `hoonc --new --data-dir <d>
  --output assets/roswell.jam hoon/apps/roswell/roswell.hoon hoon`;
  `cargo build --release -p roswell`; run: `roswell compute --nock mlp-10.jam`

## 7. Remaining steps / follow-ups

1. (nice-to-have) negative control: verify a proof against a *wrong* [s f]
   claim and watch it fail (needs a small extra cause in roswell).
2. Scale experiments: grow neurons/inputs until prove time or memory breaks;
   chart trace-height vs time (heights pad to powers of 2, so cost is stepwise).
3. Try v0 tables for the looping variant — v0's per-row `input` column suggests
   deeper generality was once intended; the silent v0 verify failure deserves a
   root-cause (breadcrumb run against `mlp-*` inputs works now).
4. Longer term: the honest fix for general Nock is upstream — extend the memory
   table to cover derived subjects & decode counts (what v0's design hints at),
   or wait for the Plonky3 recursion stack.
