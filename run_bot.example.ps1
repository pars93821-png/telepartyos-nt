# 1) Önce token/key'i bu PowerShell oturumunda tanımla.
# Gerçek değerleri dosyaya yazma; token'ı BotFather'dan yenile.
$env:BOT_TOKEN = "BURAYA_YENI_BOT_TOKEN"
$env:SEARCH_API_KEY = "BURAYA_YENI_SEARCH_API_KEY"

# İsteğe bağlı ayarlar
$env:API_MIN_INTERVAL = "1.0"       # iki arama API isteği arası minimum saniye
$env:API_MAX_CONCURRENT = "3"       # aynı anda en fazla API isteği
$env:API_TIMEOUT = "45"             # ilk API isteğinin okuma timeout'u
$env:API_TOTAL_TIMEOUT = "180"       # pending + result polling toplam süresi
$env:API_POLL_INTERVAL = "3"         # result endpointini kontrol aralığı
$env:API_POLL_MAX_WAIT = "120"       # pending sonucu için maksimum bekleme
$env:PROGRESS_INTERVAL = "1.25"     # Telegram progress edit aralığı

python "C:\Users\berka\Downloads\deepseek_python_20261212_c66a72.py"
