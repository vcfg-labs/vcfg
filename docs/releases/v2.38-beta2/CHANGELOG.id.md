# VCFG 2.38-beta2

**BIG UPDATE!!! Versi uji coba.** Rilis stabil tetap v2.37.

## Baru sejak 2.37-beta21
- **Output 120 Hz**: di layar yang menerima 1080p pada 120 Hz, game 30 sampai 60 fps mendapat satu, dua, atau tiga frame buatan untuk setiap frame asli (x2, x3, x4, Auto). 60 Hz bekerja seperti sebelumnya.
- **Jalur neural (L3) menjadi standar** di game yang bisa menjalankannya. Game lain otomatis memakai mesin 2.37.
- **Render scale**: game menggambar gambar yang lebih kecil, VCFG memperbesarnya ke ukuran penuh, dan GPU punya ruang untuk lebih banyak frame asli.
- **Unlock FPS / FPS lock**: game yang dibatasi 30 bisa berjalan bebas, dengan atau tanpa frame generation.
- **Frame generation tetap aktif** sampai 25 frame asli, kecuali game sendiri akan menampilkan lebih banyak.
- **Lebih jarang restart**: frame generation bisa dinyalakan saat game berjalan, jika sebelumnya sudah pernah bekerja di game itu.
- **Beban CPU lebih ringan**: thread plugin memakai waktu prosesor lebih sedikit.
- **Frame generation kembali sendiri** ketika satu frame hilang di GPU.
- **Semua baris menu dalam game ada di aplikasi VCFG**, untuk setiap game.
- **Tombol**: menu kami tidak lagi mengambil tekanan tombol dari game yang membaca kontroler per paket.
- **Input lag lebih kecil di 60 Hz** pada adegan stabil di game yang memakai jalur klasik.
- **Layar hitam setelah mengubah Render scale atau Unlock FPS** terdeteksi dan tidak terulang.
- **PS4 Pro**: mesin baru kembali setelah HDR dimatikan.

## Jika game crash atau macet
**Cukup jalankan ulang game. Jangan matikan FG di menu.** Saat start berikutnya VCFG mematikan sendiri fitur uji coba untuk game itu. Jika kamu mematikan FG secara manual, kami kehilangan laporan yang menunjukkan apa yang rusak.

## Sudah diuji
- PS4 Slim: Little Nightmares dan Elden Ring di 120 Hz, Sekiro dan Red Dead Redemption 2 di 60 Hz: tidak ada frame yang terlewat, tidak ada crash.
- PS4 Pro: Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts: tidak ada crash.

## Masalah yang diketahui
- x3 / x4 tidak muat di memori semua game.
- Render scale butuh restart di kebanyakan game.
- Putaran kamera cepat yang pertama bisa menampilkan gambar ganda.
- 4K dengan L3 di PS4 Pro belum bisa.
- Beberapa game tidak menyisakan memori dan masih berjalan tanpa FG.
- Pakai hanya satu plugin VCFG. Jangan digabung dengan plugin fps atau scaler lain.

## Instalasi
- Pasang PKG di atas versi lama, pengaturan tetap tersimpan. Untuk kembali, pasang PKG 2.37.
- Nyalakan BinLoader di GoldHEN (Settings > GoldHEN > Server Settings): ini membantu game yang memorinya sedikit.
- Log membantu kami: aplikasi VCFG, tab **06 BETA**.

## Dukungan
Langganan dan server untuk VCFG kami bayar sendiri. Donasi sekarang dibuka, dan sifatnya sukarela: <https://boosty.to/melnikow/donate>. VCFG gratis dan akan tetap gratis untuk semua orang.
