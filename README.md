# Peminjaman Aset Kantor (`ski_asset_loan`)

Modul custom untuk **Odoo 19 Community** yang mengelola pencatatan aset kantor, pengajuan peminjaman, persetujuan dan pengembalian oleh administrator, pelacakan keterlambatan otomatis (zona waktu WIB), perhitungan denda harian, riwayat perubahan (chatter), serta cetak bukti peminjaman PDF.

---

## Fitur Utama

- **Master Kategori & Aset Kantor** (`ski.asset.category`, `ski.asset`):
  - Kode aset unik dengan normalisasi spasi dan validasi di tingkat aplikasi maupun database.
  - Status aset (`Tersedia`, `Dipinjam`, `Rusak`) terkunci dari form dan API langsung, hanya berubah melalui alur peminjaman atau aksi administrator.
  - Smart button **Peminjaman** pada form aset yang membuka riwayat peminjaman aset terkait dan menghitung jumlah sesuai hak akses pengguna.
- **Alur Peminjaman & Pengembalian** (`ski.asset.loan`):
  - Penomoran otomatis berbasis tahun WIB dengan format `PINJ/YYYY/0001`.
  - Validasi tanggal pengembalian: tidak boleh sebelum tanggal pinjam dan maksimal **7 hari** dari tanggal pinjam.
  - Pencegahan *double-booking* di tingkat ORM, *row-level lock* PostgreSQL (`SELECT ... FOR UPDATE`), dan *partial unique index* database.
  - Status lengkap: `Draft`, `Dipinjam`, `Dikembalikan`, `Terlambat`, dan `Dibatalkan`.
- **Denda Keterlambatan & Cron Harian**:
  - Denda **Rp 10.000/hari** dihitung sejak melewati batas kembali hingga tanggal pengembalian (atau hingga hari ini WIB bila belum dikembalikan).
  - *Scheduled Action* harian otomatis menandai peminjaman lewat batas kembali menjadi `Terlambat` dan memperbarui nominal denda tersimpan.
  - Kolom `Denda` mendukung agregasi `Total Denda` pada *list view* termasuk saat dikelompokkan (*group by*) per peminjam.
- **Hak Akses & Keamanan**:
  - **Aset / User**: hanya membaca data aset dan kategori, membuat pengajuan untuk dirinya sendiri, melihat peminjaman miliknya sendiri, serta membatalkan pengajuan miliknya yang masih `Draft`.
  - **Aset / Administrator**: akses penuh ke kategori, aset, semua peminjaman, konfirmasi pinjam, pengembalian aset, serta menandai aset `Rusak` atau mengembalikannya ke `Tersedia`.
- **Nilai Tambah**:
  - **Chatter** (`mail.thread` & `mail.activity.mixin`) pada form peminjaman dengan pelacakan perubahan field penting.
  - **Laporan PDF Bukti Peminjaman Aset** berbasis QWeb PDF.

---

## Prasyarat & Cara Instalasi (Odoo 19 Community)

### Prasyarat

- Odoo **19.0 Community Edition**
- Python **3.12+** (mengikuti environment Odoo 19)
- PostgreSQL **14+**
- `wkhtmltopdf` (untuk render laporan PDF QWeb)
- Modul bawaan Odoo: `base`, `mail`

### Langkah Instalasi

1. Letakkan folder `ski_asset_loan` pada salah satu direktori `addons_path` Odoo 19 Anda, misalnya `/path/to/custom_addons/ski_asset_loan`.
2. Pastikan parameter `addons_path` pada konfigurasi atau CLI Odoo menyertakan folder induk tersebut:
   ```bash
   python odoo-bin \
     --addons-path=/path/to/odoo/addons,/path/to/addons,/path/to/ski_asset_loan \
     -d nama_database \
     -i ski_asset_loan \
     --stop-after-init
   ```
3. Jalankan server Odoo seperti biasa, lalu buka menu **Aset Kantor** (`Peminjaman`, `Aset`, `Konfigurasi > Kategori`).
4. Pastikan mata uang perusahaan disetel ke **IDR (Rp)** dan konfigurasi pengguna ditempatkan pada grup **Aset Kantor: User** atau **Aset Kantor: Administrator** di menu *Settings > Users & Companies > Users*.

