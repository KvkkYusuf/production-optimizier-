"""Demo verisinde EDD ile CP-SAT farkı (yalnız dokuma; arıza ve bitirme hariç). pip install ortools"""
import csv
from ortools.sat.python import cp_model

read = lambda n: list(csv.DictReader(open(f"data/demo/{n}.csv")))
rate = {(r["machine_code"], r["product_code"]): float(r["rate_per_hour"])
        for r in read("machine-capabilities") if r["operation_code"] == "WEAVE"}
key = {r["product_code"]: f'{r["pattern_code"]}-{r["color_code"]}' for r in read("products")}
change = {(r["machine_code"], r["from_pattern_color"], r["to_pattern_color"]): int(r["minutes"])
          for r in read("setup-transitions")}
orders, looms, FIRST = read("sample-orders"), sorted({m for m, _ in rate}), 30
W = [1 + 5 - int(o["priority"]) for o in orders]           # priority 1 = en ağır

def due(o):  # çalışma dakikası ekseni: Pzt-Cmt 08-24, Pazar yok
    day = int(o["requested_due_at"][8:10])
    return (day - 14 - (day > 20)) * 960 + 600

def dur(i, m):
    r = rate.get((m, orders[i]["product_code"]))
    return None if r is None else round(float(orders[i]["quantity"]) / r * 60)

def setup(m, i, j):
    return change[m, key[orders[i]["product_code"]], key[orders[j]["product_code"]]]

def metrics(seqs):
    late = weighted = setups = span = 0
    for m, seq in seqs.items():
        t, prev = 0, None
        for i in seq:
            s = FIRST if prev is None else setup(m, prev, i)
            t += s + dur(i, m)
            setups += s
            prev = i
            late += max(0, t - due(orders[i]))
            weighted += W[i] * max(0, t - due(orders[i]))
        span = max(span, t)
    return dict(geciken_saat=round(late / 60), agirlikli=weighted,
                hazirlik_saat=round(setups / 60), makespan_saat=round(span / 60))

def edd():
    seqs, free = {m: [] for m in looms}, {m: 0 for m in looms}
    for i in sorted(range(len(orders)), key=lambda i: (due(orders[i]), int(orders[i]["priority"]))):
        def end(m):
            return free[m] + (setup(m, seqs[m][-1], i) if seqs[m] else FIRST) + dur(i, m)
        m = min((m for m in looms if dur(i, m)), key=end)
        free[m] = end(m)
        seqs[m].append(i)
    return seqs

def cpsat(hint):
    md, H, n = cp_model.CpModel(), 20000, len(orders)
    start = [md.new_int_var(0, H, f"s{i}") for i in range(n)]
    end = [md.new_int_var(0, H, f"e{i}") for i in range(n)]
    used, lits = [[] for _ in range(n)], {}
    for m in looms:
        ok = [i for i in range(n) if dur(i, m)]
        arcs, idle = [], md.new_bool_var(f"idle{m}")
        arcs.append((0, 0, idle))
        for i in ok:
            x = md.new_bool_var(f"x{i}{m}")
            used[i].append(x)
            md.add(end[i] == start[i] + dur(i, m)).only_enforce_if(x)
            first, last = md.new_bool_var(""), md.new_bool_var("")
            arcs += [(0, i + 1, first), (i + 1, 0, last), (i + 1, i + 1, x.Not())]
            md.add(start[i] >= FIRST).only_enforce_if(first)
            lits[m, None, i], lits[m, i, None] = first, last
        for i in ok:
            for j in ok:
                if i != j:
                    a = md.new_bool_var("")
                    arcs.append((i + 1, j + 1, a))
                    md.add(start[j] >= end[i] + setup(m, i, j)).only_enforce_if(a)
                    lits[m, i, j] = a
        md.add_circuit(arcs)
        path = [None] + hint[m] + [None]
        chosen = set(zip(path, path[1:]))
        for (mm, i, j), v in lits.items():
            if mm == m:
                md.add_hint(v, (i, j) in chosen)
    late = []
    for i in range(n):
        md.add_exactly_one(used[i])
        v = md.new_int_var(0, H, f"l{i}")
        md.add(v >= end[i] - due(orders[i]))
        late.append(W[i] * v)
    md.minimize(sum(late))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 30
    s.parameters.num_workers = 8
    st = s.solve(md)
    assert st in (cp_model.OPTIMAL, cp_model.FEASIBLE), s.status_name(st)
    seqs = {}
    for m in looms:
        nxt = {i: j for (mm, i, j), v in lits.items() if mm == m and s.boolean_value(v)}
        seq, i = [], nxt.get(None)
        while i is not None:
            seq.append(i)
            i = nxt[i]
        seqs[m] = seq
    assert sorted(sum(seqs.values(), [])) == list(range(n))
    return seqs, s.status_name(st)

base = edd()
best, status = cpsat(base)
print("EDD   ", metrics(base))
print("CP-SAT", metrics(best), status)
