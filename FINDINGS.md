# Findings from forking the nockchain zkVM prover/verifier

These are measurements and observations collected while forking nockchain's
mining STARK prover/verifier into a general `[subject formula]` prove/verify
entrypoint, then using it to compile and prove binarized neural-network
inference. Everything here is off-chain and self-verified against nockchain's
own verifier arm; the fork is a ~160-line Hoon-only patch against pinned commit
`ae8cb25` (v2 tables), and all figures were measured on an Apple M2 / 16 GB with
`roswell compute --nock`, `log-expand-factor 6`, `security-level 50`.

The notes below are offered as data points for the teams working on the zkVM
(prover performance, verifier efficiency, recursion) — not as change requests.
They are the by-product of an external experiment, and the decisions about what,
if anything, is worth acting on are entirely yours. Full detail and reproduce
steps live in [REPORT2.md](REPORT2.md) (round 2) and
[mnist/RESULTS.md](mnist/RESULTS.md) (round 3).

---

## Finding 1 — a superlinear prover phase sets in past trace height 2^14

Between heights 2^11 and 2^14 the prover scales cleanly at ~20–21 ms per memory
row. Past 2^14 the per-row cost starts climbing, and by 2^17 the run does not
finish:

| trace height | measured per-row cost | note |
|---|---|---|
| 2^14 | 20.8 ms/row | clean, matches the linear model |
| 2^15 | 25.3 ms/row | +22% over the linear extrapolation |
| 2^17 | >55 ms/row | DNF — killed after >2 h (linear prediction was ~44 min) |

The reason this looks like it lives inside the prover rather than in memory or
trace handling: at 2^17 the process was **CPU-bound at 100%, with RSS flat at
~1.65 GB and zero swap** for the full two hours before it was timed out. It is
not running out of memory and it is not thrashing on trace size — the time is
being spent in computation.

The reports name two candidates for where that time goes, without having
profiled it: **giant-atom table assembly**, and the **64× FRI-domain NTT volume
across the ~100 columns**. Both are guesses from reading the table code, not
measurements. This seemed like the single most useful thing to flag, and a
plausible candidate for profiling if single-proof capacity past 2^14 is of
interest. Practical single-proof envelope observed on this machine: 2^14
comfortable (~6 min), 2^15 usable (~14 min), 2^16 risky, 2^17 out. Detail in
[REPORT2.md](REPORT2.md) §3.

## Finding 2 — the v0/v1 per-row input column appears to be unpopulated plumbing

The v0/v1 memory tables carry a per-row `input` column (input-idx 14) that v2
does not, which reads as intent to fingerprint each row's actual subject rather
than only the boot subject. In the shipped code it is never fed a per-subject
value. Precisely, at commit `ae8cb25`:

- `v0-v1/table/prover/memory.hoon ++build` is **byte-identical** to v2's;
- the memory table's op0 multiset is keyed to the **boot subject only**
  (`mult-mp` pulls op0 counts for `s.return`), and the build traversal never
  visits derived-subject trees;
- `++extend` fills the per-row `input` column of **every** row with the same
  constant boot-subject fingerprint (`subj-pc1`).

So the column layout for per-subject generality exists in v0/v1, and nothing
ever populates it with anything but the boot-subject constant. In practice this
is what blocks derived subjects — and therefore subject-threaded loops — under
every shipped table version, not only v2.

Tested empirically (same `[s f]`, version byte swapped): a loop-free MLP
verifies under v0, v1 and v2 alike; a looping variant (subject-threaded op2) and
an isolated derived-subject op0 (`[7 [[0 3] [0 2]] [0 2]]`) fail **identically**
under all three versions — loops give `decode multiset terminal comparison check
failed`, derived-subject op0 gives `Nock 0 multiset terminal comparison check
failed`, both followed by `failed input linking checks`. The probe jams are in
[`probes/`](probes/) (`*-v0.jam`, `*-v1.jam`); analysis in
[REPORT2.md](REPORT2.md) §2.

## Finding 3 — the boundary of what the shipped tables soundly accept

The tables (all versions) enforce a per-position decode-counting law. For every
cell noun *n* in the formula tree:

> `#positions(n) × [n ever decoded] == #decode-events(n)`

— positions counted per occurrence, decode events per evaluation. The practical
consequences that define the provable fragment:

