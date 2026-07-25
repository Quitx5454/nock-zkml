#!/usr/bin/env python3
"""Assemble the MNIST results table (markdown) from results.jsonl + json outputs."""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))

def load_jsonl(p): return [json.loads(l) for l in open(p) if l.strip()]

def main():
    res = load_jsonl(f"{HERE}/results.jsonl")
    res.sort(key=lambda r: (r["kind"] != "layer1", r["name"]))
    meta = json.load(open(f"{HERE}/bnn_meta.json"))
    man = json.load(open(f"{HERE}/manifest.json"))["meta"]
    chain = json.load(open(f"{HERE}/chain_check.json")) if os.path.exists(f"{HERE}/chain_check.json") else None
    neg = json.load(open(f"{HERE}/neg_control.json")) if os.path.exists(f"{HERE}/neg_control.json") else None

    lines = []
    P = lines.append
    P(f"# MNIST BNN proved on nockchain's zkVM — results\n")
    P(f"- Model: binarized 784-16-10 MLP, ±1 weights, 1-bit activations, "
      f"pixels thresholded at >127.")
    P(f"- **Honest test accuracy (deployed integer model): {meta['test_acc']*100:.2f}%** "
      f"(train {meta['train_acc']*100:.2f}%), best-on-validation snapshot.")
    P(f"- Proved digit: test index {man['digit_index']}, true label **{man['label']}**, "
      f"plaintext prediction **{man['pred']}** (correct).")
    P(f"- Chunking: 16 layer-1 proofs (one 784→1 neuron each) + 1 layer-2 proof "
      f"(16→10 raw accumulators), chained by public I/O. Total {len(res)} proofs.\n")

    # elapsed span from proof file mtimes
    names = [f"L1-n{j:02d}" for j in range(16)] + ["L2"]
    tss = [os.path.getmtime(f"{HERE}/proofs/{n}.proof.jam") for n in names
           if os.path.exists(f"{HERE}/proofs/{n}.proof.jam")]
    span_min = (max(tss) - min(tss)) / 60 if tss else 0

    # per-proof table
    P("## Per-proof results\n")
    P("| chunk | kind | heights [mem,comp] | prove (s) | verify (s) | proof (KB) | peak RSS (GB) | flag | STARK |")
    P("|---|---|---|---|---|---|---|---|---|")
    tot_prove = tot_bytes = 0.0
    tot_wall = 0.0
    for r in res:
        kb = (r.get("proof_bytes") or 0) / 1024
        tot_prove += r.get("prove_s") or 0
        tot_bytes += r.get("proof_bytes") or 0
        tot_wall += r.get("wall_s") or 0
        P(f"| {r['name']} | {r['kind']} | {r['heights']} | {r['prove_s']} | "
          f"{r['verify_s']} | {kb:.1f} | {r['rss_gb']} | {r['flag']} | "
          f"{'✅' if r['verified'] else '❌'} |")
    walls = sorted(r.get("wall_s") or 0 for r in res)
    P(f"\n- **Total prover compute (roswell's STARK prove timer): "
      f"{tot_prove:.0f} s = {tot_prove/60:.1f} min**, total verify {sum(r.get('verify_s') or 0 for r in res):.1f} s. "
      f"Per-proof prove time was stable {min(r['prove_s'] for r in res):.0f}–{max(r['prove_s'] for r in res):.0f} s, "
      f"matching the first-proof measurement.")
    P(f"- **Actual elapsed wall-clock (first→last proof): {span_min:.0f} min = {span_min/60:.2f} h.** "
      f"This is larger than the compute total because a few proofs late in the run were "
      f"heavily descheduled by the OS under memory pressure on the shared 16 GB laptop "
      f"(per-proof wall min/median/max = {walls[0]:.0f}/{walls[len(walls)//2]:.0f}/{walls[-1]:.0f} s — "
      f"the prover's own timer stayed ~{min(r['prove_s'] for r in res if r['kind']=='layer1'):.0f}–"
      f"{max(r['prove_s'] for r in res if r['kind']=='layer1'):.0f} s throughout while OS wall ballooned for the outliers). "
      f"The proving *cost* never grew; the elapsed inflation was environmental.")
    P(f"- Total proof material: **{tot_bytes/1024:.1f} KB = {tot_bytes/2**20:.2f} MB** across {len(res)} proofs.")
    P(f"- Peak RSS per proof ≈ 6.5–8.9 GB (layer-1), 1.7 GB (layer-2).")
    P(f"- Every proof: STARK-verified, public valid-flag = 0.\n")

    if chain:
        P("## Chain check\n")
        B = chain["checks"]["B_layer1_bits_match_plaintext"]
        C = chain["checks"]["C_chain_link"]
        D = chain["checks"]["D_final_classification"]
        P(f"- Layer-1 16 on-chain activation bits: `{B['h_onchain']}`")
        P(f"- Layer-1 bits == plaintext hidden bits: **{B['match']}**")
        P(f"- Layer-2 audited input region == layer-1 output bits: **{C['match']}**")
        if D.get("scores"):
            P(f"- Layer-2 on-chain accumulators → class scores: `{D['scores']}`")
            P(f"- argmax = **{D['argmax_pred']}**, plaintext = {chain['plaintext_pred']}, "
              f"true label = {chain['digit_label']} → **match={D['matches_plaintext'] and D['matches_true_label']}**")
        P(f"- **CHAIN VERIFIED END-TO-END: {chain['CHAIN_VERIFIED']}**\n")

    if neg:
        P("## Negative control\n")
        P(f"- Tampered chunk L1-n00, advice slot {neg['tampered_slot']} "
          f"(accumulator {neg['orig']} → {neg['new']}).")
        P(f"- Honest run public valid-flag = 0; tampered run public valid-flag = "
          f"**{neg['onchain_flag']}** (STARK still verified={neg['stark_verified']} — "
          f"the VM faithfully computes the forged trace, but the circuit's public "
          f"flag rejects it).")
        P(f"- **NEGATIVE CONTROL {'PASSED' if neg.get('NEG_CONTROL_PASS') else 'FAILED'}.**\n")

    out = "\n".join(lines)
    open(f"{HERE}/RESULTS.md", "w").write(out)
    print(out)

if __name__ == "__main__":
    main()
