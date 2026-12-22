# Railway kurulumu

## 1. Deploy edilecek dosyalar

- `main.py` — botun Railway giriş dosyası
- `requirements.txt` — gerekli iki Python paketi
- `Procfile` — yedek start komutu
- `.python-version` — Python 3.13.2

Başlatma komutu: `python main.py`

## 2. Railway Variables

Railway servisinin **Variables** bölümüne aşağıdakileri ekle:

```text
BOT_TOKEN=<yeni Telegram bot tokenı>
SEARCH_API_KEY=<yeni arama API keyi>
SEARCH_API_URL=http://212.80.7.210:20076
SEARCH_API_ENDPOINT=/one
ADMIN_IDS=8573809926
BOT_USERNAME=TeleStalkZERO_bot
CONTACT_ADMIN=@hackledin
API_CONNECT_TIMEOUT=15
API_TIMEOUT=90
API_TOTAL_TIMEOUT=300
API_RETRIES=4
API_MIN_INTERVAL=3.0
API_MAX_CONCURRENT=1
API_BACKOFF_BASE=5
API_BACKOFF_MAX=60
API_POLL_INTERVAL=5
API_POLL_MAX_WAIT=240
PROGRESS_INTERVAL=1.25
TELEGRAM_RETRIES=2
LOG_LEVEL=INFO
```

Token ve API keyi kaynak koda, GitHub'a veya bu dosyaya yazma.

## 3. Telegram Stars ve kullanıcı hakları

- Yeni kullanıcıya bir kez 1 ücretsiz sorgu hakkı verilir.
- Telegram içindeki dijital sorgu hakları yalnızca Telegram Stars (`XTR`) ile satılır.
- 2 başarılı arkadaş daveti karşılığında 1 sorgu hakkı eklenir.
- 30 günlük paket, Telegram invoice linki üzerinden `subscription_period=2592000` ile oluşturulur.
- Ödeme yalnızca `successful_payment` güncellemesi doğrulandıktan sonra hesaba yazılır; aynı ödeme
  `telegram_payment_charge_id` ile ikinci kez işlenmez.
- Admin panelinde ban/aç ve başarılı ödeme yapan kullanıcılar listesi bulunur.

## 4. SQLite kalıcılığı

Railway servisinde bir Volume oluşturup mount path olarak `/data` seç. Kod, Railway'in `RAILWAY_VOLUME_MOUNT_PATH` değişkenini otomatik kullanır. İstersen açıkça şu iki variable'ı da ekleyebilirsin:

```text
CYBERINTEL_DB=/data/cyberintel.db
CYBERINTEL_LOG=/data/tele_stalkzero.log
```

Volume olmazsa bot çalışır, fakat SQLite kullanıcı/bakiye verileri yeniden deploy sonrasında kalıcı olmaz.

## 5. Deploy

Railway CLI ile proje klasöründe:

```bash
railway login
railway link
railway up
```

Dashboard kullanıyorsan repository'yi bağla ve Service Settings > Start Command alanına `python main.py` yaz. Tek replica kullan; Telegram long polling aynı tokenla birden fazla replica açılırsa polling çakışması olur.

Gerekli Python paketleri yalnızca `pyTelegramBotAPI` ve `requests`.
