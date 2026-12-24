# Prompt: edit naskah voiceover lebih nyaman di vfast Editor

Salin semua di bawah garis ke sesi chat baru (folder kerja `C:\vfast`).

---

Ini sesi **implementasi**. Kerjakan dua perbaikan di vfast Editor supaya naskah cue nyaman diedit: (1) kotak teks yang membesar sendiri dan pindah cue cepat, lalu (2) halaman "Script" berisi semua cue. Desainnya sudah saya setujui di sesi 2026-12-24. Kerjakan nomor 1 sampai selesai dan teruji, laporkan singkat, lalu lanjut ke nomor 2 tanpa menunggu.

## Baca dulu

- `memory/MEMORY.md`, `memory/status.md`, `memory/todo-list.md`.
- `memory/memories/vfast-editor-clips.md`: editor versi sekarang. Kalau berbeda dengan `vfast-editor.md`, file ini yang berlaku.
- `memory/memories/vfast-editor.md`: bagian "Rules of the run", "Layout", "Style".
- `memory/memories/vfast-editor-zen-mode.md`: "As built" dan "Traps".
- Kode yang ada menang atas isi prompt dan memory. Beri tahu saya kalau berbeda.

## Latar belakang

Saya sering merekam layar tanpa menjelaskan. Alur voiceover yang dipakai sekarang:

1. Potong dan percepat video di vfast Editor sampai final.
2. Claude membaca frame hasil render dan menulis plan cue dalam Markdown (`<base>_edit.vo-plan.md`).
3. `gui/core/cueplan.py` memasukkan cue ke `<base>.edit.json`.
4. Saya menyunting teks tiap cue di editor, merekam suara saya per cue, lalu render.

Langkah 1-3 sudah jalan. Masalahnya di langkah 4. Naskah buatan Claude belum sesuai gaya saya, jadi **hampir semua cue akan saya tulis ulang**. Kotak teksnya hanya memuat sekitar 4 baris, dan pindah cue harus lewat klik di timeline.

Contoh nyata: `D:\dosenberarti\paper-dcl\recording_2026-12-23_150807.mp4`, hasil edit 18:07, 17 klip, 29 cue, engine `recorded`. Cue terpanjang saat diimpor 64 kata.

## Keadaan kode sekarang

HEAD `69f3bc6`, branch `main`. **Belum di-commit** dan harus tetap utuh:
- `gui/core/cueplan.py` dan `gui/tests/test_cueplan.py` (5 tes, lulus). Dijalankan dari `gui/`: `..\venv-gui\Scripts\python.exe -m core.cueplan <video> [plan.md] [--dry-run]`. Hanya menambah cue; cue di posisi yang sama tidak disentuh; menolak kalau video terbuka di editor; menyimpan cadangan `<base>.edit.before-cues.json`.
- Perubahan di lima file `memory/`.

Bagian yang relevan (baca sebelum mengubah):
- `gui/editor/inspector/voice.py`, `CuePage`: `BOX_H = (96, 44)` adalah tinggi kotak di jendela normal dan rendah; `_typed()` menyimpan di setiap ketikan lewat `model.update_row("voice", id, "text", text=...)`, dengan tag "text" untuk undo; `_budget()` mengisi "Time available" dan "Speech".
- `gui/editor/inspector/base.py`: `Page`, `BlockPage`, `squeeze()` (dipanggil saat jendela menjadi rendah atau normal lagi), `WRAP = 226`. `BOX_H` juga dipakai `OverlayPage`; perilaku halaman itu jangan berubah.
- `gui/editor/layout.py`: `PANEL_W = 268`, `LOW_H = 620`, `show_page`, `show_block`, `show_selected`, `_sized`, menu "•••".
- `gui/editor/workspace.py`: `seek`, `_cue_start`, `cue_id`, `record`, `record_key`. `_changed()` berjalan di setiap perubahan model dan memanggil `timeline.refresh()` dan `page.sync()`.
- `gui/editor/model.py`: `cue_budget`, `next_cue`, `cue_state`, `rows`, `name`. `core/clipspec.py`: `ordered_cues`, `cue_start`, `cue_problem`.
- `gui/editor/window.py`: `_bind_keys`, `_key` (diabaikan saat mengetik), `_command`. `gui/editor/edit_timeline.py`: `focus_is_text`.
- `gui/editor/zen.py`: `BLOCK_PAGES`, `_dress`, `update` (ukuran panel mengikuti `page.winfo_reqheight()` dan `side.winfo_reqwidth()`).
- `gui/editor/inspector/project.py`: `KEYS`, daftar pintasan di halaman F1.
- `theme.Textbox`: pakai ini, bukan `CTkTextbox` langsung; alasannya ada di docstring-nya.

