# MNIST BNN proved on nockchain's zkVM — results

- Model: binarized 784-16-10 MLP, ±1 weights, 1-bit activations, pixels thresholded at >127.
- **Honest test accuracy (deployed integer model): 85.56%** (train 85.50%), best-on-validation snapshot.
- Proved digit: test index 0, true label **7**, plaintext prediction **7** (correct).
- Chunking: 16 layer-1 proofs (one 784→1 neuron each) + 1 layer-2 proof (16→10 raw accumulators), chained by public I/O. Total 17 proofs.

## Per-proof results

| chunk | kind | heights [mem,comp] | prove (s) | verify (s) | proof (KB) | peak RSS (GB) | flag | STARK |
|---|---|---|---|---|---|---|---|---|
| L1-n00 | layer1 | [16384, 16384] | 387.621 | 0.275 | 610.9 | 6.45 | 0 | ✅ |
| L1-n01 | layer1 | [16384, 16384] | 384.247 | 0.264 | 611.2 | 7.17 | 0 | ✅ |
| L1-n02 | layer1 | [16384, 16384] | 380.117 | 0.264 | 611.8 | 7.97 | 0 | ✅ |
| L1-n03 | layer1 | [16384, 16384] | 380.164 | 0.27 | 611.5 | 8.02 | 0 | ✅ |
| L1-n04 | layer1 | [16384, 16384] | 381.764 | 0.265 | 610.5 | 7.57 | 0 | ✅ |
| L1-n05 | layer1 | [16384, 16384] | 379.488 | 0.264 | 610.9 | 8.21 | 0 | ✅ |
| L1-n06 | layer1 | [16384, 16384] | 378.499 | 0.264 | 611.7 | 8.43 | 0 | ✅ |
| L1-n07 | layer1 | [16384, 16384] | 378.57 | 0.267 | 610.9 | 8.11 | 0 | ✅ |
| L1-n08 | layer1 | [16384, 16384] | 380.656 | 0.269 | 611.2 | 7.75 | 0 | ✅ |
| L1-n09 | layer1 | [16384, 16384] | 378.349 | 0.263 | 611.5 | 7.63 | 0 | ✅ |
| L1-n10 | layer1 | [16384, 16384] | 379.245 | 0.271 | 611.1 | 7.54 | 0 | ✅ |
| L1-n11 | layer1 | [16384, 16384] | 380.212 | 0.294 | 611.6 | 7.13 | 0 | ✅ |
| L1-n12 | layer1 | [16384, 16384] | 381.732 | 0.264 | 611.0 | 8.89 | 0 | ✅ |
| L1-n13 | layer1 | [16384, 16384] | 382.861 | 0.296 | 610.5 | 8.5 | 0 | ✅ |
| L1-n14 | layer1 | [16384, 16384] | 385.936 | 0.269 | 610.9 | 7.98 | 0 | ✅ |
| L1-n15 | layer1 | [16384, 16384] | 381.672 | 0.265 | 610.5 | 8.62 | 0 | ✅ |
| L2 | layer2 | [2048, 2048] | 41.24 | 0.251 | 150.4 | 1.67 | 0 | ✅ |

- **Total prover compute (roswell's STARK prove timer): 6142 s = 102.4 min**, total verify 4.6 s. Per-proof prove time was stable 41–388 s, matching the first-proof measurement.
- **Actual elapsed wall-clock (first→last proof): 335 min = 5.58 h.** This is larger than the compute total because a few proofs late in the run were heavily descheduled by the OS under memory pressure on the shared 16 GB laptop (per-proof wall min/median/max = 444/451/5646 s — the prover's own timer stayed ~378–388 s throughout while OS wall ballooned for the outliers). The proving *cost* never grew; the elapsed inflation was environmental.
- Total proof material: **9928.0 KB = 9.70 MB** across 17 proofs.
- Peak RSS per proof ≈ 6.5–8.9 GB (layer-1), 1.7 GB (layer-2).
- Every proof: STARK-verified, public valid-flag = 0.

## Chain check

- Layer-1 16 on-chain activation bits: `[0, 0, 0, 1, 0, 0, 0, 0, 1, 1, 1, 0, 1, 0, 1, 1]`
- Layer-1 bits == plaintext hidden bits: **True**
- Layer-2 audited input region == layer-1 output bits: **True**
- Layer-2 on-chain accumulators → class scores: `[-3, -3, -1, 1, -2, -1, -4, 4, -3, -3]`
- argmax = **7**, plaintext = 7, true label = 7 → **match=True**
- **CHAIN VERIFIED END-TO-END: True**

## Negative control

- Tampered chunk L1-n00, advice slot 786 (accumulator 2 → 3).
- Honest run public valid-flag = 0; tampered run public valid-flag = **1** (STARK still verified=True — the VM faithfully computes the forged trace, but the circuit's public flag rejects it).
- **NEGATIVE CONTROL PASSED.**
