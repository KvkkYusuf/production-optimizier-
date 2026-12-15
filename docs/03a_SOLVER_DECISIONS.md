# Solver kararları (03'ü netleştirir; fabrika ile doğrulanacak)
## Hız önceliği
1. `machine_capabilities` (ürün + operasyon)
2. `machine_capabilities` (yalnız operasyon veya yalnız ürün; ikisi de eşleşirse hata)
3. `product_operations.standard_rate_per_hour`
`machines.capacity_per_hour` yalnız bilgi amaçlıdır. Hiçbiri yoksa: doğrulama hatası.
Süre = miktar / (hız × efficiency_factor); birimler eşleşmeli; yukarı yuvarla.
## Hazırlık süresi
`setup_transitions` > `machine_capabilities.setup_time_minutes` > `product_operations.fixed_setup_minutes`.
Şemadaki DEFAULT 0 "bilinmiyor" ile "hazırlık yok"u ayıramaz: içe aktarmada boş alanı reddet.
Sıraya bağlı hazırlık için makine başına `AddCircuit`; önce sabit süre, sonra geçiş matrisi.
## Vardiyayı aşan iş
"Kesintisiz ve tek vardiyaya sığmalı" kuralı uzun işleri çözümsüz bırakır.
Öneri: iş vardiya sonunda duraklar, sonraki vardiyada sürer (`spikes/calendar_spike.py`).
Fabrika bölmeye izin vermiyorsa işi partilere ayır. Spike tek makine/tek takvimdir; ölçek testi K4.3'te.
## MVP amaç fonksiyonu
Sırayla: (1) ağırlıklı gecikme, (2) makespan. Enerji/maliyet, verisi ve şema alanı olmadan eklenmez.
## Malzeme
Yetersiz malzemede siparişi solver'a vermeden engelle ve listele.
