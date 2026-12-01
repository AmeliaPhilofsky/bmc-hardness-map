"""Exhaustive simulation of a combinational circuit over all 2^n inputs (bit-parallel).

Each signal is one Python integer whose bit s is the signal's value on input
pattern s (input i of pattern s = bit i of s). For n = 24 that is 16.8 million
patterns, 2 MB per signal; signals are freed after their last use, so memory stays
around 100 MB. Pure standard library.

  planes = output_planes(topo, types)          # one integer per output
  reach(planes, target, n) -> integer with bit s set iff C(s) == target
"""

import random

import circuits as C


def input_planes(n):
    """Plane i has bit s = (s >> i) & 1, for every pattern s < 2^n (n >= 3)."""
    if n < 3:
        raise ValueError("need at least 3 inputs")
    nbytes = (1 << n) // 8
    planes = []
    for i in range(n):
        if i < 3:
            byte = sum(1 << j for j in range(8) if (j >> i) & 1)
            data = bytes([byte]) * nbytes
        else:
            h = 1 << (i - 3)
            data = (b"\x00" * h + b"\xff" * h) * (nbytes // (2 * h))
        planes.append(int.from_bytes(data, "little"))
    return planes


def output_planes(topo, types):
    n = topo.n_in
    mask = (1 << (1 << n)) - 1
    total = n + topo.n_gates
    last = [-1] * total                       # last gate (or output) that reads each signal
    for k in range(topo.n_gates):
        a, b = topo.fanin[k]
        for s in (a, b) + ((topo.sel[k],) if types[k] in (C.MUX, C.XOR3) else ()):
            last[s] = max(last[s], k)
    keep = set(topo.outputs)
    v = {i: p for i, p in enumerate(input_planes(n))}
    for k in range(topo.n_gates):
        a, b = topo.fanin[k]
        ia, ib, io = topo.inv[k]
        va = v[a] ^ mask if ia else v[a]
        vb = v[b] ^ mask if ib else v[b]
        t = types[k]
        if t == C.AND:
            r = va & vb
        elif t == C.XOR:
            r = va ^ vb
        elif t == C.XOR3:
            r = va ^ vb ^ v[topo.sel[k]]
        else:
            s = v[topo.sel[k]]
            r = (s & va) | ((s ^ mask) & vb)
        v[n + k] = r ^ mask if io else r
        for x in (a, b) + ((topo.sel[k],) if t in (C.MUX, C.XOR3) else ()):
            if last[x] == k and x not in keep:
                v.pop(x, None)
    return [v[o] for o in topo.outputs]


def reach(planes, target, n):
    """Integer whose set bits are the input patterns s with C(s) == target."""
    mask = (1 << (1 << n)) - 1
    m = mask
    for p, y in zip(planes, target):
        m &= p if y else p ^ mask
        if not m:
            return 0
    return m


def unreachable_flip(planes, target, n, seed, max_flips=3):
    """Smallest set of output bits whose flip makes the target unreachable.

    Tries single flips in random order, then pairs, then triples (seeded).
    Returns (flipped bit list, new target) or (None, None) if every target within
    max_flips flips is reachable (e.g. a bijective, purely linear circuit).
    """
    import itertools
    rng = random.Random("flip-%d" % seed)
    for d in range(1, max_flips + 1):
        combos = list(itertools.combinations(range(len(target)), d))
        rng.shuffle(combos)
        for c in combos[:2000]:
            t2 = list(target)
            for j in c:
                t2[j] ^= 1
            if reach(planes, t2, n) == 0:
                return list(c), t2
    return None, None
