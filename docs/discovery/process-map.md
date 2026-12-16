# Faz 1 — Üretim Akış Şeması (Süreç Haritası Şablonu)

> [!IMPORTANT]
> Bu belge fabrika saha keşfi için hazırlanmış şablondur. İçindeki tüm istasyon, süre ve makine grupları gerçek fabrika teyidi alınana kadar **[FABRİKA TEYİDİ BEKLENİYOR]** durumundadır; sentetik demo verileri gerçek fabrika ölçümü olarak kullanılamaz.

## 1. Yüksek Seviye Üretim Akışı (Teyit Edilecek İskelet)

```mermaid
flowchart LR
  H["Hammadde / İplik Hazırlık\n[TEYİT BEKLENİYOR]"] --> D["Dokuma / Tufting\n[TEYİT BEKLENİYOR]"]
  D --> A["Arka Kaplama / Lateks / Kurutma\n[TEYİT BEKLENİYOR]"]
  A --> K["Kesim / Overlok / Saçak\n[TEYİT BEKLENİYOR]"]
  K --> KK["Kalite Kontrol & Paketleme\n[TEYİT BEKLENİYOR]"]
```

## 2. Operasyon Aşamaları, Bekleme ve Darboğaz Gözlem Tablosu

| Sıra | Operasyon Kodu | Makine Grubu | Hız Birimi (`m²/sa`, `adet/sa` vb.) | Sabit Hazırlık / Geçiş Süresi | Operasyonlar Arası Min. Bekleme / Kuruma (`dk`) | Darboğaz mı? | Veri Sahibi & Teyit (`verified`) |
|---|---|---|---|---|---|---|---|
| 1 | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[ ] Evet / [ ] Hayır` | `[FABRİKA TEYİDİ BEKLENİYOR]` |
| 2 | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[ ] Evet / [ ] Hayır` | `[FABRİKA TEYİDİ BEKLENİYOR]` |
| 3 | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[TEYİT BEKLENİYOR]` | `[ ] Evet / [ ] Hayır` | `[FABRİKA TEYİDİ BEKLENİYOR]` |

## 3. Fire, Yeniden İşleme ve Kısmi Teslim Kuralları
- **Fire kayıt noktası ve kodu**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Yeniden işleme (rework) rotası var mı?**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Kısmi lot / kısmi sipariş teslim kuralı**: `[FABRİKA TEYİDİ BEKLENİYOR]`
- **Hammadde / iplik ikamesi onayı**: `[FABRİKA TEYİDİ BEKLENİYOR]`

## 4. Fabrika Onay Kaydı (`S5.2`)
- **Üretim Müdürü**: `....................` | Tarih / İmza: `....................`
- **Planlama Sorumlusu**: `....................` | Tarih / İmza: `....................`
