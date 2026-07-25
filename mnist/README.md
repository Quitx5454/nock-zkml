# MNIST BNN, chunked & chained on nockchain's zkVM

An actual trained binarized 784-16-10 MLP classifying an actual MNIST digit,
proved on nockchain's own zkVM (fork @ ae8cb25, v2 tables, `roswell compute
--nock`) as **17 STARK proofs chained by public I/O** — the operating point
[REPORT2.md §8](../REPORT2.md) predicted. Machine: Apple M2 / 16 GB.

See [`RESULTS.md`](RESULTS.md) for the measured table, accuracy, chain-check
and negative-control outputs.

## What was proved

- **Model**: binarized MLP, 784→16→10. Weights ∈ {±1}, 1-bit (step)
  activations, input pixels thresholded at >127. Deployment is pure integer
  and is exactly what the circuit computes:
  `a1 = W1·x; h = (a1 ≥ θ1); a2 = W2·h; pred = argmax(a2 + β2)`.
- **Chunking**: 16 layer-1 proofs, each one full-width 784→1 neuron with a
  threshold, public product `[flag h_j]`; plus 1 layer-2 proof (16→10 MAC
  layer) whose public product is the 10 raw accumulators `[flag [acc_0..acc_9]]`.
  argmax over `acc_k − nn2_k + β2_k` is public post-processing by the verifier.
- **Chain**: layer-1's 16 public activation bits are checked equal to the
  16-slot audited input region of the layer-2 subject, and the layer-2 argmax
  is checked equal to the plaintext model's prediction and the digit's true
  label. Every proof's public valid-flag is 0.
- **Negative control**: corrupting a single advice slot in one chunk flips its
  public valid-flag to 1 (the STARK still verifies the forged trace faithfully,
  but the circuit's public flag rejects it).

## Encoding

Uses the advice-witnessed, op6-free encoding from
[`../codegen/nockml3.py`](../codegen/nockml3.py) (see REPORT2 §4). A layer-1
neuron is `build_net(x, [([wrow],[θ])])`; the layer-2 raw-accumulator layer is
the added `build_layer_sums(h, W)`. Both keep the slot layout
`[const0 const1 x-raw… advice…]`, so the audited input region is a fixed slot
range and the chain link is an O(|s|) subject scan.

## Files

| file | what |
|---|---|
| `train_bnn.py` | numpy STE trainer; folds BatchNorm into integer thresholds; reports the **deployed integer model's** test accuracy; saves weights + test digits |
| `bnn_weights.npz` | `W1 (16×784 ±1)`, `theta1 (16)`, `W2 (10×16 ±1)`, `beta2 (10)` |
| `bnn_meta.json` | accuracy, thresholds, per-row negative-weight counts |
| `test_digits.json` | a handful of correctly-classified test digits across classes |
| `mnist_circuits.py` | builds + validates the 17 circuits against the plaintext model |
| `run_chunks.py` | resumable logging runner (prove+verify+heights+RSS+size) |
| `chain_check.py` | end-to-end chain verification |
| `neg_control.py` | single-advice-slot tamper → valid-flag flip |
| `make_report.py` | assembles `RESULTS.md` from the JSON outputs |
| `manifest.json` | per-chunk layout (heights, slot ranges) |
| `results.jsonl` | one JSON line of measured results per proof |
| `chain_check.json`, `neg_control.json` | machine-readable check outputs |
| `circuits/*.jam` | the 17 `[version [s f]]` inputs (+ the tampered one) |
| `proofs/*.proof.jam` | the 17 actual STARK proofs (+ the tampered one) |

## Reproduce

```sh
# 1. train (downloads MNIST idx files to mnist/data on first run)
python3 train_bnn.py
# 2. build + validate the 17 circuits for a chosen test digit
DIGIT_CLASS=7 python3 mnist_circuits.py
# 3. prove + verify all chunks (resumable; ~2 h on M2/16 GB)
DIGIT_CLASS=7 python3 run_chunks.py
# 4. checks + report
DIGIT_CLASS=7 python3 chain_check.py
DIGIT_CLASS=7 python3 neg_control.py
DIGIT_CLASS=7 python3 make_report.py
```