- **Sharing is legal wherever every occurrence is evaluated exactly once —
  i.e. everywhere outside `op6` branches.** A noun that appears in both an
  evaluated position and an untaken `op6` branch, or is re-evaluated a different
  number of times than it occurs (including loops), violates the law.
- **Opcodes 0–8 only.** Opcodes 9/10/11 crash the trace interpreter (`fock`),
  and compiled Hoon uses 9/10/11 pervasively, so compiled Hoon is not provable
  as-is; provable computations must be raw Nock 0–8.
- **`op0` with axis ≠ 1 is sound only against the boot subject** (Finding 2) —
  no subject-threaded recursion.

Six probe programs (all **prove and verify** under v2) back the sharing law:
duplicate reads at two evaluated positions (p1), reads shared across two EQ
formulas (p2), an exact duplicate subformula both evaluated (p3), a duplicate
`INC`-over-read chain (p4), a formula constant `[1 0]` colliding with a subject
cell (p5), and a subject cell equal to a read formula noun `[0 6]` (p6). Jams in
[`probes/`](probes/); the derivation is in [REPORT2.md](REPORT2.md) §1. This is
just a written-down description of the actual acceptance boundary — potentially
useful to anyone reasoning about what the tables do and don't admit. The mining
puzzle (64 structurally distinct clauses, each evaluated once, no subject
changes) sits well inside it by construction, which is presumably why none of
these edges are exercised in normal operation.

## The fork itself, as a reference

The patch (`patches/zkml-fork.patch`, ~160 lines of Hoon across 6 files, no Rust
changes) adds `++prove-nock` / `++verify-nock` arms that take a `[subject
formula]` pair directly and bypass `puzzle-nock`. `+verify-inner` gains an
optional `custom=(unit [s f])` so the verifier can be given `[s f]` as arguments
instead of re-deriving them from a `%puzzle` object; **all existing
mining/consensus call sites are untouched.** It is driven by the stock `roswell
compute --nock <file.jam>` CLI, and because the Rust zkVM jets hook only inner
math arms (field ops, NTT, tip5, FRI, table builders) it collides with none of
them.

Offered as nothing more than a working reference should a `[subject formula]`
prove/verify entrypoint ever be wanted upstream. On soundness of the forked
statement: the proof binds `[s f]` and the product through the Fiat–Shamir
challenges and the verifier's linking checks (size/dyck/leaf fingerprints of
subject, formula and product against the table terminals), so a forked verifier
handed `[s f]` checks exactly `Nock(s, f) = prod` — the same binding mining
relies on, minus the puzzle provenance. Detail in [REPORT.md](REPORT.md) §2 and
[REPORT2.md](REPORT2.md).

## What I did *not* establish (open questions)

To keep the above honest about its limits:

- **The superlinear phase is unprofiled.** The two candidates in Finding 1 are
  read off the table code, not confirmed with a profiler; I did not isolate
  which stage the time is in.
- **Whether populating the v0/v1 input column would actually make derived
  subjects sound is untested.** I could confirm the column is fed only the
  boot-subject constant (the plumbing is dead), not that filling it with real
  per-subject fingerprints — plus traversing derived-subject trees in the memory
  build — would produce a sound proof. That is a hypothesis, not a result.
- **No on-chain verification was attempted.** Everything here is off-chain and
  self-verified against the forked verifier arm; nothing was posted to a chain.
- Scope, consistent with the [README](README.md): off-chain, self-verified,
  verifiable (not private) inference, and MNIST reached only in chunked form.

## Context

These line up with the stated zkVM priorities around prover performance and
recursion. The round-3 result is one concrete data point on the recursion side:
a trained binarized 784-16-10 MLP (**85.56% honest test accuracy**) classifying
an actual MNIST digit, proved as **17 STARK proofs chained by public I/O** (16
layer-1 neuron proofs + 1 layer-2 proof), **102.4 min total prover compute,
~9.70 MB proof material**, chain verified end-to-end and a single-slot tamper
correctly flipping the public valid-flag. In other words, chunk-and-chain-by-
public-I/O works today as a stand-in for in-VM recursion — which needs opcodes
9–11 the tables don't interpret. Full table and reproduce steps:
[mnist/RESULTS.md](mnist/RESULTS.md).
