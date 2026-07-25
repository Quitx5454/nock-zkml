#!/usr/bin/env python3
"""
Negative control: tamper ONE advice slot in one already-proved chunk and show
the public valid-flag flips from 0 to 1 (the circuit refuses the forged trace).

We take layer-1 chunk L1-n00, corrupt its first accumulator advice slot by +1,
re-prove, and confirm the on-chain product flag becomes 1 (honest run was 0).
"""
import os, sys, re, json, time, subprocess, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import nockml3 as N
from mnist_circuits import build_all
from run_chunks import strip_ansi, parse_product

def set_at_axis(noun, axis, val):
    bits = bin(axis)[3:]                       # drop leading '0b1'
    def rec(n, bs):
        if not bs: return val
        return (rec(n[0], bs[1:]), n[1]) if bs[0] == '0' else (n[0], rec(n[1], bs[1:]))
    return rec(noun, bits)

def main():
    chunks, meta = build_all()
    c = next(c for c in chunks if c["name"] == "L1-n00")
    s, f, ver = c["s"], c["f"], c["ver"]
    sax = N.btree_axes(c["nslots"], 2)
    slot_i = c["first_advice_slot"]            # first accumulator advice slot
    axis = sax[slot_i]
    orig = N.slot_(axis, s)
    s_tamp = set_at_axis(s, axis, orig + 1)    # corrupt: acc0 -> acc0 + 1
    assert N.slot_(axis, s_tamp) == orig + 1

    # honest vs tampered reference flag (Python Nock emulator)
    prod_h, _ = N.check_and_eval(s, f)
    prod_t, _ = N.check_and_eval(s_tamp, f)
    print(f"tampered slot idx={slot_i} (axis {axis}): {orig} -> {orig+1}")
    print(f"reference valid-flag  honest={prod_h[0]}  tampered={prod_t[0]}")
    assert prod_h[0] == 0 and prod_t[0] == 1, "tamper not effective in reference"

    jampath = f"{HERE}/circuits/L1-n00-TAMPER.jam"
    open(jampath, "wb").write(N.jam((ver, (s_tamp, f))))
    logpath = f"{HERE}/logs/L1-n00-TAMPER.log"
    print("proving tampered circuit on the zkVM ...", flush=True)
    t0 = time.time()
    r = subprocess.run(["/usr/bin/time", "-l", N.ROSWELL, "compute", "--nock", jampath],
                       capture_output=True, text=True, timeout=5400)
    wall = time.time() - t0
    log = strip_ansi(r.stdout + r.stderr)
    open(logpath, "w").write(log)
    flag, ints = parse_product(log)
    verified = re.search(r'zkml-verified\W+%\.y', log) is not None
    if os.path.exists("zkml-proof.jam"):
        shutil.copy("zkml-proof.jam", f"{HERE}/proofs/L1-n00-TAMPER.proof.jam")
    out = dict(tampered_slot=slot_i, axis=axis, orig=orig, new=orig + 1,
               ref_flag_honest=prod_h[0], ref_flag_tampered=prod_t[0],
               onchain_flag=flag, onchain_product=ints, stark_verified=verified,
               exit_code=r.returncode, wall_s=round(wall, 1),
               NEG_CONTROL_PASS=(flag == 1))
    json.dump(out, open(f"{HERE}/neg_control.json", "w"), indent=1)
    print(f"\nON-CHAIN tampered: valid-flag={flag}  stark_verified={verified}  exit={r.returncode}")
    print(f"NEGATIVE CONTROL {'PASSED' if flag == 1 else 'FAILED'}: "
          f"honest flag=0, tampered flag={flag}")

if __name__ == "__main__":
    main()