## 1. Kotak teks dan pindah cue

- Tinggi kotak di `CuePage` mengikuti isi (baris tampilan, termasuk baris yang terlipat), paling kecil seperti sekarang, paling besar sampai ruang panel yang kosong. Setelah itu baru muncul scrollbar. Hitung ulang saat mengetik, berganti cue, ukuran jendela berubah, dan isi di bawahnya berubah (take, peringatan, sedang merekam).
- Tombol Record dan "Delete cue" tetap terjangkau tanpa scroll di jendela 760x520 (sudah ada tesnya: `Sizes.test_a_low_window_and_back`).
- Di zen mode tinggi panel mengikuti tinggi halaman. Jangan sampai keduanya saling membesarkan; beri batas sendiri.
- Huruf naskah sedikit lebih besar (sekarang 12, usul 13).
- Tombol ‹ › di sebelah judul "Cue 8", dan **Ctrl+↑ / Ctrl+↓**, untuk cue sebelumnya / berikutnya menurut urutan timeline (sama seperti panel Voiceover lama). Pintasan juga berlaku saat mengetik; fokus lalu tetap di kotak teks cue yang baru.
- Pindah cue juga memindahkan playhead ke awal cue itu. Kalau cue tidak punya tempat (klipnya terhapus), playhead diam.
- Saat sedang merekam, pindah cue lewat tombol dan pintasan ini tidak jalan.
- Tambahkan pintasannya ke `KEYS`.

## 2. Halaman "Script"

Label UI berbahasa Inggris seperti bagian lain editor. Isinya semua cue berurutan, bisa langsung diedit:

```text
Script                          29 cues · 0 recorded
──────────────────────────────────────────────────
 1  0:02   27 of 38 s                          ○
    Dalam delapan belas menit ke depan, ide review
    paper saya berubah arah dua kali, ...

 2  0:40   27 of 39 s                          ●
    Hasilnya: saya tidak boleh mengaku sebagai ...
```

- Panel lebih lebar selama halaman ini terbuka (usul sekitar 460 px, menyempit di jendela kecil supaya video tetap terlihat) dan kembali ke lebar biasa setelah ditutup.
- Setiap cue: nomor, waktu mulai, lama bicara dibanding waktu tersedia, status rekaman, dan kotak teks setinggi isinya. Lama bicara berubah selagi mengetik; yang melebihi waktu diberi warna **dan** kata, bukan warna saja.
- Klik waktu: playhead pergi ke awal cue itu. Harus ada cara jelas menuju halaman cue itu untuk merekam.
- Mengedit teks tidak boleh menutup halaman ini. Perhatikan: memilih cue di model sekarang memicu `show_selected()`, yang mengganti halaman.
- Ctrl+↑ / Ctrl+↓ pindah ke kotak cue sebelumnya / berikutnya dan menggulirkannya ke tampilan.
- Cara membuka: tombol di halaman cue dan di halaman Project (kalau ada cue), dan satu butir di menu "•••". Esc dan ✕ menutupnya.
- Cue yang klipnya terhapus atau terpotong tetap tampil dengan penjelasannya.
- Undo / redo, zen mode, dan jendela rendah harus tetap bekerja.
- Engine ElevenLabs: status memakai kata yang sesuai (dibuat / perlu dibuat ulang). Halaman ini tidak memanggil API.

