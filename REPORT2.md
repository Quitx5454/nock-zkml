# zkML on Nock, round 2 — advice-witnessed circuits

**Result**: a re-architected Nock encoding (nockml3.py) that replaces the
"globally unique nouns + IF-tree arithmetic" discipline with
*nondeterministic advice witnessed in the boot subject* and an op6-free
constraint-checker formula. Cost per binarized MAC drops from **O(2^n)
per neuron** (old encoding, fan-in n) to **~10–14 memory rows, linear**.
Verified end-to-end on nockchain's own zkVM (fork @ ae8cb25, v2 tables)
up to 512-MAC nets and a full 784-input MNIST-width neuron per proof;
full MNIST-scale BNN (784→16→10) is reachable on a 16 GB laptop as ~17
chunked proofs (~1.8 h). The wall is a superlinear prover phase past
height 2^14, not RAM and not trace size.

All numbers below are measured on the same M2 / 16 GB, `roswell compute
--nock`, log-expand-factor 6, security-level 50.

---

## 1. Corrections to the fragment model (empirically established)

The old rule "every formula-tree cell noun globally unique" is
*sufficient but far from necessary*. The actual law (from
`v*/table/prover/memory.hoon` build/mega-extend + probes):

> For every cell noun n in the formula tree:
> `#positions(n) × [n ever decoded] == #decode-events(n)`.
> Positions are counted per occurrence; decode events per evaluation.

Consequently **sharing is legal wherever every occurrence is evaluated
exactly once — i.e. everywhere outside op6 branches.** Probes (all
prove AND verify, v2 tables):

| probe | shape | verdict |
|---|---|---|
| p1 | same read noun `[0 2]` at two evaluated positions | ✅ verifies |
| p2 | reads shared across two distinct EQ formulas | ✅ |
| p3 | *exact duplicate subformula*, both evaluated | ✅ |
| p4 | duplicate `[4 [0 2]]` INC-over-read | ✅ |
| p5 | formula constant `[1 0]` colliding with subject cell `(1 0)` | ✅ |
| p6 | subject cell equal to a read formula noun `[0 6]` | ✅ |

(The old report's "constant colliding with subject noun" failure was an
unequal-evaluation case, not the collision itself.)