---

## Struktur Modul

```text
ski_asset_loan/
├── __manifest__.py
├── __init__.py
├── models/
│   ├── __init__.py
│   ├── ski_asset_category.py
│   ├── ski_asset.py
│   └── ski_asset_loan.py
├── security/
│   ├── ski_asset_loan_security.xml
│   └── ir.model.access.csv
├── data/
│   ├── ir_sequence_data.xml
│   ├── ir_cron_data.xml
│   └── demo_data.xml
├── views/
│   ├── ski_asset_category_views.xml
│   ├── ski_asset_views.xml
│   ├── ski_asset_loan_views.xml
│   └── ski_asset_loan_menus.xml
├── report/
│   ├── ski_asset_loan_report.xml
│   └── ski_asset_loan_report_templates.xml
└── tests/
    ├── __init__.py
    └── test_asset_loan.py
```

---

## Asumsi & Keputusan Teknis

1. **Field `late_days` dan `fine_amount` Disimpan (`store=True`) + Diperbarui Cron Harian**
   - **Alasan**: Agregasi `sum` pada *list view* dan `group_by` per peminjam di Odoo hanya dapat menjumlahkan field yang tersimpan di kolom database PostgreSQL (`store=True`). Karena denda untuk peminjaman yang masih aktif terlambat bertambah seiring hari berjalan, `ir.cron` harian memperbarui peminjaman berstatus `Terlambat` yang belum dikembalikan secara idempoten (hanya menulis saat nilai berubah agar tidak membanjiri chatter).
   - **Dampak**: Peminjaman berstatus `Draft` dan `Dibatalkan` selalu bernilai `0` hari keterlambatan dan `Rp 0`.

2. **Konsistensi Zona Waktu Indonesia Barat (`Asia/Jakarta` / WIB)**
   - **Alasan**: `fields.Date.today()` bawaan Odoo menggunakan UTC, sehingga antara pukul `00:00–06:59` WIB tanggalnya masih mundur satu hari. Sementara `context_today()` bergantung pada preferensi timezone masing-masing user dan tidak konsisten saat dipanggil dari *cron*.
   - **Keputusan**: Seluruh tanggal bisnis (`date_borrow` default, `date_return` saat dikembalikan, `sequence_date` pada `ir.sequence`, batas pengecekan cron, dan perhitungan denda berjalan) menggunakan helper `_get_today_wib()` yang mengonversi `fields.Datetime.now()` UTC ke `ZoneInfo('Asia/Jakarta')`.

3. **Pencegahan Peminjaman Ganda (*Double-Booking*) Berlapis**
   - **Keputusan**: Selain validasi domain pada view dan pengecekan `asset_id.state == 'available'` saat pembuatan maupun konfirmasi, `action_confirm()` mengunci baris aset menggunakan `SELECT id FROM ski_asset WHERE id IN %s FOR UPDATE` dan modul mendefinisikan *partial unique index* PostgreSQL `ski_asset_loan_active_asset_uniq` pada `(asset_id) WHERE state IN ('borrowed', 'late')`.
   - **Alasan**: Mengeliminasi kondisi *race condition* ketika dua administrator menekan tombol **Konfirmasi Pinjam** secara bersamaan untuk aset yang sama.

4. **Penguncian Status Aset di Sisi Server (`ski.asset`)**
   - **Keputusan**: Field `state` pada `ski.asset` tidak hanya dibuat `readonly="1"` di XML, tetapi juga dijaga di `create()` (melarang pembuatan aset langsung berstatus `Dipinjam`) dan `write()` menggunakan *context guard* internal (`allow_asset_state_change`).
   - **Alasan**: Mencegah perubahan status aset secara langsung melalui panggilan RPC/API di luar alur resmi (`action_confirm`, `action_return`, `action_mark_damaged`, `action_mark_available`).

