# BIST Tarama Sistemi — Web Uygulaması

## 4 Tarama Bir Arada
- 💎 **VCP** — Mark Minervini Volatilite Daralma Kırılımı
- 📦 **Build Up** — Bollinger Squeeze + Hacim Azalma Kırılımı
- 🛑 **Stopping Volume** — Wyckoff Satış Durdurma (Dip Dönüş)
- 🚀 **Düşen Trend Kırılımı** — Yiğit HOCA Trend Algoritması
- 📊 **RSI Tarama** — RSI + SMA Kesişim Filtresi
- ⚡ **Volume Spike** — Çok Kriterli Hacim Analizi (Telegram ile)

---

## Yerel Kurulum

```bash
# 1. Gerekli kütüphaneleri kur
pip install flask
pip install git+https://github.com/rongardF/tvdatafeed
pip install tradingview-screener==2.5.0
pip install ta pandas numpy requests pytz

# 2. Uygulamayı başlat
python app.py

# 3. Tarayıcıyı aç
# http://localhost:5000
```

---

## Web'e Deploy Etme (Heroku)

```bash
# Procfile oluştur (zaten var)
echo "web: gunicorn app:app" > Procfile
pip install gunicorn
heroku create bist-tarama
git init && git add . && git commit -m "init"
heroku git:remote -a bist-tarama
git push heroku main
```

## Web'e Deploy Etme (Railway)

1. [railway.app](https://railway.app) → New Project → Deploy from GitHub
2. Bu klasörü GitHub'a yükle
3. Environment variable ekle: `PORT=5000`
4. Deploy!

## Web'e Deploy Etme (Render)

1. [render.com](https://render.com) → New Web Service
2. GitHub reposunu bağla
3. Build Command: `pip install -r requirements.txt`
4. Start Command: `gunicorn app:app`
5. Deploy!

---

## Kullanım

1. Sayfayı açtığınızda sistem otomatik olarak BIST hisse listesini yükler (~500 hisse)
2. Soldaki panelden tarama tipini ve ayarları seçin
3. **▶ TARAMAYI BAŞLAT** butonuna tıklayın
4. Gerçek zamanlı ilerleme çubuğu ve log konsolundan takip edin
5. Sonuçlar tabloda skor sırasıyla listelenir
6. **↓ CSV OLARAK İNDİR** ile sonuçları Excel'e aktarın

---

## Notlar

- TradingView API kullanılır (ücretsiz, kayıt gerektirmez)
- Her tarama 500+ hisse için 5-15 dakika sürer
- Telegram bildirimleri sadece Volume Spike taramasında çalışır
- Günlük periyot için en güvenilir sonuçlar alınır
