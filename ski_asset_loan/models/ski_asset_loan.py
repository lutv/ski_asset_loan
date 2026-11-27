from datetime import timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class SkiAssetLoan(models.Model):
    _name = 'ski.asset.loan'
    _description = 'Peminjaman Aset'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_borrow desc, id desc'

    FINE_PER_DAY = 10000
    MAX_LOAN_DAYS = 7
    WIB_TZ = ZoneInfo('Asia/Jakarta')
    MAIL_ONLY_WRITE_FIELDS = frozenset(
        {'message_follower_ids', 'message_main_attachment_id'}
    )

    @api.model
    def _get_today_wib(self):
        now_utc = fields.Datetime.now().replace(tzinfo=timezone.utc)
        return now_utc.astimezone(self.WIB_TZ).date()

    name = fields.Char(
        string='Nomor Peminjaman',
        required=True,
        copy=False,
        readonly=True,
        default='Baru',
        tracking=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Peminjam',
        required=True,
        default=lambda self: self.env.user,
        tracking=True,
        ondelete='restrict',
    )
    asset_id = fields.Many2one(
        'ski.asset',
        string='Aset',
        required=True,
        tracking=True,
        ondelete='restrict',
    )
    date_borrow = fields.Date(
        string='Tanggal Pinjam',
        required=True,
        default=lambda self: self._get_today_wib(),
        tracking=True,
    )
    date_due = fields.Date(
        string='Batas Kembali',
        required=True,
        tracking=True,
    )
    date_return = fields.Date(
        string='Tanggal Kembali',
        readonly=True,
        copy=False,
        tracking=True,
    )
    state = fields.Selection(
        [
            ('draft', 'Draft'),
            ('borrowed', 'Dipinjam'),
            ('returned', 'Dikembalikan'),
            ('late', 'Terlambat'),
            ('cancelled', 'Dibatalkan'),
        ],
        string='Status',
        default='draft',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Perusahaan',
        required=True,
        default=lambda self: self.env.company,
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Mata Uang',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )
    late_days = fields.Integer(
        string='Jumlah Hari Keterlambatan',
        compute='_compute_late_and_fine',
        store=True,
        copy=False,
    )
    fine_amount = fields.Monetary(
        string='Denda Keterlambatan',
        currency_field='currency_id',
        compute='_compute_late_and_fine',
        store=True,
        copy=False,
        tracking=True,
    )
    notes = fields.Text(string='Keperluan Peminjaman')

    def init(self):
        self.env.cr.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ski_asset_loan_active_asset_uniq
            ON ski_asset_loan (asset_id)
            WHERE state IN ('borrowed', 'late')
            """
        )

    @api.depends('state', 'date_due', 'date_return')
    def _compute_late_and_fine(self):
        today_wib = self._get_today_wib()
        for loan in self:
            if loan.state in ('draft', 'cancelled') or not loan.date_due:
                loan.late_days = 0
                loan.fine_amount = 0.0
                continue
            if loan.state == 'returned':
                end_date = loan.date_return or today_wib
            else:
                end_date = today_wib
            late = max(0, (end_date - loan.date_due).days)
            loan.late_days = late
            loan.fine_amount = late * self.FINE_PER_DAY

    @api.constrains('date_borrow', 'date_due')
    def _check_loan_dates(self):
        for loan in self:
            if not loan.date_borrow or not loan.date_due:
                continue
            if loan.date_due < loan.date_borrow:
                raise ValidationError(
                    'Batas tanggal pengembalian tidak boleh sebelum tanggal pinjam.'
                )
            if (loan.date_due - loan.date_borrow).days > self.MAX_LOAN_DAYS:
                raise ValidationError(
                    'Batas tanggal pengembalian maksimal 7 hari dari tanggal pinjam.'
                )

    @api.constrains('asset_id', 'state')
    def _check_single_active_loan_per_asset(self):
        for loan in self:
            if loan.state not in ('borrowed', 'late'):
                continue
            conflict = self.sudo().search_count(
                [
                    ('asset_id', '=', loan.asset_id.id),
                    ('state', 'in', ('borrowed', 'late')),
                    ('id', '!=', loan.id),
                ]
            )
            if conflict:
                raise ValidationError(
                    f'Aset "{loan.asset_id.name}" masih memiliki peminjaman aktif.'
                )

    def _is_asset_admin(self):
        return self.env.user.has_group('ski_asset_loan.group_asset_admin')

    @api.model_create_multi
    def create(self, vals_list):
        is_admin = self._is_asset_admin()
        today_wib = self._get_today_wib()
        Asset = self.env['ski.asset'].sudo()
        Sequence = self.env['ir.sequence'].sudo()
        prepared_list = []

        for vals in vals_list:
            entry = dict(vals)
            if not is_admin and not self.env.su:
                if (
                    'user_id' in entry
                    and entry['user_id'] != self.env.user.id
                ):
                    raise AccessError(
                        'Anda hanya dapat membuat pengajuan peminjaman untuk diri sendiri.'
                    )
                if entry.get('state', 'draft') != 'draft':
                    raise UserError(
                        'Pengguna biasa hanya dapat membuat peminjaman berstatus Draft.'
                    )
                entry['user_id'] = self.env.user.id
            elif entry.get('state', 'draft') != 'draft' and not self.env.context.get(
                'allow_loan_state_change'
            ):
                raise UserError('Pengajuan peminjaman baru harus dimulai dari status Draft.')

            asset = Asset.browse(entry.get('asset_id'))
            if not asset.exists():
                raise ValidationError('Aset yang dipilih tidak ditemukan.')
            if asset.state != 'available':
                raise ValidationError(
                    f'Aset "{asset.name}" tidak berstatus Tersedia dan tidak dapat dipinjam.'
                )

            if entry.get('name') in (None, False, '', '/', 'Baru'):
                entry['name'] = (
                    Sequence.next_by_code('ski.asset.loan', sequence_date=today_wib)
                    or 'Baru'
                )
            prepared_list.append(entry)

        return super().create(prepared_list)

    def write(self, vals):
        if set(vals).issubset(self.MAIL_ONLY_WRITE_FIELDS):
            return super().write(vals)

        allow_state_change = bool(self.env.context.get('allow_loan_state_change'))
        if (
            any(loan.state in ('returned', 'cancelled') for loan in self)
            and not allow_state_change
        ):
            raise UserError(
                'Peminjaman yang sudah Dikembalikan atau Dibatalkan tidak dapat diubah.'
            )

        if 'state' in vals and not allow_state_change:
            raise UserError('Status peminjaman tidak dapat diubah secara manual.')

        is_admin = self._is_asset_admin()
        if not is_admin and not self.env.su and not allow_state_change:
            if any(loan.state != 'draft' for loan in self):
                raise AccessError(
                    'Peminjaman yang sudah dikonfirmasi tidak dapat diubah oleh pengguna.'
                )
            if 'user_id' in vals and vals['user_id'] != self.env.user.id:
                raise AccessError('Anda tidak dapat memindahkan peminjaman ke pengguna lain.')

        if 'asset_id' in vals and not allow_state_change:
            if any(loan.state != 'draft' for loan in self):
                raise UserError(
                    'Aset hanya dapat diubah saat peminjaman masih berstatus Draft.'
                )
            new_asset = self.env['ski.asset'].sudo().browse(vals['asset_id'])
            if not new_asset.exists() or new_asset.state != 'available':
                raise ValidationError(
                    'Aset yang dipilih harus berstatus Tersedia.'
                )

        return super().write(vals)

    def unlink(self):
        for loan in self:
            if loan.state in ('returned', 'cancelled'):
                raise UserError(
                    'Peminjaman yang sudah Dikembalikan atau Dibatalkan tidak dapat dihapus.'
                )
            if loan.state in ('borrowed', 'late'):
                raise UserError(
                    'Peminjaman yang sedang aktif tidak dapat dihapus. Lakukan pengembalian terlebih dahulu.'
                )
        return super().unlink()

    def action_confirm(self):
        if not self._is_asset_admin():
            raise AccessError(
                'Hanya Aset / Administrator yang dapat melakukan Konfirmasi Pinjam.'
            )
        if not self:
            return

        asset_ids = sorted(set(self.mapped('asset_id').ids))
        self.env.cr.execute(
            'SELECT id FROM ski_asset WHERE id IN %s FOR UPDATE',
            (tuple(asset_ids),),
        )
        self.invalidate_model(['state'])
        self.mapped('asset_id').invalidate_model(['state'])

        today_wib = self._get_today_wib()
        seen_asset_ids = set()

        for loan in self:
            if loan.state != 'draft':
                raise UserError(
                    f'Peminjaman {loan.name} harus berstatus Draft untuk dikonfirmasi.'
                )
            asset = loan.asset_id.sudo()
            if asset.id in seen_asset_ids:
                raise ValidationError(
                    f'Aset "{asset.name}" tidak dapat dikonfirmasi untuk lebih dari satu peminjaman sekaligus.'
                )
            if asset.state != 'available':
                raise ValidationError(
                    f'Aset "{asset.name}" sedang berstatus {dict(asset._fields["state"].selection).get(asset.state)} dan tidak dapat dipinjam.'
                )
            active_loan_count = self.sudo().search_count(
                [
                    ('asset_id', '=', asset.id),
                    ('state', 'in', ('borrowed', 'late')),
                    ('id', '!=', loan.id),
                ]
            )
            if active_loan_count:
                raise ValidationError(
                    f'Aset "{asset.name}" sudah memiliki peminjaman aktif.'
                )
            seen_asset_ids.add(asset.id)

        for loan in self:
            target_state = 'late' if loan.date_due < today_wib else 'borrowed'
            loan.with_context(allow_loan_state_change=True).write(
                {'state': target_state}
            )
            loan.asset_id.sudo().with_context(allow_asset_state_change=True).write(
                {'state': 'borrowed'}
            )

    def action_return(self):
        if not self._is_asset_admin():
            raise AccessError(
                'Hanya Aset / Administrator yang dapat melakukan Pengembalian Aset.'
            )
        today_wib = self._get_today_wib()
        for loan in self:
            if loan.state not in ('borrowed', 'late'):
                raise UserError(
                    f'Peminjaman {loan.name} hanya dapat dikembalikan dari status Dipinjam atau Terlambat.'
                )
        for loan in self:
            loan.with_context(allow_loan_state_change=True).write(
                {
                    'state': 'returned',
                    'date_return': today_wib,
                }
            )
            loan.asset_id.sudo().with_context(allow_asset_state_change=True).write(
                {'state': 'available'}
            )

    def action_cancel(self):
        is_admin = self._is_asset_admin()
        for loan in self:
            if loan.state != 'draft':
                raise UserError(
                    'Hanya peminjaman berstatus Draft yang dapat dibatalkan.'
                )
            if not is_admin and loan.user_id != self.env.user:
                raise AccessError(
                    'Anda hanya dapat membatalkan pengajuan peminjaman milik sendiri.'
                )
        self.with_context(allow_loan_state_change=True).write({'state': 'cancelled'})

    @api.model
    def _cron_check_overdue_loans(self):
        today_wib = self._get_today_wib()
        newly_overdue = self.search(
            [
                ('state', '=', 'borrowed'),
                ('date_due', '<', today_wib),
            ]
        )
        if newly_overdue:
            newly_overdue.with_context(allow_loan_state_change=True).write(
                {'state': 'late'}
            )

        active_late = self.search(
            [
                ('state', '=', 'late'),
                ('date_return', '=', False),
            ]
        )
        for loan in active_late:
            expected_days = max(0, (today_wib - loan.date_due).days)
            expected_fine = expected_days * self.FINE_PER_DAY
            if loan.late_days != expected_days or loan.fine_amount != expected_fine:
                loan.with_context(allow_loan_state_change=True).write(
                    {
                        'late_days': expected_days,
                        'fine_amount': expected_fine,
                    }
                )
