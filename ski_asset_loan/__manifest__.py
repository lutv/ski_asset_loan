{
    'name': 'Peminjaman Aset Kantor',
    'version': '19.0.1.0.0',
    'category': 'Operations',
    'summary': 'Modul peminjaman aset kantor, pengembalian, dan denda keterlambatan',
    'author': 'PT. Sarana Kentjana Indo',
    'depends': ['base', 'mail'],
    'data': [
        'security/ski_asset_loan_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/ir_cron_data.xml',
    ],
    'license': 'LGPL-3',
    'installable': True,
    'application': True,
}
