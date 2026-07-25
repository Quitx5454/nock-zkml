#!/usr/bin/env python3
"""
Build the 17 chunked circuits for one MNIST digit from the trained BNN:
  * 16 layer-1 proofs: each a full-width 784->1 neuron, product = [flag h_j]
  * 1  layer-2 proof:  16->10 MAC layer, product = [flag [acc_0..acc_9]]
                       (raw accumulators; argmax done publicly by the verifier)

Everything is validated against the plaintext integer model with the exact
Nock emulator (check_and_eval) BEFORE any proving.  build_all() is importable
by the runner so chunks are regenerated deterministically and provable one at
a time (resumable).
"""
import sys, os, json
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))          # zkml-poc/ for nockml3
import nockml3 as N

DIGIT_CLASS = int(os.environ.get("DIGIT_CLASS", "7"))   # which test digit to prove
K_GROUP = 3

def load():
    w = np.load(f"{HERE}/bnn_weights.npz")
    W1, theta1 = w["W1"].astype(int), w["theta1"].astype(int)
    W2, beta2 = w["W2"].astype(int), w["beta2"].astype(int)
    digits = json.load(open(f"{HERE}/test_digits.json"))
    d = digits[str(DIGIT_CLASS)]
    x = np.array(d["x"], dtype=int)
    return W1, theta1, W2, beta2, x, d

def plaintext(W1, theta1, W2, beta2, x):
    a1 = W1 @ x                       # (16,) signed dot
    h = (a1 >= theta1).astype(int)    # (16,) {0,1}
    nn2 = (W2 < 0).sum(1)             # (10,)
    signed2 = W2 @ h                  # (10,)
    acc2 = signed2 + nn2              # (10,) == circuit accumulators
    score = signed2 + beta2           # (10,)
    pred = int(score.argmax())
    return h, a1, acc2, nn2, score, pred

def leaves_in_order(btree, n):
    """extract n leaves of a balanced btree noun left-to-right"""
    out = []
    def go(t):
        if isinstance(t, tuple): go(t[0]); go(t[1])
        else: out.append(t)
    go(btree)
    return out

def build_all():
    """returns (chunks, meta) where chunks = list of dicts with s,f,ver,name,...
       validated against the plaintext model."""
    W1, theta1, W2, beta2, x, d = load()
    h, a1, acc2, nn2, score, pred = plaintext(W1, theta1, W2, beta2, x)
    assert pred == d["pred"] == d["label"], f"digit not classified correctly: pred={pred}"
    ver = 2
    chunks = []
    # ---- layer 1: 16 neurons ----
    for j in range(16):
        wrow = W1[j].tolist(); t = int(theta1[j])
        s, f, st = N.build_net(x.tolist(), [([wrow], [t])], k_group=K_GROUP)
        prod, ev = N.check_and_eval(s, f)
        assert prod[0] == 0, f"L1[{j}] flag={prod[0]}"
        assert prod[1] == int(h[j]), f"L1[{j}] out={prod[1]} != h={h[j]}"
        nslots = st["nslots"]
        chunks.append(dict(
            name=f"L1-n{j:02d}", ver=ver, s=s, f=f,
            kind="layer1", neuron=j, expect_flag=0, expect_out=int(h[j]),
            nslots=nslots, ninput=len(x), input_slot0=2,      # after 2 consts
            first_advice_slot=2 + len(x),                     # for tamper target
            mem=st["mem"], evals=ev,
            heights=[N.pad2(st["mem"] + 1), N.pad2(ev + 1)]))
    # ---- layer 2: 16->10 raw sums ----
    s, f, st = N.build_layer_sums(h.tolist(), W2.tolist(), k_group=K_GROUP)
    prod, ev = N.check_and_eval(s, f)
    assert prod[0] == 0, f"L2 flag={prod[0]}"
    accs = leaves_in_order(prod[1], 10)
    assert accs == acc2.tolist(), f"L2 accs {accs} != {acc2.tolist()}"
    # subject input region (audited): slots for the 16 hidden bits
    subj_inputs = [N.slot_(N.btree_axes(st["nslots"], 2)[2 + k], s) for k in range(16)]
    assert subj_inputs == h.tolist(), "layer2 audited input region != h"
    chunks.append(dict(
        name="L2", ver=ver, s=s, f=f, kind="layer2",
        expect_flag=0, expect_out=acc2.tolist(),
        nslots=st["nslots"], ninput=16, input_slot0=2,
        first_advice_slot=2 + 16,
        mem=st["mem"], evals=ev,
        heights=[N.pad2(st["mem"] + 1), N.pad2(ev + 1)]))
    meta = dict(digit_class=DIGIT_CLASS, digit_index=d["index"], label=d["label"],
                pred=pred, h=h.tolist(), a1=a1.tolist(),
                acc2=acc2.tolist(), nn2=nn2.tolist(),
                score=score.tolist(), beta2=beta2.tolist(),
                theta1=theta1.tolist())
    return chunks, meta

if __name__ == "__main__":
    chunks, meta = build_all()
    print(f"DIGIT class={meta['label']} (test index {meta['digit_index']}), "
          f"plaintext prediction = {meta['pred']}  [correct]")
    print(f"hidden bits h = {meta['h']}")
    print(f"layer2 scores = {meta['score']}  argmax={meta['pred']}")
    print(f"\n{'chunk':10s} {'kind':7s} {'heights':>16s} {'memcells':>9s} {'evals':>7s} "
          f"{'est_prove':>10s}")
    tot_est = 0
    for c in chunks:
        est = 0.02 * c["heights"][0]
        tot_est += est
        print(f"{c['name']:10s} {c['kind']:7s} {str(c['heights']):>16s} "
              f"{c['mem']:>9d} {c['evals']:>7d} {est:>8.0f}s")
    print(f"\nTotal chunks: {len(chunks)}   est prove-only: {tot_est/60:.1f} min "
          f"(layer-1 est is optimistic; measured 784->1 ~397s)")
    # persist a lightweight manifest (no s/f; those regen deterministically)
    man = dict(meta=meta, chunks=[{k: v for k, v in c.items() if k not in ("s", "f")}
                                  for c in chunks])
    json.dump(man, open(f"{HERE}/manifest.json", "w"), indent=1)
    print("wrote manifest.json")
