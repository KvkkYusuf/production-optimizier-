"""Vardiya sınırında duraklayan iş: CP-SAT denemesi (ürün kodu değil). Gerekli: pip install ortools"""
from ortools.sat.python import cp_model

SLOT_H, DAYS, SHIFT = 1, 5, range(8, 16)          # tek vardiya 08-16
HORIZON = 24 * DAYS
working = [t % 24 in SHIFT for t in range(HORIZON)]

def end_table(work):
    """table[s] = s'de başlayan, `work` çalışma saati süren işin bitişi (yoksa HORIZON+1)."""
    table = []
    for s in range(HORIZON):
        left, t = work, s
        while left and t < HORIZON:
            left -= working[t]
            t += 1
        table.append(t if working[s] and not left else HORIZON + 1)
    return table

m = cp_model.CpModel()
intervals, ends = [], []
for i, work in enumerate((12, 6)):                 # 12 saatlik iş 8 saatlik vardiyaya sığmaz
    s = m.new_int_var(0, HORIZON - 1, f"s{i}")
    e = m.new_int_var(0, HORIZON, f"e{i}")         # HORIZON+1 alan dışı: geçersiz başlangıç elenir
    d = m.new_int_var(work, HORIZON, f"d{i}")
    m.add_element(s, end_table(work), e)
    intervals.append(m.new_interval_var(s, d, e, f"i{i}"))
    ends.append(e)
m.add_no_overlap(intervals)
span = m.new_int_var(0, HORIZON, "span")
m.add_max_equality(span, ends)
m.minimize(span)
solver = cp_model.CpSolver()
solver.parameters.max_time_in_seconds = 10
status = solver.solve(m)
assert status == cp_model.OPTIMAL
# 18 çalışma saati = 2 tam gün + 2 saat -> 3. gün 10:00
assert solver.value(span) == 58, solver.value(span)
print("OK makespan (saat):", solver.value(span))
