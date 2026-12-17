# Prompt: diskusi pilihan sumber suara untuk panel Voiceover vfast

Salin semua di bawah garis ke sesi chat baru (folder kerja `C:\vfast`).

---

Ini sesi **diskusi**, bukan implementasi. Jangan ubah kode, jangan commit, jangan panggil API berbayar.
Jangan pernah membaca, mencetak atau menyimpan API key (cukup cek ada/tidak sebagai boolean).

## Tujuan diskusi

Saya ingin memutuskan sumber suara untuk voiceover video kursus saya. Bandingkan empat pilihan:

1. **ElevenLabs API** (yang sudah dibangun di vfast).
2. **API TTS lain** selain ElevenLabs (cari kandidat yang bagus untuk bahasa Indonesia).
3. **edge-tts** (yang saya sebut "lokal").
4. **Rekam suara manual** (suara saya sendiri).

Boleh juga kombinasi, misalnya engine bisa dipilih per video.

Hasil yang saya harapkan:
- Tabel perbandingan.
- Rekomendasi dengan alasan.
- Keputusan yang saya setujui.
- Kalau keputusannya mengubah arsitektur: rencana fase singkat (file, fungsi, tes). Belum dikerjakan.

Untuk harga, kuota, lisensi, daftar suara dan endpoint: **cek sumber resmi terbaru di web** dan tulis tanggal
ceknya. Jangan dari ingatan. Tandai jelas mana yang terverifikasi dan mana yang dugaan.

## Baca dulu

- `CLAUDE.md`. Aturan memory: hanya tiga file di `memory/`, topik di `memory/memories/`, timestamp dari
  perintah `date`, `## Change log`.
- `memory/MEMORY.md`, `memory/todo-list.md`, `memory/status.md`.
- `memory/memories/voiceover-panel.md`, terutama:
  - "Why"
  - "Decisions"
  - "Phase 4b result" (fakta panggilan live)
  - **"Architecture (as built)"** (lapisan kode dan batas yang spesifik ElevenLabs)
  - "Phases"
- Kode bila perlu: `gui/core/voiceover.py` (1375 baris) dan `gui/panels/voiceover.py` (1205 baris).
- Bila menyentuh rekam manual: `memory/memories/screen-record.md` dan `memory/memories/denoise-voice-presets.md`.

## Konteks

**Pemakaian**
- Channel YouTube "Dosen BerARTi": pelajaran ARTi berupa **rekaman layar**, ±55 menit per rekaman mentah.
- Contoh file: `D:\dosenberarti\arti-framework\record_*\*_cut.mp4` (1366x768, 30 fps).
- Alur kerja:
  1. Rekam layar.
  2. Potong dan percepat bagian tertentu di panel Cut & Speed vfast.
  3. Audio asli selalu dibuang (keputusan D22).
  4. Isi narasi per **cue**: titik mulai plus teks.
- Rencana awal: suaranya **bukan** suara saya, tapi hasil generate ElevenLabs. Pilihan "rekam manual" berarti
  premis ini sedang dipertanyakan.
- Bahasa: **Indonesia**. Kemungkinan video dimonetisasi, jadi **hak pakai komersial** penting untuk tiap opsi.

**Yang sudah dibangun di vfast** (fase 0-4 dari 7, belum di-commit, suite 328 tes OK)
- Panel Voiceover:
  - Daftar cue dengan Start/End yang bisa diambil dari playhead mpv.
  - **Budget teks live**: kata yang muat di slot, dihitung dari words/s yang dikalibrasi per voice|model.
  - Timeline zoom dengan blok cue.
  - Generate changed / Generate satu cue / Stop.
  - **Preview sinkron di mpv**: satu track FLAC seluruh timeline, dipasang lewat IPC.
  - Render ke `<video>_vo.mp4`: video di-copy, AAC, panjang persis sama dengan video.
- Per video:
  - Spec `<video>.voiceover.json`.
  - Cache klip `<video>.voiceover/<hash>.mp3`. Hash yang sama dipakai ulang tanpa panggilan API.
- **Bagian yang netral terhadap engine**:
  - Spec, slot, budget, kalibrasi.
  - Status klip: none/ok/stale/missing.
  - Rencana generate, cache.
  - Penyusunan audio: `timeline_segments`, `build_timeline_audio` (berpotongan per 60 segmen), render, preview.
  - Timeline.
- **Bagian yang spesifik ElevenLabs**: `ElevenLabsClient`:
  - `synthesize` ke `/v1/text-to-speech/{voice}/with-timestamps`. Hasilnya audio, `speech_end` dari alignment,
    `request_id`, dan `chars` dari header `character-cost`.
  - `list_models`, `list_voices`.
  - `ModelInfo` (batas karakter, cost multiplier), `VoiceInfo`.
  - `request_context`: stitching `previous/next_request_ids`, hanya antar klip model yang sama, maksimal 3.
  - Field `voice_settings`: stability, similarity_boost, style, use_speaker_boost, speed 0.7-1.2.
  - `language_code` (tidak untuk `eleven_multilingual_v2`).
  - Pesan `MISSING_KEY` / `PERMISSION_HINT`.
