# Durum (en fazla 30 satır)
- Aktif kart: S3.3
- Son tamamlanan: S3.2 (Arıza senaryosu yeniden planlama motoru, API ve UI)
- Bekleyen karar: yok (ADR-001/002/003 kabul edildi; Faz 1 S5.2'ye ertelendi)
- Gerçek fabrika verisi: yok (pilotta S5.2'de alınacak; A aşaması demo verisiyle)
- Son test:
  - `.venv\Scripts\pytest.exe backend/tests -v` -> 37 passed (31.94s)
  - `.venv\Scripts\ruff.exe check backend` -> All checks passed!
  - `.venv\Scripts\mypy.exe --config-file backend/pyproject.toml backend/src` -> Success: no issues found in 20 source files
  - `frontend`: `npm run typecheck` (0 hata), `npm run test` (5 passed), `npm run build` (clean)
