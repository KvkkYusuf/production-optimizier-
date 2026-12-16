# ADR-001: İş kuyruğu — Durum: Kabul edildi (2026-12-16)
- Karar: Dramatiq + Redis.
- Alternatifler: RQ (Windows'ta yerel worker kısıtlı), Celery (MVP için fazla geniş).
- Sonuç: İptal için DB'de bayrak tut; solver callback'i bayrağı görünce aramayı durdursun. Uzun süre çözüm gelmezse diye zaman sınırı zorunlu.
- Güvenlik: Redis yalnız iç ağda; mesajda yalnız run_id; worker yetkiyi DB'den yeniden kontrol eder.
- Performans: Worker eşzamanlılığı düşük başlar, ölçülür.
- Geri dönüş: Kuyruk tek bir arayüzün arkasında.