- Titik masuk ke engine: `produce_clip(client, video, spec, index)`. Itu satu-satunya tempat
  `client.synthesize` dipanggil; `client=None` berarti hanya memakai cache.
- Engine lain perlu menghasilkan:
  - file audio per cue (durasi diukur dengan ffprobe);
  - opsional `speech_end`;
  - kunci cache yang memuat semua hal yang mengubah suara.
- Preferensi teknis:
  - Tanpa dependency baru bila bisa (klien sekarang memakai `urllib` stdlib).
  - Aplikasi dikemas untuk Windows (lihat `memory/memories/packaging.md`).
  - Thread worker tidak menyentuh Tk; hasil dikirim lewat antrean.

**Fakta ElevenLabs yang sudah diukur** (2026-12-17)
- Paket **gratis**. Sisa kredit sekitar 7000 sebelum tes; satu panggilan memakai 31 kredit (belum dicek ulang).
- Key saya **hanya untuk TTS**: `/v2/voices`, `/v1/models` dan `/v1/user` menjawab 401 `missing_permissions`.
- Kalimat 39 karakter ditagih `character-cost: 31`. Latensi sekitar 4,1 s.
- Alignment per karakter ada. Akhir alignment = durasi file, jadi tidak ada hening di ujung.
- Suara yang tersimpan:
  - **Rangga** `l1FjJwf8jTSP0CPaY9tW` (suara library; batasan paket gratis untuk suara library belum dicek).
  - George (premade) dipakai untuk tes.
- Model default `eleven_multilingual_v2`. Model bisa diganti per video (D21).
- Belum diverifikasi:
  - Stitching dengan API sungguhan.
  - Hak komersial paket gratis (atribusi?).
  - Kualitas bahasa Indonesia (belum saya dengar dengan teliti).

**Hal yang perlu dihitung atau dicek dalam diskusi**
- **Biaya per video.** Contoh asumsi kasar, belum diukur: narasi mengisi sekitar 60 % dari 55 menit pada
  2,5 kata/s ≈ 5000 kata ≈ 30-35 ribu karakter.
  - Hitung untuk tiap opsi dan tiap paket.
  - Hitung juga biaya regenerate: teks diedit dan klip dibuat ulang.
- **edge-tts**:
  - Apakah benar "lokal"? Setahu saya ia memanggil layanan online Microsoft. Verifikasi.
  - Status resmi/ToS dan risikonya untuk video yang dimonetisasi.
  - Suara id-ID yang tersedia.
  - Apakah ada word boundary untuk `speech_end`.
  - Kontrol kecepatan.
  - Dependency Python dan dampaknya ke packaging.
- **TTS lokal yang benar-benar offline** (misalnya Piper, Coqui/XTTS, model lain): kualitas bahasa Indonesia,
  ukuran, GPU/CPU, lisensi. Ini mungkin opsi kelima yang perlu masuk tabel.
- **API lain**: Azure Speech, Google Cloud TTS, OpenAI TTS dan lainnya. Bandingkan:
  - kualitas id-ID;
  - harga per juta karakter dan kuota gratis;
  - timestamps/alignment;
  - kontrol speed;
  - konsistensi suara antar cue;
  - lisensi komersial.
- **Rekam manual**:
  - Bagaimana cocok dengan alur cue: rekam per cue di panel (tombol rekam per cue, slot sebagai batas waktu) atau
    satu rekaman panjang lalu dipotong.
  - Pakai ulang Denoise / voice clean yang sudah ada.
  - Budget teks tetap berguna sebagai naskah.
  - Waktu kerja saya dibanding biaya API.
- **Arsitektur bila multi-engine**:
  - Antarmuka engine (synthesize, voice list, kunci cache, ada/tidaknya alignment dan stitching).
  - Spec menyimpan `engine`.
  - Kalibrasi words/s per engine|voice.
  - Apa yang perlu dipindah dari `core/voiceover.py`.
  - Dampak ke fase 5-7 yang sudah direncanakan.

## Aturan sesi

- Jawab dalam bahasa Indonesia. Label UI tetap bahasa Inggris (D20).
- Diskusi saja. Kalau saya setuju sebuah keputusan, catat di `memory/memories/voiceover-panel.md` (bagian
  Decisions, sebagai D23 dan seterusnya, dengan alasan) atau di file topik baru `memory/memories/voiceover-engines.md`
  jika isinya besar. Perbarui juga `status.md`, `todo-list.md`, `MEMORY.md` dengan timestamp dari `date`.
- Jangan ubah `gui/widgets/timeline.py`. Jangan commit.
- Undo/redo dan loop satu cue tetap ditunda (tanya dulu).
