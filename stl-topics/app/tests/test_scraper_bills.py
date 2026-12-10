import unittest
from datetime import date

from scraper import bills
from tests.bill_fixtures import bill_page, index_page
from tests.test_schema import DBTestCase, count


class ParseTests(unittest.TestCase):
    def test_the_index_gives_each_bbid_once(self):
        self.assertEqual(bills.parse_index(index_page('501', '502', '501')), ['501', '502'])

    def test_a_session_with_no_bills_is_not_an_error(self):
        self.assertEqual(bills.parse_index(index_page()), [])

    def test_a_page_with_no_table_is_an_error(self):
        with self.assertRaises(ValueError):
            bills.parse_index(b'<h1>Site maintenance</h1>')

    def test_a_bill_page(self):
        bill = bills.parse_bill(bill_page(timeline=[
            ('05/01/2026', 'First Reading'),
            ('05/13/2026', 'Committee Hearing', 'Budget and Public Employees Committee')]), '501')
        self.assertEqual((bill.key, bill.number, bill.session, bill.title),
                         ('501', '11', '2026-2027', 'Speed Humps'))
        self.assertEqual(bill.summary, 'Directs the installation of speed humps.')
        self.assertEqual(bill.sponsors, 'Jane Doe, John Roe')
        self.assertEqual((bill.introduced_on, bill.status), ('2026-05-01', 'Committee Hearing'))
        self.assertEqual(bill.url, bills.DETAIL_URL.format('501'))
        self.assertEqual(bill.actions, (
            bills.Action(date(2026, 5, 1), 'First Reading', None),
            bills.Action(date(2026, 5, 13), 'Committee Hearing', 'Budget and Public Employees Committee')))

    def test_a_page_that_is_not_a_bill_is_an_error(self):
        with self.assertRaises(ValueError):
            bills.parse_bill(b'<h1>Page not found</h1>', '501')


class SyncTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        self.pages = {bills.INDEX_URL: index_page('501'),
                      bills.DETAIL_URL.format('501'): bill_page()}

    def sync(self):
        return bills.sync(self.conn, self.pages.__getitem__)

    def test_saves_a_bill_once_and_writes_nothing_when_nothing_changed(self):
        self.assertEqual((self.sync().created, count(self.conn, 'bills')), (1, 1))
        before = count(self.conn, 'history')
        again = self.sync()
        self.assertEqual((again.created, again.updated, count(self.conn, 'bills')), (0, 1, 1))
        self.assertEqual(count(self.conn, 'history'), before)

    def test_a_new_status_is_recorded(self):
        self.sync()
        before = count(self.conn, 'history')
        self.pages[bills.DETAIL_URL.format('501')] = bill_page(status='Perfection')
        self.sync()
        row, = self.conn.execute('SELECT table_name, op FROM history WHERE id > ?', (before,))
        self.assertEqual(tuple(row), ('bills', 'U'))

    def test_one_bad_bill_does_not_stop_the_others(self):
        self.pages[bills.INDEX_URL] = index_page('500', '501')
        self.pages[bills.DETAIL_URL.format('500')] = b'<h1>Error</h1>'
        with self.assertLogs('scraper.bills', 'ERROR'):
            result = self.sync()
        self.assertEqual((result.created, result.failed), (1, 1))
        self.assertEqual([b.key for _, b in result.bills], ['501'])


if __name__ == '__main__':
    unittest.main()