Also: **op0 reads of the same axis any number of times are fine** (the
memory table's mult column carries per-axis counts), and **axes are belt
(field-element) values**, so subjects must be *balanced* trees, not deep
right-nested lists (a 15 000-slot list would need a 2^15002 axis).

## 2. Question F: do v0/v1 tables admit loops? — **No (tested, root-caused)**

Empirical matrix (same [s f], version byte swapped):

| program | v0 | v1 | v2 |
|---|---|---|---|
| disciplined loop-free MLP | ✅ verifies (5.7 s) | ✅ verifies | ✅ verifies |
| looping XOR (subject-threaded op2) | ❌ | ❌ | ❌ |
| op0-into-derived-subject alone (`[7 [[0 3] [0 2]] [0 2]]`) | ❌ | – | ❌ |

Failures are *loud and identical* across versions: loops →
`decode multiset terminal comparison check failed`; derived-subject op0
→ `Nock 0 multiset terminal comparison check failed` (both followed by
`failed input linking checks`).

Code root cause: `v0-v1/table/prover/memory.hoon ++build` is
**byte-identical** to v2's — `mult-mp = (~(gut by zeroes.return) -.in …)`
pulls op0 counts *for the boot subject only*, and the traversal
`(rna-bfta ~[[s.return %.y] [f.return %.n]])` never visits derived
subject trees. The per-row `input` column (input-idx 14) is real but
`++extend` fills every row with the constant `subj-pc1` (boot-subject
fingerprint). v0/v1 have the *plumbing* for per-row inputs and nothing
ever populates it. The earlier "silent v0 failure" is gone: with the
current fork the failure is explicit; the silence was the stock
`%compute` handler's arity bug, not the verifier.

**No loop escape hatch exists in any shipped table version. Unrolled /
advice-based circuits are the only path without upstream changes.**

## 3. Calibrated cost model (exact, validated on every run)

```
memory height  = pad2(#cells(subject) + #cells(formula) + 1)
compute height = pad2(#formula-node evaluations + 1)
prove time     ≈ 20 ms × memory height   (M2; linear up to 2^14)
verify time    ≈ 250–280 ms              (flat, all sizes)
peak RSS       ≈ 6.7 GB @2^14            (1.4 GB @2^9, 1.7 GB @2^11)
proof size     ≈ 87 KB @2^8 → 155 KB @2^11 → 625 KB @2^14
```

Calibration chains: 0.88 s @[32,16] · 2.57 s @[128,64] · 9.8 s
@[512,256] · 40.6 s @[2048,1024] · 341 s @[16384,8192]. The heights
list in the proof stream is raw row counts `[memory, compute]`. Untaken
op6 branches cost memory rows but no compute rows; products cost
neither.

**The wall is a superlinear prover phase, not RAM.** At height 2^17 the
prover ran >2 h (linear prediction: 44 min) at 100% CPU with RSS flat
at 1.65 GB and zero swap, and was killed by timeout (DNF). Between 2^11
and 2^14 scaling is clean 20–21 ms/row; somewhere past 2^14 a
superlinear phase dominates (candidates: giant-atom table assembly, the
64× FRI-domain NTT volume across ~100 columns; needs upstream
profiling). Measured per-row cost: 20.8 ms @2^14 → 25.3 ms @2^15
(+22% over linear) → >55 ms @2^17 (DNF in 2 h). Practical single-proof
envelope on M2/16 GB: **2^14 comfortable (≈6 min), 2^15 usable
(≈14 min), 2^16 risky, 2^17 out.**

## 4. The new encoding (nockml3.py)

```
subject = [ slots-tree   mirror-tree ]        (axes 2, 3)
formula = [ [5 LHS-tuple [0 3]]  output-reads ]   (one grand op5)
```

* Every intermediate value (accumulator partials, activation bits,
  range-check partials) is a **witness slot**; every reuse is a 1-cell
  boot read. Fan-out is free; op6 is eliminated entirely.
* The **mirror region** is both the RHS of the grand equality and
  *storage*: check ci's mirror leaf must equal check ci's expression
  value, and later expressions read that leaf by axis. Since op5 yields
  0/1, **bit-pinning is free** (a mirror leaf defined by an EQ check is
  a bit by construction).
* **Binary MAC** (weight ±1, input bit x): `acc' = acc + x̃` with two
  checks `EQ(acc',acc)` / `EQ(acc',INC(acc))` whose mirror targets are
  x/notx — **a −1 weight is just swapping the two targets**. ~14 rows.
* **k-grouping** (input layer): k consecutive terms per advice step,
  `EQ(acc', INC^i(acc)) == [v_g ≠ i]` for i=0..k with auditor-derived
  indicator leaves. k=3–4 optimal: **13.9 → 10.3 rows/MAC** (−21% at
  MNIST scale, measured 223 072 → 177 136 cells).
* **Threshold** h=[s≥t] over s∈[0..n]: witness z = s + 2^m − t bit by
  bit; q-chain with `A_i: EQ(q_i,q_{i-1})` (mirror = z_i, pinned free),
  `B_i: EQ(A_i, NOT EQ(q_i, q_{i-1}+2^i)) == 0` (forces the step),
  recomposition `EQ(q_m, INC^K(s)) == 0`. h = z_m. Cost ≈ 2^{m+1} + K +
  17m rows/neuron (unary increments are irreducible without upstream
  changes) — ~2.7 K rows at fan-in 784, amortized +2–3 rows/MAC.
* **Soundness/audit contract**: the formula is a deterministic public
  function G(net) (independent of the input x — verified:
  `f(x=01) == f(x=11)`). The verifier already holds [s f]; the audit is
  an O(|s|) scan: raw-x region == claimed input; const slots 0/1;
  auditor mirror leaves == canonical indicator values (k=1: pure bit
  copies/flips of x; k=3: k-bit popcounts — 99% of mirror leaves are
  auditor-checkable, 17 318/17 528 for MNIST-16). Advice leaves are
  arbitrary; the circuit pins them. Tampering any advice slot flips the
  public valid-flag to 1 (tested). Product = [valid-flag outputs…].

## 5. Before / after (same machine, same fork, v2 tables)

| circuit | encoding | heights | prove | verify | proof | RSS |
|---|---|---|---|---|---|---|
| XOR MLP 2-2-1 | old (nockml2) | [256,128] | 4.9 s | 256 ms | 86.8 KB | – |
| XOR MLP 2-2-1 | **new** | [512,256] | 9.7 s | 256 ms | 102.7 KB | 1.4 GB |
| 16→4 (64 MAC) | new | [2048,2048] | 39.9 s | 253 ms | 154.6 KB | 1.7 GB |
| 64→8 (512 MAC) | new | [16384,8192] | 341 s | 276 ms | 624.7 KB | 6.7 GB |
| 784→1, one MNIST-width neuron | new | [16384,8192] | 397 s | 267 ms | 626.6 KB | 7.0 GB |
| 64→16 (1024 MAC) | new | [32768,16384] | 829 s | 319 ms | 1.16 MB | 7.2 GB |
| 256→16→10 (4256 MAC) | new | [131072,65536] | **DNF >2 h** (superlinear phase; killed) | – | – | 1.65 GB flat |
| 64→8 alone (re-run) | new | [16384,8192] | 337 s | 265 ms | 626.5 KB | 7.0 GB |
| 64→8 **+ 4×XOR packed** | new | [16384,8192] | 353 s (+4.6%) | 263 ms | 625.9 KB (same) | 7.7 GB |

Honest reading: at XOR scale the new encoding *loses* 2× (advice +
threshold machinery has fixed overhead). The point is asymptotics — the
old encoding duplicates the accumulator subtree in both op6 branches,
so an n-input neuron costs ~17·2^n cells:

| neuron fan-in | old encoding | new encoding |
|---|---|---|
| 4 | ~260 cells | ~72 |
| 8 | ~4 340 | ~144 |
| 16 | ~1 114 100 (≈2^21 rows, ~6 h + >64 GB) | ~288 |
| 784 | ~10^238 (impossible) | ~8 200 |

The old encoding cannot express any real neuron; the new one does 512
MACs in 341 s. Unique-noun constant overhead (lever D): the old XOR
spends 14 salted K-seeds ≈ 60% of formula cells; the new encoding has
two const slots total and shares them everywhere.

## 6. Lever-by-lever answers

* **A (BNN/TNN)** — yes, and it is the right operating point.
  Multiplication by ±1 collapses to *choosing which mirror target
  pins the step* (zero marginal cells); ternary 0-weights are simply
  skipped (pruning is free). Multi-bit activations cost O(2^b)
  rows/MAC downstream (bit-decomposed conditional INC^{2^i} chains) —
  1-bit activations are ~10× cheaper than 4-bit. Weight sharing:
  indicator *pattern* slots (2^k per group position) can be shared
  across all neurons — worth another ~5–10% on wide layers (designed,
  not implemented).
* **B (multiplication)** — old codegen had none (binary weights via
  branching); the looping variant's MUL-by-repeated-ADD is O(a·b)
  rows *and* unsound under the tables. New: constant ±1 free; small
  integer weight w = INC^w chain, O(w) rows/MAC; general runtime×
  runtime multiplication has no sub-O(value) encoding on this ISA
  (increment-only arithmetic) — stay binarized/ternary.
* **C (comparisons/activations)** — step/sign are the same threshold
  primitive; the z-bit-decomposition above is the cheapest general
  form found (Θ(range) unary, unavoidable: representing the top bit
  of a sum costs 2^m increments somewhere). ReLU forces multi-bit
  downstream MACs — avoid. For tiny ranges an EQ-chain (O(t) reads
  vs t constants) can beat decomposition; nockml3 uses decomposition
  uniformly.
* **D (unique-noun overhead)** — measured ~60% of old formula cells
  (14 K-seeds × (5+v) cells). New scheme eliminates the category:
  distinct read axes make interior nouns unique automatically, and
  shared constants are legal (probes p1–p6). Zero salting anywhere.
* **E (packing)** — heights pad to 2^k, so the headroom under the
  boundary is free. Measured: 64→8 sits at 9 339/16 384 memory rows
  (43% waste); packing 4 extra XOR inferences into the same proof
  keeps heights [16384, 8192]: 337 s → 353 s (+4.6%), proof size
  unchanged (626.5 → 625.9 KB), all 12 outputs correct. `build_multi`
  packs arbitrary nets; const slots shared. Rule of thumb: batch
  inferences until the next power of two — capacity under the boundary
  is nearly free.
* **F (v0/v1)** — dead end, see §2. Answered empirically.

## 7. What transfers from the zkML literature (ruthless edition)

Techniques that operate at the arithmetization layer **do not
transfer** to a fixed general-purpose VM AIR, period:

| technique | examples | transfers? |
|---|---|---|
| Lookup arguments for nonlinearities | EZKL (halo2), Lasso/logup | ❌ needs custom gates/AIR. Closest legal analogue: auditor-checked indicator slots (implemented) — a "poor man's lookup" via public subject data. |
| GKR/sumcheck matmul & conv | zkCNN, DeepProve-1, Modulus Remainder, Thaler '13 | ❌ interactive protocols, not VM traces. This is nockchain's own upstream lane (Logos / ai-pow PR #145, plonky3-recursion). |
| Custom AIR for NN ops | plonky2/3 zkml circuits | ❌ by definition (out of scope). |
| Quantization / binarization | XNOR-Net, BNN/TNN lines | ✅ network-side; ±1 weights are free here (see A). |
| Nondeterministic advice / untrusted hints | standard in RISC0/Jolt/SP1 witness design | ✅ **the big transfer** — implemented as subject-witnessing; turned exponential into linear. |
| Batching to amortize fixed costs | universal | ✅ as packing-to-boundary (E). |
| Recursive composition | Nova/plonky3-recursion | ❌ in-VM (verifier needs opcodes 9–11, hashes, ~10^9 rows); ✅ as *chaining by public I/O*: per-layer proofs where proof i's public product (h bits) is proof i+1's audited input region. This is the scaling mechanism that works today. |

## 8. MNIST verdict

A binarized 784→16→10 MLP is **12 704 MACs ≈ 177 K memory rows =
heights [2^18, 2^18]**. A single proof is **out of reach** on this
machine — not because of trace size in principle but because the
prover goes superlinear past 2^14 (2^17 alone DNF in 2 h).

It **is** reachable chunked, chained by public I/O (audit: h-bits of
proof i == audited input region of proof i+1):

* one full-width neuron per proof: `784→[1]` = 11 411 cells = heights
  [16384, 8192] — measured 397 s / 626.6 KB / 7.0 GB per proof. Layer 1 = 16 such
  proofs; layer 2 (16→10, 160 MACs ≈ 2^13) one more.
* **MNIST-BNN ≈ 17 proofs ≈ 1.6–1.8 h total on an M2/16 GB, RAM-safe
  (≈6.7 GB peak per proof).** Proof material ~10 MB; consumer cost
  ~260 ms verify + O(|s|) audit scan per chunk.

So: MNIST-scale is *reachable today* in chunked form with the advice
encoding — an operating point that simply does not exist for the old
encoding at any cost. Single-proof MNIST needs the upstream prover
fixes (§10.1–4).

## 9. Ranked optimizations (estimated effect, effort)

1. **Advice-witnessed op6-free constraint encoding** — implemented.
   Exponential→linear (fan-in 16: 1.1 M→288 cells); the enabling change
   for everything. (~350 lines Python, no fork changes.)
2. **BNN weights-as-mirror-data** — implemented, folded into 1. ±1
   weights cost zero marginal rows vs +w rows for integer weights.
3. **k=3/4 input grouping with auditor indicators** — implemented.
   −21% memory rows at MNIST scale (223 K→177 K); audit becomes k-bit
   popcounts instead of bit copies.
4. **Packing to the padding boundary** — implemented (`build_multi`).
   0–100% free capacity depending on where a circuit lands (43% for
   64→8); batch inferences to fill.
5. **Per-layer / per-neuron-group proof chaining** — designed; ~1 day.
   Removes the 16 GB wall; required for MNIST today.
6. **Pattern-shared indicator slots** — designed; ~½ day. Another
   ~5–10% on layers with ≥32 neurons.
7. **Balanced-subject layout** — implemented (required for correctness
   beyond ~60 slots; axes are field elements).

## 10. Upstream asks (in order of value)

1. **Populate v0/v1's per-row `input` column with real per-subject
   fingerprints** and traverse derived-subject trees in the memory
   build (the column layout already exists). Unlocks op7/op8 dataflow:
   most advice slots and pins become plain subject pushes — I estimate
   ~3–5× fewer rows/MAC, and removes the audit surface entirely.
2. **Per-evaluation decode credits** (count = positions × evaluations)
   in the decode multiset. Together with (1) this makes loops sound:
   MNIST in one small proof with subject-threaded recursion.
3. **A belt-add opcode/constraint** (unary INC is the reason thresholds
   cost Θ(range)). This is an AIR change; even add-by-constant-2^i as a
   single row would cut thresholds ~10×.
4. **Profile and fix the superlinear prover phase past height 2^14**
   (2^17 DNF in 2 h, CPU-bound, RSS-flat — table assembly of giant
   atoms and 64×-domain NTT volume are the candidates), and expose a
   configurable log-expand-factor at the prove-nock API.
5. **Official `prove-nock`/`verify-nock` [s f] entrypoints** (the ~160-
   line fork, upstreamed) + keep `%compute`'s arity fixed.

## 11. Artifacts

* `codegen/nockml3.py` — advice-witnessed codegen: `xor` | `stats` |
  `net N sizes…` | `pack`; exact R2 checker; heights/RSS/timing runner.
* `inputs/nn3-*.jam`, `proofs/…` — verified circuits from the table.
* probes p1–p6, v0/v1 matrix jams (`*-v0.jam`), calibration chains.
