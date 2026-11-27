from datetime import date, timedelta
from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'ski_asset_loan')
class TestSkiAssetLoan(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Category = cls.env['ski.asset.category']
        cls.Asset = cls.env['ski.asset']
        cls.Loan = cls.env['ski.asset.loan']

        group_user = cls.env.ref('ski_asset_loan.group_asset_user')
        group_admin = cls.env.ref('ski_asset_loan.group_asset_admin')

        cls.admin_user = cls.env['res.users'].create({
            'name': 'Admin Aset Test',
            'login': 'admin_aset_test',
            'email': 'admin_aset_test@example.com',
            'group_ids': [(6, 0, [group_admin.id])],
        })
        cls.user_a = cls.env['res.users'].create({
            'name': 'Karyawan Satu',
            'login': 'karyawan_satu_test',
            'email': 'karyawan1_test@example.com',
            'group_ids': [(6, 0, [group_user.id])],
        })
        cls.user_b = cls.env['res.users'].create({
            'name': 'Karyawan Dua',
            'login': 'karyawan_dua_test',
            'email': 'karyawan2_test@example.com',
            'group_ids': [(6, 0, [group_user.id])],
        })

        cls.cat_laptop = cls.Category.create({'name': 'Laptop Test'})
        cls.cat_kamera = cls.Category.create({'name': 'Kamera Test'})

        cls.asset_laptop = cls.Asset.create({
            'name': 'ThinkPad E14 Test',
            'code': 'TST-0001',
            'category_id': cls.cat_laptop.id,
        })
        cls.asset_kamera = cls.Asset.create({
            'name': 'Sony A6400 Test',
            'code': 'TST-0002',
            'category_id': cls.cat_kamera.id,
        })

    def test_01_asset_code_uniqueness_normalization_and_restrict(self):
        with self.assertRaises(ValidationError):
            self.Asset.create({
                'name': 'Duplicate With Spaces',
                'code': '  TST-0001  ',
                'category_id': self.cat_laptop.id,
            })

        with self.assertRaises(ValidationError):
            self.Asset.create({
                'name': 'Blank Code',
                'code': '   ',
                'category_id': self.cat_laptop.id,
            })

        with self.assertRaises(ValidationError):
            self.asset_kamera.write({'code': 'TST-0001'})

        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.cat_laptop.unlink()

        with freeze_time('2026-03-05 03:00:00'):
            self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 7),
            })
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.asset_laptop.unlink()

    def test_02_asset_state_lock_and_damage_transitions(self):
        with self.assertRaises(ValidationError):
            self.Asset.create({
                'name': 'Invalid Initial State',
                'code': 'TST-0099',
                'state': 'borrowed',
            })

        with self.assertRaises(UserError):
            self.asset_laptop.write({'state': 'damaged'})

        asset_admin = self.asset_laptop.with_user(self.admin_user)
        asset_admin.action_mark_damaged()
        self.assertEqual(asset_admin.state, 'damaged')

        with self.assertRaises(UserError):
            asset_admin.action_mark_damaged()

        asset_admin.action_mark_available()
        self.assertEqual(asset_admin.state, 'available')

        with self.assertRaises(UserError):
            asset_admin.action_mark_available()

        with freeze_time('2026-03-05 03:00:00'):
            loan = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 7),
            })
            loan.with_user(self.admin_user).action_confirm()

        with self.assertRaises(UserError):
            asset_admin.action_mark_damaged()

        action = asset_admin.action_view_loans()
        self.assertEqual(action['res_model'], 'ski.asset.loan')
        self.assertEqual(action['domain'], [('asset_id', '=', self.asset_laptop.id)])

    def test_03_sequence_wib_boundary_batch_and_copy(self):
        with freeze_time('2026-12-31 18:00:00'):
            loans = self.Loan.with_user(self.admin_user).create([
                {
                    'user_id': self.user_a.id,
                    'asset_id': self.asset_laptop.id,
                    'date_due': date(2027, 1, 4),
                },
                {
                    'user_id': self.user_b.id,
                    'asset_id': self.asset_kamera.id,
                    'date_due': date(2027, 1, 4),
                },
            ])
            self.assertEqual(loans[0].date_borrow, date(2027, 1, 1))
            self.assertRegex(loans[0].name, r'^PINJ/2027/\d{4}$')
            self.assertRegex(loans[1].name, r'^PINJ/2027/\d{4}$')
            self.assertNotEqual(loans[0].name, loans[1].name)

            loans[0].action_confirm()
            with freeze_time('2027-01-03 17:30:00'):
                loans[0].action_return()
            self.assertEqual(loans[0].date_return, date(2027, 1, 4))

            copied = loans[0].copy()
            self.assertEqual(copied.state, 'draft')
            self.assertFalse(copied.date_return)
            self.assertEqual(copied.late_days, 0)
            self.assertEqual(copied.fine_amount, 0.0)
            self.assertNotEqual(copied.name, loans[0].name)

    def test_04_date_validation_boundaries(self):
        with freeze_time('2026-03-01 03:00:00'):
            with self.assertRaises(ValidationError):
                self.Loan.with_user(self.user_a).create({
                    'asset_id': self.asset_laptop.id,
                    'date_borrow': date(2026, 3, 5),
                    'date_due': date(2026, 3, 4),
                })

            same_day = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 5),
            })
            self.assertEqual(same_day.date_due, date(2026, 3, 5))

            seven_days = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_kamera.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 12),
            })
            self.assertEqual(
                (seven_days.date_due - seven_days.date_borrow).days,
                7,
            )

            with self.assertRaises(ValidationError):
                self.Loan.with_user(self.user_a).create({
                    'asset_id': self.asset_laptop.id,
                    'date_borrow': date(2026, 3, 5),
                    'date_due': date(2026, 3, 13),
                })

    def test_05_workflow_double_booking_and_db_partial_index(self):
        self.env.cr.execute(
            """
            SELECT indexname FROM pg_indexes
            WHERE tablename = 'ski_asset_loan'
              AND indexname = 'ski_asset_loan_active_asset_uniq'
            """
        )
        self.assertTrue(self.env.cr.fetchone())

        with freeze_time('2026-03-05 03:00:00'):
            draft_one = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 10),
            })
            draft_two = self.Loan.with_user(self.user_b).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 9),
            })

            with self.assertRaises(UserError):
                draft_one.with_user(self.admin_user).write({'state': 'borrowed'})

            with self.assertRaises(ValidationError):
                (draft_one | draft_two).with_user(self.admin_user).action_confirm()
            self.assertEqual(draft_one.state, 'draft')
            self.assertEqual(draft_two.state, 'draft')

            draft_one.with_user(self.admin_user).action_confirm()
            self.assertEqual(draft_one.state, 'borrowed')
            self.assertEqual(self.asset_laptop.state, 'borrowed')

            with self.assertRaises(ValidationError):
                draft_two.with_user(self.admin_user).action_confirm()

            with self.assertRaises(ValidationError):
                self.Loan.with_user(self.user_b).create({
                    'asset_id': self.asset_laptop.id,
                    'date_borrow': date(2026, 3, 5),
                    'date_due': date(2026, 3, 8),
                })

            with self.assertRaises(UserError):
                draft_one.with_user(self.admin_user).action_cancel()

            draft_one.with_user(self.admin_user).action_return()
            self.assertEqual(draft_one.state, 'returned')
            self.assertEqual(self.asset_laptop.state, 'available')

            with self.assertRaises(UserError):
                draft_two.with_user(self.admin_user).action_return()

            self.asset_kamera.with_user(self.admin_user).action_mark_damaged()
            with self.assertRaises(ValidationError):
                self.Loan.with_user(self.user_a).create({
                    'asset_id': self.asset_kamera.id,
                    'date_borrow': date(2026, 3, 5),
                    'date_due': date(2026, 3, 8),
                })
            self.asset_kamera.with_user(self.admin_user).action_mark_available()

            overdue_draft = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_kamera.id,
                'date_borrow': date(2026, 3, 1),
                'date_due': date(2026, 3, 3),
            })
            overdue_draft.with_user(self.admin_user).action_confirm()
            self.assertEqual(overdue_draft.state, 'late')
            self.assertEqual(overdue_draft.late_days, 2)
            self.assertEqual(overdue_draft.fine_amount, 20000.0)

    def test_06_fine_calculation_cron_idempotency_and_read_group(self):
        with freeze_time('2026-03-05 03:00:00'):
            loan_ontime = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 10),
            })
            loan_ontime.with_user(self.admin_user).action_confirm()

        with freeze_time('2026-03-10 03:00:00'):
            self.Loan._cron_check_overdue_loans()
            self.assertEqual(loan_ontime.state, 'borrowed')
            self.assertEqual(loan_ontime.fine_amount, 0.0)
            loan_ontime.with_user(self.admin_user).action_return()
            self.assertEqual(loan_ontime.late_days, 0)
            self.assertEqual(loan_ontime.fine_amount, 0.0)

        with freeze_time('2026-03-05 03:00:00'):
            loan_late = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 10),
            })
            loan_late.with_user(self.admin_user).action_confirm()

            draft_ignored = self.Loan.with_user(self.user_b).create({
                'asset_id': self.asset_kamera.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 8),
            })
            cancelled_ignored = self.Loan.with_user(self.user_b).create({
                'asset_id': self.asset_kamera.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 8),
            })
            cancelled_ignored.with_user(self.user_b).action_cancel()

        with freeze_time('2026-03-11 03:00:00'):
            self.Loan._cron_check_overdue_loans()
            self.assertEqual(loan_late.state, 'late')
            self.assertEqual(loan_late.late_days, 1)
            self.assertEqual(loan_late.fine_amount, 10000.0)
            self.assertEqual(draft_ignored.state, 'draft')
            self.assertEqual(draft_ignored.fine_amount, 0.0)
            self.assertEqual(cancelled_ignored.state, 'cancelled')
            self.assertEqual(cancelled_ignored.fine_amount, 0.0)

            msg_count_before = len(loan_late.message_ids)
            self.Loan._cron_check_overdue_loans()
            self.assertEqual(len(loan_late.message_ids), msg_count_before)

        with freeze_time('2026-03-13 03:00:00'):
            self.Loan._cron_check_overdue_loans()
            self.assertEqual(loan_late.late_days, 3)
            self.assertEqual(loan_late.fine_amount, 30000.0)
            loan_late.with_user(self.admin_user).action_return()
            self.assertEqual(loan_late.state, 'returned')
            self.assertEqual(loan_late.date_return, date(2026, 3, 13))
            self.assertEqual(loan_late.late_days, 3)
            self.assertEqual(loan_late.fine_amount, 30000.0)

        with freeze_time('2026-03-14 03:00:00'):
            direct_overdue_return = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 14),
                'date_due': date(2026, 3, 15),
            })
            direct_overdue_return.with_user(self.admin_user).action_confirm()
        with freeze_time('2026-03-17 03:00:00'):
            direct_overdue_return.with_user(self.admin_user).action_return()
            self.assertEqual(direct_overdue_return.late_days, 2)
            self.assertEqual(direct_overdue_return.fine_amount, 20000.0)

        grouped = self.Loan.with_user(self.admin_user).formatted_read_group(
            domain=[('id', 'in', [loan_late.id, direct_overdue_return.id, draft_ignored.id])],
            groupby=['user_id'],
            aggregates=['fine_amount:sum'],
        )
        totals_by_user = {
            row['user_id'][0]: row['fine_amount:sum']
            for row in grouped
        }
        self.assertEqual(totals_by_user[self.user_a.id], 50000.0)
        self.assertEqual(totals_by_user[self.user_b.id], 0.0)

    def test_07_immutability_and_role_access_control(self):
        with self.assertRaises(AccessError):
            self.Category.with_user(self.user_a).create({'name': 'Unauthorized'})
        with self.assertRaises(AccessError):
            self.Asset.with_user(self.user_a).create({
                'name': 'Unauthorized Asset',
                'code': 'TST-UNAUTH',
            })
        with self.assertRaises(AccessError):
            self.asset_laptop.with_user(self.user_a).write({'note': 'Edited'})
        with self.assertRaises(AccessError):
            self.asset_laptop.with_user(self.user_a).action_mark_damaged()
        with self.assertRaises(AccessError):
            self.asset_laptop.with_user(self.user_a).action_mark_available()

        with self.assertRaises(AccessError):
            self.Loan.with_user(self.user_a).create({
                'user_id': self.user_b.id,
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 7),
            })

        with freeze_time('2026-03-05 03:00:00'):
            loan_a = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 7),
            })
            loan_b = self.Loan.with_user(self.user_b).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 8),
            })

        visible_a = self.Loan.with_user(self.user_a).search([('id', 'in', [loan_a.id, loan_b.id])])
        self.assertEqual(visible_a, loan_a)
        self.assertEqual(self.asset_laptop.with_user(self.user_a).loan_count, 1)
        self.asset_laptop.invalidate_recordset(['loan_count', 'loan_ids'])
        self.assertEqual(self.asset_laptop.with_user(self.admin_user).loan_count, 2)

        with self.assertRaises(AccessError):
            loan_a.with_user(self.user_a).write({'user_id': self.user_b.id})
        with self.assertRaises(AccessError):
            loan_a.with_user(self.user_a).action_confirm()
        with self.assertRaises(AccessError):
            loan_b.with_user(self.user_a).action_cancel()

        loan_b.with_user(self.user_b).action_cancel()
        self.assertEqual(loan_b.state, 'cancelled')
        with self.assertRaises(UserError):
            loan_b.with_user(self.admin_user).write({'notes': 'Ubah dibatalkan'})
        with self.assertRaises(UserError):
            loan_b.with_user(self.admin_user).unlink()

        loan_a.with_user(self.admin_user).action_confirm()
        with self.assertRaises(AccessError):
            loan_a.with_user(self.user_a).write({'date_due': date(2026, 3, 12)})
        with self.assertRaises(AccessError):
            loan_a.with_user(self.user_a).action_return()
        with self.assertRaises(UserError):
            loan_a.with_user(self.admin_user).unlink()

        with freeze_time('2026-03-07 03:00:00'):
            loan_a.with_user(self.admin_user).action_return()

        with self.assertRaises(UserError):
            loan_a.with_user(self.admin_user).write({'notes': 'Ubah selesai'})
        with self.assertRaises(UserError):
            loan_a.with_user(self.admin_user).unlink()

        msg = loan_a.with_user(self.admin_user).message_post(body='Catatan audit pasca pengembalian')
        self.assertTrue(msg.exists())

    def test_08_chatter_and_pdf_report(self):
        with freeze_time('2026-03-05 03:00:00'):
            loan = self.Loan.with_user(self.user_a).create({
                'asset_id': self.asset_laptop.id,
                'date_borrow': date(2026, 3, 5),
                'date_due': date(2026, 3, 8),
                'notes': 'Presentasi ke klien',
            })
            loan.with_user(self.admin_user).action_confirm()

        self.assertTrue(loan.message_ids)
        report = self.env.ref('ski_asset_loan.action_report_asset_loan')
        self.assertEqual(report.report_type, 'qweb-pdf')
        html_bytes, report_type = self.env['ir.actions.report']._render_qweb_html(
            'ski_asset_loan.action_report_asset_loan',
            loan.ids,
        )
        self.assertEqual(report_type, 'html')
        self.assertIn(b'BUKTI PEMINJAMAN ASET KANTOR', html_bytes)
        self.assertIn(loan.name.encode(), html_bytes)
        self.assertIn(self.user_a.name.encode(), html_bytes)
        self.assertIn(self.asset_laptop.code.encode(), html_bytes)
