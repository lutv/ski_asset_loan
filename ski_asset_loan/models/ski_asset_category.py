from odoo import fields, models


class SkiAssetCategory(models.Model):
    _name = 'ski.asset.category'
    _description = 'Kategori Aset'
    _order = 'name'

    name = fields.Char(string='Nama Kategori', required=True)
    asset_ids = fields.One2many('ski.asset', 'category_id', string='Daftar Aset')

    _name_uniq = models.Constraint(
        'unique(name)',
        'Nama kategori aset sudah digunakan.',
    )
