# ADR-002: Oturum — Durum: Kabul edildi (2026-12-16)
- Karar: PostgreSQL'de saklanan sunucu oturumu (`sessions`), HttpOnly+Secure+SameSite çerez, CSRF token, Argon2id.
- Alternatif: JWT access + rotating refresh (iptal ve yönetim daha karmaşık).
- Güvenlik: Token yalnız hash olarak saklanır; çıkışta iptal edilir; login rate limit.
- Performans: İstek başına indeksli tek sorgu.
- Geri dönüş: Auth modülü içinde değiştirilebilir.
