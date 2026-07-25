#!/usr/bin/env python3
"""
End-to-end chain verification over the 17 proved chunks.

Reads results.jsonl (actual on-chain products), regenerates the circuits to
introspect layer-2's audited subject region, and checks:

  A. every proof STARK-verified and its public valid-flag == 0
  B. layer-1's 16 public activation bits (from the on-chain products)
     equal the plaintext model's hidden bits
  C. layer-2's audited input region (the 16 input slots in its subject)
     equals those same 16 layer-1 output bits  <-- the chain link
  D. layer-2's on-chain accumulators, decoded to class scores
     (score_k = acc_k - nn2_k + beta2_k), argmax == plaintext prediction
     == the digit's true label
"""
import os, sys, json
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import nockml3 as N
from mnist_circuits import build_all, leaves_in_order

def main():
    res = {json.loads(l)["name"]: json.loads(l)
           for l in open(f"{HERE}/results.jsonl") if l.strip()}
    chunks, meta = build_all()
    by = {c["name"]: c for c in chunks}
    nn2 = np.array(meta["nn2"]); beta2 = np.array(meta["beta2"])
    label = meta["label"]; pred_plain = meta["pred"]
    report = {"digit_label": label, "plaintext_pred": pred_plain, "checks": {}}
    ok_all = True

    # ---- A: all verified + flag 0 ----
    missing = [c["name"] for c in chunks if c["name"] not in res]
    A = {"total": len(chunks), "have_results": len(chunks) - len(missing),
         "missing": missing, "all_verified": None, "all_flag0": None}
    if not missing:
        vers = [res[c["name"]]["verified"] for c in chunks]
        flags = [res[c["name"]]["flag"] for c in chunks]
        A["all_verified"] = all(vers)
        A["all_flag0"] = all(f == 0 for f in flags)
        A["flags"] = {c["name"]: res[c["name"]]["flag"] for c in chunks}
        ok_all &= A["all_verified"] and A["all_flag0"]
    else:
        ok_all = False
    report["checks"]["A_all_verified_flag0"] = A

    # ---- B: layer-1 on-chain bits == plaintext h ----
    h_onchain = []
    for j in range(16):
        r = res.get(f"L1-n{j:02d}")
        h_onchain.append(r["product_ints"][1] if r else None)
    B = {"h_onchain": h_onchain, "h_plaintext": meta["h"],
         "match": h_onchain == meta["h"]}
    ok_all &= B["match"]; report["checks"]["B_layer1_bits_match_plaintext"] = B

    # ---- C: layer-2 audited input region == layer-1 output bits ----
    l2 = by["L2"]; s2 = l2["s"]
    sax = N.btree_axes(l2["nslots"], 2)
    l2_input_region = [N.slot_(sax[2 + k], s2) for k in range(16)]
    C = {"layer2_audited_input": l2_input_region,
         "layer1_output_bits": h_onchain,
         "match": l2_input_region == h_onchain}
    ok_all &= C["match"]; report["checks"]["C_chain_link"] = C

    # ---- D: layer-2 accumulators -> class scores -> argmax ----
    rl2 = res.get("L2")
    D = {}
    if rl2 and rl2["product_ints"]:
        accs = np.array(rl2["product_ints"][1:11])   # flag then 10 accs
        signed = accs - nn2
        score = signed + beta2
        pred = int(score.argmax())
        D = {"accs_onchain": accs.tolist(), "scores": score.tolist(),
             "argmax_pred": pred, "matches_plaintext": pred == pred_plain,
             "matches_true_label": pred == label}
        ok_all &= D["matches_plaintext"] and D["matches_true_label"]
    else:
        D = {"note": "L2 result not available yet"}; ok_all = False
    report["checks"]["D_final_classification"] = D

    report["CHAIN_VERIFIED"] = bool(ok_all)
    json.dump(report, open(f"{HERE}/chain_check.json", "w"), indent=1)

    # ---- human summary ----
    print(f"=== MNIST chain-check (digit label {label}) ===")
    print(f"A. proofs with results: {A['have_results']}/{A['total']}"
          + (f"  missing={missing}" if missing else "")
          + (f"  all_verified={A['all_verified']} all_flag0={A['all_flag0']}"
             if not missing else ""))
    print(f"B. layer-1 on-chain bits == plaintext h : {B['match']}")
    print(f"     h = {h_onchain}")
    print(f"C. layer-2 audited input == layer-1 bits : {C['match']}")
    if D.get("argmax_pred") is not None:
        print(f"D. layer-2 scores = {D['scores']}")
        print(f"     argmax = {D['argmax_pred']}  plaintext={pred_plain}  label={label}"
              f"  -> match={D['matches_plaintext'] and D['matches_true_label']}")
    else:
        print("D. layer-2 not yet available")
    print(f"\nCHAIN VERIFIED END-TO-END: {ok_all}")

if __name__ == "__main__":
    main()
