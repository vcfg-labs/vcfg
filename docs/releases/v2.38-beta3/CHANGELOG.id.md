**Versi uji coba.** Rilis stabil tetap v2.37.

## Baru sejak 2.38-beta2
- **Tidak perlu menekan X di menu**: refresh rate dan Render scale diterapkan sendiri sekitar satu detik setelah kamu berhenti di sebuah nilai. Untuk 100 dan 120 Hz tetap muncul pertanyaan apakah kamu ingin mempertahankannya, dan konsol kembali ke 60 Hz jika tidak ada jawaban.
- **Jalur FG per game**: pilih AUTO, NEW, atau CLASSIC untuk setiap game di aplikasi VCFG, tab **01 GAMES**.
- **Penajaman gambar dan anti-aliasing tanpa frame generation**: aplikasi VCFG, **03 OVERLAY > With FG off > SHARPEN**.
- **Lebih banyak game bisa mendapat frame buatan**: game yang mengirim 24 sampai 192 command buffer per frame, dan game yang satu-satunya memori yang bisa dipakai berada di belakang display buffer miliknya sendiri.
- **Render scale di PS4 Pro** hanya memakai ukuran yang diterima konsol. Di beta2, fitur ini bisa membuat game crash saat mulai. Jika konsol menolak sebuah ukuran, VCFG tidak mencobanya lagi.
- **100 dan 120 Hz** tetap aktif hanya jika layar benar-benar berjalan pada kecepatan itu.
- **Memori**: memori kerja bisa dikembalikan ke game selama loading yang lama, game PS4 Pro yang ditolak karena cadangan memori layarnya terlalu kecil mendapat cadangan yang lebih besar pada start berikutnya, dan ketika permintaan memori dari game ditolak, VCFG mengembalikan memorinya sendiri sedikit demi sedikit, hanya sebanyak yang dibutuhkan.
- **Pemberitahuan lebih jelas**: Payload Server disebut dengan namanya yang sekarang di GoldHEN, teks saran muat di layar, dan ada pemberitahuan jika plugin frame generation lain aktif di game yang sama.
- **Plugin lain**: VCFG mempertahankan hook milik plugin lain yang memakai absolute jump (CUSA00419).
- **Aplikasi VCFG**: hingga 1024 game dalam daftar, ikon lebih kecil di koleksi yang besar.
- **Tombol menu**: dua tekanan singkat sekarang memberi tahu kamu bahwa tombolnya harus ditahan.

## Tolong uji game-game ini
Sebelumnya frame generation tidak bisa mulai di CUSA57220, CUSA28261, CUSA33151, CUSA08600, CUSA09665, CUSA04295, CUSA04294, CUSA00496, dan CUSA00003, karena game-game itu mengirim terlalu banyak command buffer. Sekarang bisa. **Perhatikan apakah ada kedipan, HUD ganda, atau game melambat, lalu kirim log dan foto, juga ketika semuanya baik-baik saja**: log kami tidak bisa melihat gambar yang salah. Untuk mematikan bagian ini saja, taruh file bernama `flip64` yang berisi `0` di `/data/bb_probe/`, lalu jalankan ulang game.

## Jika game crash atau macet
**Cukup jalankan ulang game. Jangan matikan FG di menu.** Saat start berikutnya VCFG mematikan fitur uji coba untuk game itu. Jika kamu mematikan FG secara manual, kami kehilangan laporan yang menunjukkan apa yang rusak.

## Sudah diuji
- PS4 Slim (CUSA13801, CUSA10249, CUSA18723, CUSA08519): 26 kali start, tidak ada crash. PS4 Pro (CUSA13801, CUSA03173): dijalankan sebentar, tidak ada crash.
- Latensi: tidak ada perbedaan yang terukur dari beta2.
- Banyak command buffer: hanya dengan build uji yang diberi command buffer tambahan yang kosong, di PS4 Slim. Sampai 192 buffer, setiap frame berhasil dibuat; di atas 192, frame generation dan penghitung di layar berhenti, dan frame generation kembali ketika jumlahnya turun. **Kami tidak menjalankan game sungguhan dari jenis ini.**
- Memori selama loading: berhasil di CUSA13801 di PS4 Slim. Kasus ketika game tetap memegang memori itu tidak muncul.
- 100 dan 120 Hz di PS4 Slim (CUSA13801): 7 kali dijalankan, tidak ada crash.
- Render scale di PS4 Pro (CUSA00265): keempat ukuran berhasil, masing-masing satu kali start, hanya di menu utama.
- Tidak dijalankan di konsol pada build ini: FPS lock di game 1440p, 100 dan 120 Hz di PS4 Pro, ukuran yang ditolak konsol, game yang satu-satunya memori yang bisa dipakai berada di belakang display buffer-nya, dan pengembalian memori sedikit demi sedikit.

## Masalah yang diketahui
- Uncharted 4 di PS4 atau PS4 Slim (CUSA00341, CUSA00918): di beta2, beberapa start dengan frame generation aktif mengalami crash beberapa detik setelah gambar pertama. Kami belum tahu penyebabnya dan tidak bisa menguji game ini. Jika itu terjadi, tolong kirim log-nya.
- Crash di CUSA08809 dan CUSA08034 juga belum diketahui penjelasannya.
- x3 / x4 tidak muat di memori semua game.
- Render scale butuh restart di kebanyakan game.
- Render scale di PS4 Pro: ukuran di menu sekarang berbeda untuk game 1440p dan 1800p. Tolong periksa pilihanmu. Saat pertama kali memakainya di sebuah game, mainkan sampai adegan 3D tampil di layar supaya VCFG bisa mencatat ukuran game itu, lalu restart game sekali lagi: ukurannya baru berubah setelah itu.
- Di game 1440p di PS4 Pro, FPS lock mungkin membuat game crash tepat setelah start (terlihat di CUSA10249, penyebabnya belum terbukti).
- Game dengan lebih dari 22 command buffer per frame tidak mendapat penajaman gambar, dan tidak bisa memakai frame generation bersama upscaling.
- 4K dengan L3 di PS4 Pro belum bisa.
- Pakai hanya satu plugin VCFG; jangan digabung dengan plugin frame rate atau scaler lain.

## Instalasi
- Ini berubah sejak beta2: jika penginstal menampilkan "Package already installed" (paket sudah terpasang), hapus aplikasi VCFG dari layar utama, lalu pasang PKG dan jalankan VCFG satu kali. Pengaturanmu disimpan di luar aplikasi. Lakukan hal yang sama untuk kembali ke 2.37.
- Nyalakan Payload Server (BinLoader di versi lama) di GoldHEN, Settings > GoldHEN > Server Settings: ini membantu game yang memori kosongnya sedikit.
- Log membantu kami: aplikasi VCFG, tab **06 BETA**.
