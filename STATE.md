# Durum (en fazla 30 satır)
- Aktif kart: S2.1
- Son tamamlanan: S1.2 (demo CSV okuyucu + satır ve dosyalar arası doğrulama)
- Bekleyen karar: yok (ADR-001/002/003 kabul edildi; Faz 1 S5.2'ye ertelendi)
- Gerçek fabrika verisi: yok (pilotta S5.2'de alınacak; A aşaması demo verisiyle)
- Son test:
  - `.venv\Scripts\pytest.exe backend/tests -v` -> 15 passed (1.57s)
  - `.venv\Scripts\ruff.exe check backend` -> All checks passed!
  - `.venv\Scripts\mypy.exe --config-file backend/pyproject.toml backend/src` -> Success: no issues found in 11 source files