**Kinerja.** `_changed()` berjalan di setiap ketikan, dan `cue_budget` membangun ulang seluruh suara per cue. Jangan membangun ulang semua baris per ketikan, dan hitung budget semua cue dari satu `voice_out`. Ukur jeda ketikan dengan 29 cue dan 200 cue, laporkan angkanya. Mesin saya RAM 8 GB, i5-6300U.

## Di luar lingkup

Mengubah format plan atau pengimpor, tombol impor di editor, memotong atau mempercepat suara (`vfast-editor-voice-edit.md`, sengaja ditunda), packaging, dan panel Voiceover vfast lama.

## Batasan

- Jangan commit, branch, atau push. Jangan membuat worktree: pekerjaan yang belum di-commit tidak akan ikut.
- Perubahan di `gui/core` dan `gui/widgets` hanya menambah. Format `.edit.json` tidak berubah.
- **Jangan membuka atau menulis file asli di `D:\dosenberarti\paper-dcl`** lewat tes atau skrip; teks yang sudah saya sunting ada di sana. Pakai salinan di scratchpad (video sekitar 287 MB, salin dengan waktu file dipertahankan) dan hapus setelah selesai. Cek dulu apakah editor saya sedang terbuka; jangan menutupnya.
- Pengaturan editor saya (`%APPDATA%\vfast\settings.json`) jangan berubah: arahkan `VFAST_SETTINGS` ke file sementara.
- Tidak ada panggilan ElevenLabs, mikrofon sungguhan, instalasi, atau unduhan. Jangan membaca `.env` atau API key.
- Sebelum mulai, salin `gui/` dan `memory/` ke scratchpad.
- Kalau ada pilihan kecil, ambil yang paling sederhana dan catat alasannya. Tanya saya hanya kalau hasilnya jelas berbeda bagi saya.

## Tes dan verifikasi

- Python: `C:\vfast\venv-gui\Scripts\python.exe`, dari folder `gui/`: `-m unittest tests.<nama>`. Tes jendela memakai `WindowBase` di `tests/test_editor_window.py`; contoh terdekat `tests/test_editor_voice_window.py`. Impor modulnya, bukan kelasnya, supaya tes tidak jalan dua kali.
- Tes baru minimal: tinggi kotak mengikuti teks dan batasnya; pindah cue lewat tombol dan pintasan, juga saat mengetik, saat merekam, dan di ujung daftar; edit di halaman Script tersimpan, bisa di-undo, dan tidak menutup halaman; lebar panel kembali; cue tanpa klip.
- Setelah tiap nomor jalankan tes editor yang terkait; di akhir seluruh tes dalam 2-3 kelompok paralel (terakhir 717 tes, sekitar 15 menit, ditambah 5 tes `test_cueplan`). Tes yang bergantung pada fokus kadang gagal saat paralel: ulangi sendiri. Jangan melewati atau melonggarkan tes.
- Lihat sendiri tangkapan layar jendela aplikasi pada 760x520, 1280x700, dan 1366x768, untuk kedua halaman, juga di zen mode, dengan salinan video paper-dcl. Hapus tangkapannya setelah itu.

## Setelah selesai

- Perbarui memory menurut `CLAUDE.md`: satu file topik `memory/memories/vfast-editor-script-page.md` berisi alur voiceover di atas, `core/cueplan.py`, dan kedua perbaikan ini; tambah penunjuknya di `MEMORY.md`, lalu `status.md` dan `todo-list.md`. Waktu diambil dari perintah date.
- Laporan akhir singkat dalam bahasa Indonesia: yang dibuat, yang berbeda dari prompt ini, angka tes dan kinerja, yang belum diuji, dan satu daftar klik-tes untuk saya.
