# 03 — Üretim Planlama Optimizasyon Matematiksel Modeli

## 1. Problem tanımı

Problem, halı fabrikasındaki sipariş operasyonlarının uygun makinelere atanması ve zamanlanmasıdır. Bir siparişin rotası birden fazla operasyon içerebilir. Her operasyon yalnızca uyumlu makinelerde çalışabilir. Makinelerin çalışma takvimleri, bakım pencereleri, vardiyalar, kapasite ve malzeme kısıtları dikkate alınır.

Bu problem genel olarak **Flexible Job Shop Scheduling Problem (FJSP)** ve kapasite/teslim tarihi kısıtlarının birleşimidir.

MVP'de Google OR-Tools CP-SAT önerilir. CP-SAT zaman aralıkları, alternatif makineler ve mantıksal kısıtları modellemek için uygundur.

## 2. Kümeler ve indisler

- \(J\): Sipariş kalemleri.
- \(O_j\): Sipariş \(j\)'nin operasyonları.
- \(M\): Makineler.
- \(M_o \subseteq M\): Operasyon \(o\) için uygun makineler.
- \(R\): Malzemeler.
- \(T\): Planlama zaman ufku.
- \(K\): Makine çalışma takvimindeki uygun zaman pencereleri.

Her operasyon, bir sipariş kalemi ve rota adımıyla ilişkilidir.

## 3. Parametreler

