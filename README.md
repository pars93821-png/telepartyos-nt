# TeleStalkZERO

Telegram botu; Railway üzerinde tek bir worker servisi olarak çalışacak şekilde hazırlanmıştır.

## Yerel çalıştırma

1. `.env.example` dosyasını `.env` olarak kopyala.
2. `BOT_TOKEN` ve `SEARCH_API_KEY` değerlerini yerel `.env` dosyasına ekle.
3. Bağımlılıkları kur ve botu başlat:

```powershell
python -m pip install -r requirements.txt
python main.py
```

`.env` dosyası ve yerel veriler Git'e gönderilmez.

## Railway

- Başlatma komutu: `python main.py`
- `BOT_TOKEN` ve `SEARCH_API_KEY` değerlerini Railway Variables bölümüne ekle.
- SQLite verilerinin deploy'lar arasında korunması için `/data` mount path'li bir Volume oluştur.
- Telegram long polling kullandığı için tek replica çalıştır.

Ayrıntılı kurulum notları için [`RAILWAY_SETUP.md`](RAILWAY_SETUP.md) dosyasına bak.

## Arama komutları

Her arama türü kendi Telegram komutuyla da başlatılabilir. Komut tek başına
gönderilirse bot değeri ister; aynı satırda değerle de kullanılabilir:

- `/id`
- `/telegram`
- `/phone`
- `/fio`
- `/email`
- `/vin`
- `/plate`
- `/passport`
- `/snils`
- `/inn`
- `/vu`
- `/address`
- `/cadastral`
- `/ip`

Komutlar sağlayıcıya ayrı bir endpoint göndermez. OkoPanel V2.2 dokümanındaki
tekil `GET /one?query=...` akışı kullanılır; seçilen komut yalnızca sorgu
biçimini ve Telegram'daki servis etiketini belirler.