5. **Immutabilitas Peminjaman Selesai / Dibatalkan dan Kompatibilitas Chatter**
   - **Keputusan**: Peminjaman berstatus `Dikembalikan` atau `Dibatalkan` menolak perubahan (`write`) dan penghapusan (`unlink`) untuk semua peran termasuk Administrator. Pengecualian aman diberikan hanya pada field internal chatter (`message_follower_ids`, `message_main_attachment_id`) sehingga catatan audit atau pesan pada chatter tetap dapat ditambahkan tanpa membuka celah edit data peminjaman. Peminjaman aktif (`Dipinjam` / `Terlambat`) juga dilarang dihapus agar status aset tidak menggantung.

6. **Penanganan Pengajuan `Draft` yang Melewati Batas Kembali Saat Dikonfirmasi**
   - **Asumsi**: Apabila sebuah pengajuan `Draft` baru dikonfirmasi oleh Administrator setelah `date_due` sudah terlewati (berdasarkan tanggal WIB), `action_confirm()` langsung menempatkan status peminjaman ke `Terlambat` (`late`) dengan `late_days` dan `fine_amount` terhitung, sekaligus mengubah status aset menjadi `Dipinjam`.

7. **Pembatasan Hak Akses `Aset / User` dan Penghitungan Smart Button**
   - **Keputusan**: Pembatasan kepemilikan peminjaman ditegakkan melalui `ir.rule` (`[('user_id', '=', user.id)]`) serta validasi `create`/`write`/`action_cancel` di model agar pengguna biasa tidak dapat mengajukan atas nama orang lain atau mengubah data setelah dikonfirmasi. Smart button `loan_count` menggunakan `search_count` tanpa `sudo()` sehingga angka yang tampil konsisten dengan daftar peminjaman yang berhak dilihat oleh user yang sedang login.

8. **Konvensi Odoo 19**
   - Menggunakan `res.groups.privilege` pada definisi grup keamanan, `models.Constraint` untuk SQL constraint, tag `<list>` dan `<chatter/>` pada view XML, serta `formatted_read_group` pada pengujian agregasi.

---

## Menjalankan Automated Tests

Modul dilengkapi pengujian otomatis (`TransactionCase` + `freezegun`) yang mencakup keunikan kode aset, kunci status aset, batas tanggal WIB tengah malam, validasi 0–7 hari, pencegahan *double-booking* & *partial unique index*, perhitungan denda & idempotensi cron harian, agregasi `group_by`, immutabilitas, hak akses `User` vs `Administrator`, chatter, dan rendering laporan QWeb.

```bash
python odoo-bin \
  --addons-path=/path/to/odoo/addons,/path/to/addons,/path/to/ski_asset_loan \
  -d ski_asset_loan_test \
  -u ski_asset_loan \
  --test-tags /ski_asset_loan \
  --stop-after-init \
  --log-level=test
```

---

## Bukti Instalasi & Tampilan

### Video Panduan Penggunaan

Rekaman demonstrasi langsung modul di Odoo 19 (peran `User` dan `Administrator`, validasi 7 hari, denda keterlambatan, chatter, serta laporan PDF) tersedia di [docs/demo_ski_asset_loan.mp4](docs/demo_ski_asset_loan.mp4).

### 1. Daftar Aset Kantor (Status Tersedia, Dipinjam, Rusak)
![Daftar Aset Kantor](docs/screenshots/01_asset_list.png)

### 2. Form Aset dengan Smart Button & Riwayat Peminjaman
![Form Aset dan Smart Button](docs/screenshots/02_asset_form_smart_button.png)

### 3. Daftar Peminjaman Dikelompokkan per Peminjam & Total Denda
![Daftar Peminjaman Group By Peminjam](docs/screenshots/03_loan_list_grouped_fine.png)

### 4. Form Peminjaman dengan Statusbar, Aksi Admin, & Chatter
![Form Peminjaman dan Chatter](docs/screenshots/04_loan_form_chatter.png)

### 5. Tampilan Hak Akses `Aset / User` (Hanya Peminjaman Sendiri)
![Tampilan Role User](docs/screenshots/05_user_role_view.png)

### 6. Laporan PDF Bukti Peminjaman Aset
![Bukti Peminjaman PDF](docs/screenshots/06_pdf_bukti_peminjaman.png)
