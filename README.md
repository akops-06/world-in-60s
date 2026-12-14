# Daily News Reels Bot

Her Reel'de dünya çapında önemli TEK bir haberi ~60 saniyede anlatır (@globe60sec).
Haberi kendisi araştırır, İngilizce seslendirir, dikey videoyu üretir ve Instagram'a atar.
Günde 1 veya 2 Reel (`REELS_PER_DAY`). Son haberleri `data/history.json`'da tutar, tekrar etmez.
GitHub Actions üzerinde, sunucu gerektirmeden çalışır.

## Nasıl çalışır

1. **Araştırma** (`bot/research.py`): Claude Opus 5.5 web search ile son 24 saatin
   en önemli küresel haberini seçer, büyük ajanslardan (Reuters, AP, BBC...) doğrular.
2. **Senaryo**: ~150 kelimelik metin: ilk 2 saniyede dikkat çeken hook, 4-5 bölüm, kapanış.
3. **Seslendirme** (`bot/tts.py`): Varsayılan Microsoft Edge TTS (ücretsiz). `ELEVENLABS_API_KEY`
   girilirse ElevenLabs (daha insansı). ElevenLabs kotası biterse otomatik Edge TTS'e düşer.
4. **Görseller** (`bot/images.py`): Her bölüm için habere uygun fotoğraf. Önce Wikimedia Commons
   (sadece ticari kullanıma izin veren lisanslar: Public domain, CC0, CC BY, CC BY-SA), NASA arşivi
   (uzay haberlerinde önce bu), yoksa Pexels
   (`PEXELS_API_KEY` opsiyonel). Sadece gerçek fotoğraflar, çizim/üretilmiş görsel yok. Fotoğraf sahipleri caption'a yazılır.
5. **Video** (`bot/video.py`): 1080x1920, fotoğraf üzerinde yavaş zoom (Ken Burns), altyazı, ilerleme çubuğu.
6. **Yayın** (`bot/instagram.py`): Instagram Graph API resumable upload ile Reel
   olarak paylaşılır.

Her çalıştırmanın çıktısı (video, caption, araştırma notları) Actions sayfasında
artifact olarak 14 gün saklanır.

## Kurulum

### 1. Anthropic API key
[console.anthropic.com](https://console.anthropic.com) → API Keys → yeni key.

### 2. Instagram
- Instagram hesabı **Business** veya **Creator** olmalı ve bir **Facebook Page**'e bağlı olmalı.
- [developers.facebook.com](https://developers.facebook.com) → yeni App (Business tipi) →
  *Instagram* ürününü ekle (Facebook Login for Business).
- İzinler: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`.
- Token: Business Manager'da bir **System User** oluşturup token almak en iyisi (süresi dolmaz).
  Alternatif: Graph API Explorer'dan long-lived user token (60 günde bir yenilenmeli).
- Bot token türünü kendisi anlar: `EAA…` (Facebook/System User) → graph.facebook.com + dosya upload, repo private kalabilir. `IG…` (Instagram Login) → graph.instagram.com, repo public olmalı.
- `IG_USER_ID`: Graph API Explorer'da `me/accounts?fields=instagram_business_account` ile bulunur.

### 3. GitHub repo ayarları
**Settings → Secrets and variables → Actions**

| Tür | İsim | Değer |
|---|---|---|
| Secret | `ANTHROPIC_API_KEY` | Anthropic key |
| Secret | `IG_USER_ID` | Instagram business account id |
| Secret | `IG_ACCESS_TOKEN` | Graph API token |
| Variable | `PUBLISH` | `true` olunca Instagram'a atar, değilse sadece video üretir |
| Secret | `PEXELS_API_KEY` | (opsiyonel, ücretsiz) Commons'ta fotoğraf bulunamazsa stok fotoğraf |
| Variable | `REELS_PER_DAY` | `2` (varsayılan, 16:00 + 02:00 TR) veya `1`. Pazar 22:00 TR haftalık özet. |
| Variable | `PUBLISH` | `true` olunca zamanlanmış paylaşımlar başlar. Yoksa otomatik hiçbir şey çalışmaz. |
| Variable | `BRAND` | (opsiyonel) Videodaki marka, varsayılan `GLOBE 60` |
| Variable | `IG_HANDLE` | (opsiyonel) Bitiş ekranındaki hesap, varsayılan `@globe60sec` |
| Variable | `TTS_VOICE` | (opsiyonel) Örn. `en-US-AndrewNeural`, `en-GB-RyanNeural` |
| Secret | `ELEVENLABS_API_KEY` | (opsiyonel) Girilirse ses ElevenLabs ile yapılır (daha doğal) |
| Variable | `ELEVENLABS_VOICE_ID` | (opsiyonel) ElevenLabs ses kimliği |

### 4. Test
Actions → *Daily news Reel* → **Run workflow** (publish boş bırak) → artifact'ten
videoyu indir, kontrol et. Beğenince `PUBLISH=true` yap.

## Lokal çalıştırma

```bash
pip install -r requirements.txt   # + ffmpeg
export ANTHROPIC_API_KEY=...
python -m bot.main                                     # tam akış
python -m bot.main --script examples/sample-script.json  # araştırmasız, örnek senaryodan video
```

## Maliyet (yaklaşık)
Reel başına Claude API ~$0.30-0.60 (web search dahil); günde 1 Reel ≈ ayda $10-18. TTS, GitHub Actions
(private repo'da aylık 2000 dk ücretsiz) ve Instagram API ücretsiz.
