# Faz 9 — Dinamik Yeniden Planlama

## Hedef
Üretim koşulları değiştiğinde kalan işleri tekrar optimize etmek ve plan değişikliklerini kontrollü sunmak.

## Olaylar
- Makine arızası.
- Planlı/plansız bakım.
- Acil sipariş.
- Hammadde gecikmesi veya stok düzeltmesi.
- Vardiya/personel değişikliği.
- Gerçek üretim hızının plandan sapması.

## Görevler
- [ ] Olay kayıt modelini oluştur.
- [ ] Yeniden planlama tetikleyicilerini tanımla.
- [ ] Tamamlanmış işleri sabitle.
- [ ] Devam eden işlerin kalan süresini hesapla.
- [ ] Kalan işleri solver'a gönder.
- [ ] Önceki plana göre değişiklik cezası ekle.
- [ ] Plan değişikliklerini görsel karşılaştır.
- [ ] Gecikme ve maliyet etkisini hesapla.
- [ ] Kullanıcı onayı olmadan aktif planı değiştirme.
- [ ] Olay ve karar geçmişini audit et.

## Kabul kriterleri
Bir makine arızası senaryosunda tamamlanan işler sabit kalmalı; kalan işler için yeni uygulanabilir plan üretilebilmeli ve değişiklik etkisi kullanıcıya gösterilmelidir.

## Kapanış
`docs/00_DEFINITION_OF_DONE.md` kapısını uygula.