- \(q_j\): Sipariş kaleminin planlanacak miktarı.
- \(q_j^{rem}\): Henüz üretilmemiş kalan miktar.
- \(d_j\): Siparişin teslim zamanı.
- \(p_{om}\): Operasyon \(o\)'nun makine \(m\)'de tahmini işlem süresi.
- \(s_{o,o',m}\): Makine \(m\)'de \(o\)'dan \(o'\)'ya geçiş hazırlık süresi.
- \(a_m\): Makinenin kullanılabilirlik takvimi.
- \(c_{om}\): Makine/operasyon kapasitesi.
- \(r_{jr}\): Sipariş birim miktarı başına malzeme \(r\) tüketimi.
- \(I_r\): Planlama başlangıcındaki kullanılabilir malzeme miktarı.
- \(w_T,w_C,w_E,w_U,w_S\): Amaç ağırlıkları.
- \(C^{late}_j\): Sipariş gecikme cezası katsayısı.
- \(E_{om}\): Operasyonun tahmini enerji tüketimi.

İşlem süresi, örneğin üretim miktarı / makine saatlik üretim hızı + hazırlık süresi olarak hesaplanabilir. Birim uyumluluğu zorunludur. Makine hızı ürün özelliklerine göre farklılaşabilir.

## 4. Karar değişkenleri

- \(x_{om} \in \{0,1\}\): Operasyon \(o\), makine \(m\)'ye atanırsa 1.
- \(S_o \ge 0\): Operasyon başlangıç zamanı.
- \(E_o \ge 0\): Operasyon bitiş zamanı.
- \(C_j \ge 0\): Sipariş kalemi tamamlanma zamanı.
- \(L_j \ge 0\): Sipariş gecikme süresi.
- \(y_{oo'm} \in \{0,1\}\): Aynı makinedeki iki operasyonun sıralama karar değişkeni (MILP gösteriminde).
- \(u_j \ge 0\): Planlanamayan veya ufuk sonrasına kalan miktar için opsiyonel değişken; MVP'de varsayılan olarak yasaklanmalı veya çok yüksek ceza almalıdır.

CP-SAT uygulamasında her operasyon için alternatif makineye bağlı optional interval değişkenleri kullanılabilir. Böylece makine seçimi ve çakışmama kısıtları doğal biçimde modellenir.

## 5. Amaç fonksiyonu

Birden fazla hedef tek bir ağırlıklı amaç fonksiyonunda birleştirilebilir:

\[
\min Z =
w_T \sum_{j \in J} C^{late}_j L_j
+ w_C \cdot Cost
+ w_E \cdot Energy
+ w_U \cdot Idle
+ w_S \cdot Setup
\]

Burada:
- \(L_j = \max(0, C_j-d_j)\)
- `Cost`: tahmini işçilik, makine ve fazla mesai maliyetleri.
- `Energy`: planlanan operasyonların tahmini enerji tüketimi.
- `Idle`: kullanılabilir zaman içindeki üretken olmayan makine zamanı.
- `Setup`: toplam hazırlık/değişim süresi.

**Önemli:** Ağırlıklar farklı birimlerdeki değerleri topladığı için normalize edilmeli veya TL cinsinden maliyetlere dönüştürülmelidir. Ağırlıklar üretim müdürüyle belirlenmeli; varsayılan değerler pilot veride kalibre edilmelidir.

Alternatif yaklaşım: Önce teslim tarihi ihlallerini minimize et, sonra aynı gecikme seviyesinde maliyet/enerji/makespan iyileştir. Bu leksikografik yaklaşım, teslimatın diğer hedeflerden daha öncelikli olduğu fabrikalarda daha anlaşılır olabilir.

## 6. Temel kısıtlar

### 6.1 Her operasyon tek uygun makineye atanır

\[
\sum_{m \in M_o} x_{om} = 1
\quad \forall o
\]

Kısmi üretim ve bölünebilir işler desteklenecekse bu kısıt miktar bazında yeniden modellenmelidir.

### 6.2 Operasyon süresi

Makineye atamaya göre süre değişebilir:

\[
E_o = S_o + \sum_{m \in M_o} p_{om}x_{om}
\]

CP-SAT'te her makine seçimi için optional interval kullanılır; interval boyutu ilgili makineye ait işlem süresidir.

### 6.3 Makine çakışmama

Aynı makineye atanan iki operasyon zaman olarak çakışamaz.

CP-SAT: Her makine için `AddNoOverlap(intervals_for_machine)`.

MILP'te büyük-\(M\) sıralama kısıtlarıyla modellenebilir; ancak büyük-\(M\) seçimi sayısal kararlılık açısından dikkat ister.

### 6.4 Operasyon önceliği

Aynı ürünün önceki operasyonu tamamlanmadan sonraki operasyon başlayamaz:

\[
S_{o_{k+1}} \ge E_{o_k} + wait_k
\]

`wait_k`, kuruma/soğuma/taşıma gibi zorunlu minimum bekleme süresidir.

### 6.5 Makine takvimi ve bakım

Operasyonlar makinenin çalışma penceresi dışında planlanmamalıdır. Bakım, arıza ve planlı duruş aralıkları makine takvimine blok interval olarak eklenir.

### 6.6 Vardiya ve çalışma süresi

İşlem bölünemiyorsa operasyon uygun vardiya penceresine tamamen sığmalıdır. İşlem bölünebiliyorsa kalan süre bir sonraki uygun vardiyaya taşınabilir; bu davranış ürün ve operasyon bazında tanımlanmalıdır.

MVP önerisi: Önce operasyonları kesintisiz interval kabul et. Gerçek üretim akışı vardiyalar arasında devam edebiliyorsa daha sonra preemption (bölünebilir iş) modeli ekle.

### 6.7 Teslim tarihi ve gecikme

\[
L_j \ge C_j - d_j,\quad L_j \ge 0
\]

Siparişin tamamlanma zamanı, sipariş kalemindeki tüm gerekli operasyonların bitiş zamanlarının en büyüğüdür.

### 6.8 Malzeme kısıtı

Basit MVP yaklaşımı: Sipariş planlanmadan önce gerekli malzemenin kullanılabilir olması gerekir.

\[
\sum_j q_j^{plan} r_{jr} \le I_r
\quad \forall r
\]

Bu yaklaşım zaman içinde gelecek malzeme girişlerini veya operasyon aşamasında tüketimi modellemez. İleri fazda zaman indeksli stok dengesi ve malzeme kullanılabilirlik zamanı eklenmelidir.

### 6.9 Sabitlenmiş işler

Başlamış veya tamamlanmış operasyonlar yeniden planlamada sabitlenmelidir. Devam eden operasyonun kalan süresi ve makine durumu güncel veriden alınmalıdır.

### 6.10 Kapasite

Makine kapasitesi, üretim hızı ve operasyon süresi üzerinden uygulanır. Kapasite birimi ile sipariş miktarının birimi aynı olmalı veya açık dönüşüm yapılmalıdır.

## 7. Halı üretimine özgü parametreler

Fabrikadan doğrulanması gereken olası parametreler:
- Halı eni ve boyu.
- Desen/kartela veya desen kodu.
- Hav yüksekliği.
- İplik türü ve numarası.
- Çözgü/atkı özellikleri.
- Renk değişimi ve makine ayar süresi.
- Makine tipi ve dokuma teknolojisi.
- Ürün başına m²/saat veya metre/saat hızı.
- Kenar, overlok, yıkama, kurutma ve paketleme adımlarının bulunup bulunmadığı.
- Üretim partisi minimum/maksimum büyüklüğü.

Bunlar her halı fabrikasında aynı değildir; gerçek rota ve parametreler saha keşfiyle alınmalıdır.

## 8. Dinamik yeniden planlama

Bir olay geldiğinde (makine arızası, acil sipariş, stok değişikliği):
1. Güncel durum snapshot'ı alınır.
2. Tamamlanmış ve devam eden işler sabitlenir.
3. Sadece henüz başlamamış işler yeniden planlanır.
4. Önceki plana göre değişiklik miktarı ölçülür.
5. Yeni plan taslak olarak sunulur.
6. Yetkili onayından sonra aktif plan yapılır.

Plan değişikliklerini azaltmak için amaç fonksiyonuna `plan deviation` cezası eklenebilir. Böylece sistem küçük bir iyileştirme için tüm çizelgeyi gereksiz yere değiştirmez.

## 9. Çözüm durumları

Arayüz aşağıdaki solver durumlarını ayırt etmelidir:
- `OPTIMAL`: Kanıtlanmış optimum bulundu.
- `FEASIBLE`: Uygulanabilir çözüm bulundu, optimum olduğu kanıtlanmadı.
- `INFEASIBLE`: Kısıtların tümünü karşılayan çözüm bulunamadı.
- `UNKNOWN`: Süre sınırı içinde sonuç alınamadı.
- `MODEL_INVALID`: Model veya veri hatalı.

`FEASIBLE` sonucu kullanıcıya optimum gibi gösterilmemelidir. Çözüm süresi, objective, best bound ve gap varsa kaydedilmelidir.

## 10. OR-Tools CP-SAT uygulama iskeleti

```python
from ortools.sat.python import cp_model

model = cp_model.CpModel()

# Her operasyon için:
# - start: başlangıç IntVar
# - end: bitiş IntVar
# - duration: dakika cinsinden tamsayı süre
# - alternatif makine başına optional interval
#
# Örnek:
horizon = 7 * 24 * 60
start = model.new_int_var(0, horizon, "start_op_1")
end = model.new_int_var(0, horizon, "end_op_1")
duration = 8 * 60

interval = model.new_interval_var(
    start, duration, end, "interval_op_1"
)

# Aynı makinedeki interval listesi:
machine_intervals = [interval]
model.add_no_overlap(machine_intervals)

# Gecikme değişkeni ve amaç:
due_minute = 2 * 24 * 60
late = model.new_int_var(0, horizon, "late_order_1")
model.add(late >= end - due_minute)

model.minimize(10 * late)

solver = cp_model.CpSolver()
solver.parameters.max_time_in_seconds = 10.0
status = solver.solve(model)

if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
    print("Start:", solver.value(start))
    print("End:", solver.value(end))
else:
    print("No feasible schedule:", solver.status_name(status))
```

Bu kod yalnızca tek operasyonlu öğretici iskelettir. Gerçek FJSP için alternatif makine seçimleri, optional interval'lar, operasyon önceliği, takvim ve diğer kısıtlar eklenmelidir.

## 11. Test senaryoları

1. Tek makine, tek sipariş: beklenen başlangıç/bitiş doğrulanır.
2. İki iş, tek makine: işler çakışmamalıdır.
3. İki uygun makine: solver uygun makineyi seçmelidir.
4. Bakım penceresi: bakım süresinde iş atanmamalıdır.
5. Operasyon rotası: sonraki adım önceki adım bitmeden başlamamalıdır.
6. Teslim tarihi: gecikme doğru hesaplanmalıdır.
7. Malzeme yetersizliği: plan infeasible olmalı veya açıkça kısmi plan raporlanmalıdır.
8. Yeniden planlama: tamamlanan işler yerinden oynatılmamalıdır.
9. Solver timeout: durum `UNKNOWN` veya `FEASIBLE` olarak doğru gösterilmelidir.
10. Birim dönüşümü: m², metre, adet ve kg karışıklığı engellenmelidir.

## 12. Modelleme uyarıları

- Gerçek üretim verisi olmadan tahmin edilen süreler güvenilir kabul edilmemelidir.
- İlk modelde tüm hedefleri aynı anda kusursuz optimize etmeye çalışma; önce uygulanabilir plan üret.
- Malzeme, vardiya ve rota kuralları saha ekibiyle doğrulanmalıdır.
- Ağırlıklı amaç fonksiyonunun etkisi senaryo testleriyle incelenmelidir.
- Çözümün uygulanabilir olması, üretim sahasında mutlaka uygulanacağı anlamına gelmez; plan onayı ve operatör geri bildirimi gerekir.
