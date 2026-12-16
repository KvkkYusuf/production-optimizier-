# Durum (en fazla 30 satır)
- Aktif kart: S3.2
- Son tamamlanan: S3.1 (Demo API + React/TS Gantt ve EDD vs CP-SAT karşılaştırma ekranı)
- Bekleyen karar: yok (ADR-001/002/003 kabul edildi; Faz 1 S5.2'ye ertelendi)
- Gerçek fabrika verisi: yok (pilotta S5.2'de alınacak; A aşaması demo verisiyle)
- Son test:
  - `.venv\Scripts\pytest.exe backend/tests -v` -> 33 passed (16.62s)
  - `.venv\Scripts\ruff.exe check backend` -> All checks passed!
  - `.venv\Scripts\mypy.exe --config-file backend/pyproject.toml backend/src` -> Success: no issues found in 19 source files
  - `frontend`: `npm run typecheck` (0 hata), `npm run test` (4 passed), `npm run build` (clean)
