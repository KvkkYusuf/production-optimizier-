# İnceleme Raporu (12.12.2026)

## Genel
36 dosyalık bir planlama paketi; uygulama kodu henüz yok. Güçlü yanlar: net kapsam sınırı (PLC'ye yazma yok), insan onayı,
güvenlik/test kapıları, "veri uydurma" kuralı.

## Kritik bulgular
| # | Bulgu | Kanıt | Durum |
|---|---|---|---|
| 1 | A şirketinin siparişi/makinesi B şirketinin tesisine bağlanabiliyor | PostgreSQL testinde kayıt kabul edildi | 02a ile reddediliyor (test edildi) |
| 2 | Tesiste birden fazla aktif plan olabiliyor | Aynı test | 02a ile engellendi (test edildi) |
| 3 | Ürünsüz ve operasyonsuz makine yetkinliği kaydedilebiliyor | Aynı test | 02a ile engellendi (test edildi) |
| 4 | Güvenlik kuralı tesis yetkisi istiyor, şemada kullanıcı-tesis ilişkisi ve oturum tablosu yok | Şema incelemesi | user_sites, sessions eklendi |
| 5 | Vardiyaya sığmayan işler planlanamaz | 03 §6.6 | 03a kararı + spike (çalıştırıldı) |
| 6 | Hız 3 yerde, hazırlık süresi 2 yerde; öncelik tanımsız | Şema ve model | 03a'da tanımlandı |

## Orta
- Skill dosyalarında YAML frontmatter (description) yoktu; Antigravity skill seçimini buna göre yapar. Eklendi.
- Makine grubu, geçiş süresi matrisi, makine-vardiya, tatil, import/idempotency tabloları eksikti. Eklendi.
- README "veri doğrulanmadan kodlama" derken faz dosyaları sentetik veriye izin veriyordu. Netleştirildi.
- Kuyruk ADR'si isteniyor ama yoktu. ADR-001/002 "Önerildi" olarak eklendi.
- Amaç fonksiyonu enerji/maliyet içeriyor, şemada maliyet verisi yok. MVP hedefi sadeleştirildi.

## Açık kalanlar (kartlarda ele alınmalı)
- 02a yalnız sipariş, makine ve user_sites için tenant bağını zorlar. Diğer ilişkiler (ürün, malzeme, yetkinlik, plan ataması)
  için servis kontrolü + test veya RLS gerekir (K2.4).
- API taslağında logout, kullanıcı/tesis yönetimi, müşteri, BOM, rota, yetkinlik ve run iptal uçları eksik.
- Sipariş müşterisi yalnız metin alanı; fazla üretim (completed > quantity) şemada yasak. Fabrikaya sorulmalı.
- KVKK, yedekleme hedefleri (RPO/RTO) ve saklama süreleri belirlenmemiş.
- docs altında iki adet 04 ve iki adet 05 numaralı dosya var (işlevsel sorun değil).
- docker-compose bu incelemede çalıştırılmadı.

## Token tasarrufu
10 faz dosyasındaki tekrar eden protokol/kapı bloğu tek dosyaya alındı; performans kuralı sürekli yüklenmiyor;
her görev yalnız kartındaki dosyaları okuyor.
