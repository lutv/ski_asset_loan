from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class SkiAsset(models.Model):
    _name = 'ski.asset'
    _description = 'Aset Kantor'
    _order = 'code, name'

    name = fields.Char(string='Nama Aset', required=True)
    code = fields.Char(string='Kode Aset', required=True, copy=False)
    category_id = fields.Many2one(
        'ski.asset.category',
        string='Kategori',
        ondelete='restrict',
    )
    state = fields.Selection(
        [
            ('available', 'Tersedia'),
            ('borrowed', 'Dipinjam'),
            ('damaged', 'Rusak'),
        ],
        string='Status',
        default='available',
        required=True,
        readonly=True,
        copy=False,
    )
    loan_ids = fields.One2many(
        'ski.asset.loan',
        'asset_id',
        string='Riwayat Peminjaman',
    )
    loan_count = fields.Integer(
        string='Jumlah Peminjaman',
        compute='_compute_loan_count',
    )
    note = fields.Text(string='Catatan Kondisi Aset')

    _code_uniq = models.Constraint(
        'unique(code)',
        'Kode aset sudah digunakan dan harus unik.',
    )

    @api.depends('loan_ids')
    def _compute_loan_count(self):
        Loan = self.env['ski.asset.loan']
        for asset in self:
            asset.loan_count = Loan.search_count([('asset_id', '=', asset.id)])

    @api.constrains('code')
    def _check_unique_code(self):
        for asset in self:
            if not asset.code or not asset.code.strip():
                raise ValidationError('Kode aset tidak boleh kosong.')
            duplicate = self.search(
                [('code', '=', asset.code), ('id', '!=', asset.id)],
                limit=1,
            )
            if duplicate:
                raise ValidationError(
                    f'Kode aset "{asset.code}" sudah digunakan oleh aset lain.'
                )

    @api.model_create_multi
    def create(self, vals_list):
        normalized_list = []
        seen_codes = set()
        for vals in vals_list:
            entry = dict(vals)
            if 'code' in entry and isinstance(entry['code'], str):
                entry['code'] = entry['code'].strip()
            code_val = entry.get('code')
            if not code_val:
                raise ValidationError('Kode aset tidak boleh kosong.')
            if code_val in seen_codes or self.sudo().search_count(
                [('code', '=', code_val)]
            ):
                raise ValidationError(
                    f'Kode aset "{code_val}" sudah digunakan oleh aset lain.'
                )
            seen_codes.add(code_val)
            if entry.get('state') == 'borrowed' and not self.env.context.get(
                'allow_asset_state_change'
            ):
                raise ValidationError(
                    'Aset baru tidak dapat dibuat langsung dengan status Dipinjam.'
                )
            normalized_list.append(entry)
        return super().create(normalized_list)

    def write(self, vals):
        updated_vals = dict(vals)
        if 'state' in updated_vals and not self.env.context.get(
            'allow_asset_state_change'
        ):
            raise UserError('Status aset tidak dapat diubah secara manual.')
        if 'code' in updated_vals:
            code_val = (
                updated_vals['code'].strip()
                if isinstance(updated_vals['code'], str)
                else ''
            )
            if not code_val:
                raise ValidationError('Kode aset tidak boleh kosong.')
            if len(self) > 1 or self.sudo().search_count(
                [('code', '=', code_val), ('id', 'not in', self.ids)]
            ):
                raise ValidationError(
                    f'Kode aset "{code_val}" sudah digunakan oleh aset lain.'
                )
            updated_vals['code'] = code_val
        return super().write(updated_vals)

    def _ensure_admin_group(self):
        if not self.env.user.has_group('ski_asset_loan.group_asset_admin'):
            raise AccessError(
                'Hanya Aset / Administrator yang dapat mengubah kondisi status aset.'
            )

    def action_mark_damaged(self):
        self._ensure_admin_group()
        Loan = self.env['ski.asset.loan'].sudo()
        for asset in self:
            if asset.state != 'available':
                raise UserError(
                    'Aset hanya dapat ditandai Rusak jika berstatus Tersedia.'
                )
            active_loan = Loan.search_count(
                [
                    ('asset_id', '=', asset.id),
                    ('state', 'in', ('borrowed', 'late')),
                ]
            )
            if active_loan:
                raise UserError(
                    'Aset tidak dapat ditandai Rusak karena masih memiliki peminjaman aktif.'
                )
        self.with_context(allow_asset_state_change=True).write({'state': 'damaged'})

    def action_mark_available(self):
        self._ensure_admin_group()
        for asset in self:
            if asset.state != 'damaged':
                raise UserError(
                    'Hanya aset berstatus Rusak yang dapat dikembalikan ke status Tersedia.'
                )
        self.with_context(allow_asset_state_change=True).write({'state': 'available'})

    def action_view_loans(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': f'Riwayat Peminjaman - {self.name}',
            'res_model': 'ski.asset.loan',
            'view_mode': 'list,form',
            'domain': [('asset_id', '=', self.id)],
            'context': {'default_asset_id': self.id},
        }
