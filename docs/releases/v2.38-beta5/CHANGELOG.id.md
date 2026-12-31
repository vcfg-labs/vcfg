**Versi uji coba.** Rilis stabil tetap v2.37.

## PENTING: pasang secara manual
**Pembaruan ini tidak datang otomatis.**
1. Unduh `VCFG_v2.38-beta5.pkg` dari halaman ini dan salin ke flashdisk.
2. Di PS4: GoldHEN > Debug Settings > Package Installer. Pilih file itu.
3. Konsol menampilkan "already installed" (sudah terpasang)? Pilih **Ya**. Jika itu tidak berhasil: hapus aplikasi VCFG dari layar utama, lalu pasang file itu lagi. Pengaturanmu tetap tersimpan.
4. **Buka aplikasi VCFG satu kali** dan tunggu sampai game-game kamu terlihat. Selesai. Sekarang jalankan game kamu seperti biasa.
5. **Nyalakan BinLoader di GoldHEN.** Versi baru menyebutnya **Payload Server**: Settings > GoldHEN > Server Settings. VCFG mendapat memori lewat fitur ini. Jika mati, VCFG sekarang menampilkan jendela. Jendelanya muncul padahal sudah menyala? Matikan lalu nyalakan lagi.

## Eksperimental: FG untuk game yang tidak menyisakan memori kosong
Beberapa game mengambil semua memori video saat mulai, sehingga FG tidak menemukan ruang untuk gambarnya dan tetap mati. Beta5 mencoba cara baru: di dalam memori tampilan milik game itu sendiri, dan di memori yang sudah dipesan game tetapi tidak dipakai. Setelah crash, ia mematikan dirinya sendiri untuk game itu.

**Tolong aktifkan FG di game-game ini dan kirimkan log kepada kami, baik berhasil maupun tidak:**

Kemungkinan besar berhasil:
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

Mungkin belum, tapi kami tetap ingin lognya:
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

Gambarnya rusak di game seperti itu? Matikan FG di game itu.

## Gambar lebih bersih: vektor gerak milik game sendiri
- Baru: The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2, dan Resident Evil 4.
- Elden Ring: jauh lebih bersih saat kamera bergerak ke atas dan ke bawah. Sekiro: perbaikan yang sama, juga lebih bersih.
- Setelah pembaruan, VCFG mencari sekali lagi. Cukup mainkan dan putar kamera: biasanya butuh hitungan detik, bukan menit. Pesan "vectors confirmed and saved" memberi tahu kamu saat sudah selesai.
- Air, hujan, atau api tidak lagi mematikan vektor yang berfungsi.

## Lebih banyak frame
- **120 Hz: game yang cukup ringan kini berjalan di 120 FPS asli**, semua frame milik game itu sendiri, tanpa frame generation. Perlu layar 100 / 120 Hz: atur 120 Hz dan FPS lock 120. Jika game berjalan terlalu cepat, atur ke 60.
- Force FG di 60 Hz: game yang berjalan di 35 sampai 57 fps tetap memakai frame-nya sendiri, dan VCFG mengisi celahnya sampai 60.
- Beberapa kasus sudah diperbaiki, yaitu saat waktu tunggu dari pihak kami sendiri mengurangi frame. Jika sebuah game masih turun dari 30 ke 20 dengan FG aktif, tolong kirim lognya.

## Lebih sedikit crash, lebih sedikit alarm palsu
- Uncharted 4 sekarang berjalan dengan frame generation.
- Horizon Zero Dawn tidak lagi crash saat video dimulai. Penghitung kami mengambil memori terakhir milik game.
- PS4 Pro: tidak ada lagi hang atau layar hitam tepat setelah mulai saat tidak ada ruang untuk gambar kami.
- Menutup game terlalu cepat, atau percobaan ukuran render lebih kecil yang gagal, tidak lagi mematikan FG atau 120 Hz untuk game itu.

## Aplikasi dan menu
- Penghitung baru: frame milik game sendiri, resolusinya, dan diperbesar menjadi berapa.
- Tab baru **05 CHECK-UP**: bagaimana jalannya saat game terakhir dimulai, dan apa yang perlu diubah.
- Notifikasi bisa dimatikan. TURN OFF tetap menyimpan pengaturanmu.
- Nama baru: "FG version" sekarang "FG mode" (L3 = Quality, 2.37 = Performance), "Render scale" menjadi "Upscaling".

## Masalah yang diketahui
- The Last of Us Part II: di adegan paling berat, sebagian frame buatan dilewati, karena game itu sendiri sudah memenuhi GPU. "Upscaling" tidak berfungsi di game ini: biarkan mati.
- The Crew 2: panah rute dan label terlihat ganda saat berkendara.
- FG beristirahat saat game itu sendiri turun di bawah 25 fps.
- Resident Evil 2: saat game berjalan sendiri lebih cepat dari sekitar 40 fps, FG tetap mati. Force FG menyalakannya.
- Ghost of Tsushima: game bisa crash dengan "Upscaling". Kalau itu terjadi, biarkan "Upscaling" mati.
- Death Stranding: game bisa crash setelah beberapa waktu dengan frame generation. Perbaikan direncanakan untuk beta berikutnya.

## Sudah diuji
PS4 Slim, 25 kali mulai dari 18 game, dan PS4 Pro, 3 game dimainkan dan 1 sampai menunya: tanpa crash. 120 Hz hanya di Slim.
