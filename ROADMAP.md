# Uygulama Roadmap (satış odaklı: önce demo, sonra pilot)

## Kullanım (her kart = yeni sohbet)
Prompt: `STATE.md ve ROADMAP.md'de S?.? kartını oku. Yalnız "Oku" listesini aç. Önce en fazla 8 satır plan ver, onayımı bekle. Sonra uygula, testi çalıştır, STATE.md'yi güncelle.`
Kural: bir kart, bir commit.

Kısaltma: TR=docs/01, DB=docs/02 + 02a, OPT=docs/03 + 03a, SEC=docs/04_SECURITY_BASELINE, Pn=phases/PHASE_0n. Demo sınırları: docs/adr/ADR-003.

## A — Demo
| ID | İş | Oku | Bitti sayılır |
|---|---|---|---|
| S1.1 | Git, iskelet, test, takvim spike'ı | P2, spikes | Test komutu yeşil |
| S1.2 | Demo CSV okuyucu + doğrulama | data/demo | Hatalı satır açıkça raporlanır |
| S2.1 | Basit planlayıcı: teslim tarihine göre (EDD) | OPT, data/demo/README | Çakışmasız plan |
| S2.2 | CP-SAT: atama, öncelik, takvim, geçiş süresi | OPT §4-6, 03a | Küçük fixture'lar geçer |
| S2.3 | EDD ile CP-SAT karşılaştırması | TR §8 | Aynı veri ve kurallar; gecikme, hazırlık, makespan |
| S3.1 | Gantt + karşılaştırma ekranı | P5, rules/06 | "Demo verisi" etiketi görünür |
| S3.2 | Arıza senaryosu: kalan işi yeniden planla | P9, downtime.csv | Biten iş yerinde kalır |
| S3.3 | 5 dakikalık satış senaryosu | data/demo/README | Kesintisiz prova |

## B — Pilot hazırlığı (gerçek veri girmeden önce zorunlu)
| S4.1 | PostgreSQL migration (02 + 02a) | DB | Upgrade/downgrade temiz |
| S4.2 | Login, rol, tesis yetkisi, audit | ADR-002, SEC §3 | Çapraz tenant testleri |
| S4.3 | Excel/CSV yükleme sihirbazı | SEC §6, TR FR-13 | Ön izleme + satır hataları |
| S4.4 | Plan onayı ve sürüm | TR FR-09 | Tek aktif plan |
| S4.5 | Gizlilik (KVKK), veri sözleşmesi, yedekten dönüş | SEC §4, rules/10 | Kontrol listesi tamam |

## C — Pilot
R1 RC1 geliştirme dalı CI geçmiş durumda. R2 güvenlik/güvenilirlik kanıtları: `docs/release/R2_ACCEPTANCE.md`; R3 yük/performance kanıtları: `docs/release/R3_ACCEPTANCE.md`. S5.2–S5.3 kapıları açık.

R1 teknik kabul kapısı: S5.1 görüşmeleri devam edebilir; gerçek veriye/pilota geçmeden kalite, snapshot, güvenlik ve bütünleşik test kapıları doğrulanır. R2/R3 saha yükü, TLS dağıtımı, yedekleme ve operasyon kabulü `S5.2–S5.3` ön koşullarıdır.
| S5.1 | Pilot fabrika bul, demo göster | - | Yazılı pilot anlaşması |
| S5.2 | Gerçek rota, hız, geçiş, vardiya al | P1, data/templates | Fabrika onayı (verified) |
| S5.3 | Öneri modunda pilot, baz KPI ile kıyas | P10, TR §8 | Ölçüm yöntemiyle rapor |

S5.1 görüşmelerine S3.3 biter bitmez başla.

## Pilottan sonra
Stok/BOM (P3), gerçekleşen üretim (P6), ML (P7), salt okunur entegrasyon (P8).
