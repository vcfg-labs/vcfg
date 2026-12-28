**Versi uji coba.** Rilis stabil tetap v2.37.

## PENTING: pasang secara manual
**Pembaruan ini tidak datang otomatis. Jika kamu memakai 2.38-beta3, tolong pasang beta4 sekarang.**
1. Unduh `VCFG_v2.38-beta4.pkg` dari halaman ini dan salin ke flashdisk.
2. Di PS4: GoldHEN > Debug Settings > Package Installer. Pilih file itu.
3. Konsol menampilkan "already installed" (sudah terpasang)? Pilih **Ya**. Jika itu tidak berhasil: hapus aplikasi VCFG dari layar utama, lalu pasang file itu lagi. Pengaturanmu tetap tersimpan.
4. **Buka aplikasi VCFG satu kali** dan tunggu sampai game-game kamu terlihat. Selesai. Sekarang jalankan game kamu seperti biasa.

## Kenapa ada beta4
**Paket beta3 tidak lengkap: ada beberapa file yang hilang.** Jika beta3 adalah VCFG pertamamu, atau kamu menekan TURN OFF atau WIPE ALL sebelum memasang beta3, frame generation bekerja lebih buruk: tanpa pencarian vektor game dan tanpa memori tambahan. Di log-log pertama, ini terjadi di 11 dari 17 konsol. Jika kamu langsung memasang beta3 di atas beta2, kamu masih punya file-file itu.

## Diperbaiki sejak 2.38-beta3
- **File yang hilang sudah kembali**, dan sekarang VCFG memulihkannya sendiri jika file itu tidak ada.
- **Beberapa game crash beberapa detik setelah frame generation mulai.** Kami melihatnya di log dari 43 game. Sekarang VCFG mengenali game seperti itu dan membiarkan frame generation tetap mati di game itu. Menu menampilkan "not yet: this game would crash". Penghitung, menu, dan 120 Hz tetap berfungsi. Dukungan yang sebenarnya untuk game-game ini sedang kami kerjakan.
- **`plugins.ini` penuh dengan game yang tidak kamu punya.** Sekarang VCFG hanya menulis game yang ada di konsolmu. Baris-baris lama hilang saat kamu membuka aplikasi VCFG. Baris milik plugin lain tetap ada.
- **PS4 Pro**: crash di game yang berpindah-pindah antara menu 4K dan permainan 1080p. Yang ini belum bisa kami uji di Pro.

## Perlu diketahui
- **Baru memasang game? Buka aplikasi VCFG satu kali.** Sebelum itu, tidak ada frame generation di game tersebut. Sama juga setelah kamu menyambungkan hard disk eksternal.
- Uncharted 4 masih crash jika frame generation aktif. Kami sudah menemukan penyebabnya, dan perbaikannya datang di beta berikutnya. Sampai saat itu, matikan frame generation hanya untuk game ini: aplikasi VCFG, tab **01 GAMES**, tekan X pada game itu.
- Yang lainnya sama seperti di [2.38-beta3](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta3), masalah yang diketahui juga sama.

## Jika game crash
**Cukup jalankan game lagi. Jangan matikan FG** (kecuali di Uncharted 4), nanti kami kehilangan laporan yang menunjukkan apa yang rusak. Log membantu kami: aplikasi VCFG, tab **06 BETA**. Jangan tekan TURN OFF atau WIPE ALL sebelum kamu mengirim log: keduanya menghapus log.

## Sudah diuji
Di PS4 Slim: paket ini dipasang di atas VCFG versi lama, file yang hilang kembali, dan frame generation serta pencarian vektor game berjalan. Lima game berjalan dengan kode ini, tanpa crash.
