#!/usr/bin/env python3
"""Exhaustive checks of the AIGER reader and BMC unroller on random small circuits.

For random AIGs (1-3 inputs, 1-3 latches with reset 0 / 1 / uninitialized / an input,
up to 12 AND gates, constraints, one or two bad properties or old-style outputs):
  * binary and ASCII files read back to the same circuit;
  * for every bound k = 0..3 and every input sequence and free initial value,
    the BMC CNF (inputs and free initial values fixed, unit propagation) has a
    model exactly when simulation reaches a bad state by step k with all
    constraints holding, and the model's trace re-simulates to a bad state.

  python3 test_bmc_aig.py
"""

import itertools
import random

from bmc_aig import Aig
from test_miter import propagate


def random_aig(rng):
    I, L = rng.randint(1, 3), rng.randint(1, 3)
    a = Aig()
    a.inputs = [2 * (i + 1) for i in range(I)]
    lat_lits = [2 * (I + j + 1) for j in range(L)]
    A = rng.randint(2, 12)
    pool = [0, 1] + a.inputs + lat_lits
    pool = pool + [x ^ 1 for x in pool]
    for i in range(A):
        lhs = 2 * (I + L + i + 1)
        r0, r1 = rng.choice(pool), rng.choice(pool)
        if r0 < r1:
            r0, r1 = r1, r0
        a.ands.append((lhs, r0, r1))
        pool += [lhs, lhs ^ 1]
    a.maxvar = I + L + A
    for j, lit in enumerate(lat_lits):
        nxt = rng.choice(pool)
        rst = rng.choice([0, 1, lit, rng.choice(a.inputs) ^ rng.randint(0, 1)])
        a.latches.append((lit, nxt, rst))
    sig = [x for x in pool if x > 1]
    if rng.random() < 0.2:
        a.outputs = [rng.choice(sig)]
    else:
        a.bad = [rng.choice(sig) for _ in range(rng.randint(1, 2))]
    if rng.random() < 0.4:
        a.constraints = [rng.choice(sig)]
    return a


def check(a, kmax=3):
    b1, b2 = Aig.parse(a.to_aig()), Aig.parse(a.to_aag())
    for b in (b1, b2):
        assert (b.inputs, b.latches, b.ands, b.outputs, b.bad, b.constraints) == \
               (a.inputs, a.latches, a.ands, a.outputs, a.bad, a.constraints), "round trip"
    a = b1
    free = [j for j, l in enumerate(a.latches) if l[2] == l[0]]
    I = len(a.inputs)
    reach = 0
    for k in range(kmax + 1):
        nv, cls, info = a.bmc_cnf(k)
        for bits in itertools.product([0, 1], repeat=I * (k + 1) + len(free)):
            xs = [list(bits[t * I:(t + 1) * I]) for t in range(k + 1)]
            init = {j: bits[I * (k + 1) + n] for n, j in enumerate(free)}
            t_bad, _ = a.simulate(xs, init)
            want = t_bad is not None
            fix = {}
            for t, row in enumerate(info["input_var"]):
                for i, v in enumerate(row):
                    if v is not None:
                        fix[v] = xs[t][i]
            for j, v in info["init_var"].items():
                fix[v] = init[j]
            ok, model = propagate(nv, cls, [], fix)
            if ok:   # complete the model: only one-sided property variables can be free
                for v in range(1, nv + 1):
                    model.setdefault(v, 1)
                assert all(any((model[abs(l)] == 1) == (l > 0) for l in c) for c in cls), \
                    "completed assignment is not a model"
            assert ok == want, "k=%d: CNF says %s, simulation says %s" % (k, ok, want)
            if ok:
                reach += 1
                xs2, init2 = a.trace_from_model(model, info, k)
                assert a.simulate(xs2, init2)[0] is not None, "trace does not reach bad"
    return reach


def main():
    rng = random.Random(2026)
    n = reached = 0
    while n < 400:
        a = random_aig(rng)
        reached += int(check(a) > 0)
        n += 1
    print("OK: %d random AIGs, bounds 0-3, every input sequence: CNF models match simulation "
          "exactly (%d circuits had reachable bad states, %d never did)" % (n, reached, n - reached))


if __name__ == "__main__":
    main()
