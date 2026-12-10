# EkranKontrol

Windows için geliştirilmiş çoklu monitör ekran karartma, katı tuş kilidi ve otomatik PC kapatma / güç kontrol uygulaması.

## Özellikler

- **Tek Tuşla Çoklu Monitör Karartma:** Belirlediğiniz tuşa veya tuş kombinasyonuna (varsayılan `F9`) basınca bağlı tüm monitörler aynı anda kararır.
- **Katı Kilit Modu:** Ekranlar karartıldığında fare tıklamaları, `Esc`, `Win`, `Alt+Tab`, `Alt+F4` gibi tuşlarla ekran açılmaz; yalnızca belirlediğiniz **aynı tuşa tekrar basıldığında** açılır.
- **Karartma Ekstraları:** İmleç gizleme, ayarlanabilir siyahlık opaklığı (%40–%100), kararınca sesi otomatik kapatıp açılınca eski haline döndürme, hareketsizlikte otomatik karartma.
- **Otomatik Kapatma & Zamanlayıcı:**
  - **Saat Ayarı:** Örn. `02:30` (saat geçtiyse otomatik yarına kurar, istenirse her gün tekrarlar).
  - **Geri Sayım:** Örn. `45 dakika` veya `2 saat` sonra.
  - **Eylemler:** Bilgisayarı Kapat, Yeniden Başlat, Uyku Modu, Hazırda Beklet, Bilgisayarı Kilitle, Sadece Ekranları Karart.
  - **60 Saniye Öncesi Uyarı:** İşlem öncesi `+15 dk Ertele` / `İptal Et` penceresi.
- **PC Araçları:**
  - **Uyanık Tut (Caffeine):** İndirme/render sırasında PC'nin uyumasını engeller (süresiz veya 1/2/4 saat).
  - **Hızlı Kontroller:** Tek tıkla kilitleme, monitör DPMS güç kapatma, uyku modu, ses kapatma/açma.
  - **Ek Global Kısayollar:** Bilgisayarı kilitleme ve ses kapatma için ek kısayollar.
  - **Canlı Sistem Özeti:** CPU, RAM, açık kalma süresi ve son girdi boşta süresi.
- **Sistem Tepsisi & Başlangıç:** Kapatınca tepsiye küçültme, Windows açılışında otomatik başlatma, tüm ayarların `config.json` dosyasında saklanması.

## Kurulum

Windows’ta Python 3.10 veya üzeri gerekir.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Çalıştırma

- **Penceresiz (Önerilen):** `Baslat.vbs` dosyasına çift tıklayın.
- **Komut Satırından:** `Baslat.bat` dosyasını çalıştırın veya:
  ```powershell
  .\.venv\Scripts\python.exe run.py
  ```

## Testler

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
