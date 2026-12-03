import unittest

from migrator import bodies as seeder
from scraper import bodies
from shared import db
from tests.test_schema import DBTestCase, add_topic, count


class SeededDBTestCase(DBTestCase):
    """A database seeded from the real body_db_seeds.yaml, and matchers read back from it."""

    def setUp(self):
        self.conn = self.fresh_db()
        seeder.seed(self.conn, seeder.load())
        self.matchers = bodies.load_matchers(self.conn)


class LoadMatchersTests(SeededDBTestCase):
    def test_reads_rules_and_hierarchy_from_the_database(self):
        by_slug = {m.slug: m for m in self.matchers}
        self.assertEqual(by_slug['budget'].parent, 'aldermen')
        self.assertIsNone(by_slug['aldermen'].parent)
        self.assertTrue(by_slug['planning'].exclude)
        self.assertTrue(by_slug['aldermen'].description_match)

    def test_a_body_without_rules_is_loaded_but_matches_nothing(self):
        add_topic(self.conn, 'body', 'Hand made', slug='manual')
        matchers = bodies.load_matchers(self.conn)
        self.assertEqual([m for m in matchers if m.slug == 'manual'][0].match, ())
        self.assertEqual(bodies.classify(matchers, 'Hand made'), [])

    def test_a_bad_stored_pattern_is_reported_with_its_body(self):
        self.conn.execute(
            "INSERT INTO body_matchers (body_id, field, pattern) "
            "SELECT id, 'title', '(' FROM bodies WHERE slug = 'tif'")
        with self.assertRaisesRegex(RuntimeError, 'tif'):
            bodies.load_matchers(self.conn)

    def test_a_parent_cycle_in_the_database_does_not_hang_classify(self):
        # The schema cannot forbid one; the seeder never writes one.
        a = add_topic(self.conn, 'body', 'A', slug='cyc_a')
        b = add_topic(self.conn, 'body', 'B', slug='cyc_b')
        for child, parent in ((a, b), (b, a)):
            self.conn.execute(
                "INSERT INTO topic_links (from_id, from_kind, to_id, to_kind, role) "
                "VALUES (?, 'body', ?, 'body', 'part_of')", (child, parent))
        self.conn.execute("INSERT INTO body_matchers VALUES (?, 'title', 'cyc')", (a,))
        self.assertEqual(bodies.classify(bodies.load_matchers(self.conn), 'cyc'), ['cyc_a'])


class ClassifyTests(SeededDBTestCase):
    def classify(self, title, description=''):
        return bodies.classify(self.matchers, title, description)

    # Titles copied from the old stl-meetings database (2025-26), with what
    # each should be held by. Spellings, "&" vs "and", typos and the prefixes
    # and suffixes the city adds are all real.
    REAL_TITLES = [
        ('Full Board of Aldermen', ['aldermen']),
        ('Special Full Board of Aldermen', ['aldermen']),
        ('Full Board of Alderman Meeting', ['aldermen']),
        ('Full Board of Aldermen Meeting (Sine Die meeting - End of the 2026-2027 Legislative Session)',
         ['aldermen']),
        ('Budget & Public Employees Committee Meeting', ['budget']),
        ('Budget and Public Employees', ['budget']),
        ('Legislation & Rules Committee', ['legislation']),
        ('Legislative and Rules Committee Meeting', ['legislation']),
        ('Personnel & Administration Committee Meeting', ['personnel']),
        ('Personnel and Adminstration Committee', ['personnel']),
        ('Housing  Urban Development and Zoning', ['housing', 'zoning']),
        ('Special Housing, Urban Development & Zoning Committee', ['housing', 'zoning']),
        ('Public Safety Meeting', ['public_safety']),
        ('Public Safety Committee (CANCELED)', ['public_safety']),
        ('Health & Human Development Committee Meeting', ['health']),
        ('Health and Human Devlopment', ['health']),
        ('Transportation and Commerce', ['transport']),
        ('Public Infrastructure and Utilities', ['infrastructure']),
        ('Special Committee on Reducing Red Tape', ['redtape']),
        ('St. Louis Development Corporation Regular Board Meeting', ['sldc']),
        ('SLDC Executive Search Committee Meeting', ['sldc']),
        ('Special Land Clearance for Redevelopment Authority Board Meeting via ZOOM', ['lcra']),
        ('LCRA Revitalization Corporation Board Meeting', ['lcra']),
        ('CANCELED-Planned Industrial Expansion Authority Board Meeting Via ZOOM', ['piea']),
        ('CANCELED-Tax Increment Financing Commission Board Meeting Via ZOOM', ['tif']),
        ('Planning Commission Meeting', ['planning']),
        ('Planning Commission ZOUP Work Session', ['planning', 'zoning']),
        ('Informational Webinar: Updated Draft Zoning Regulations for Data Centers', ['zoning']),
        # Look like ours, are not.
        ('Professional Services Agreement Committee Meeting - Department of Health', []),
        ('City Health Insurance Committee Meeting', []),
        ('Joint Board of Health and Hospitals Meeting', []),
        ('Board of Health and Hospitals Meeting', []),
        ('MHM Subdistrict Commission Budget Committee Meeting', []),
        ('Board of Estimate and Apportionment Meeting and FY27 Budget Vote', []),
        ('Local Emergency Planning Commission Meeting', []),
        ('Selection Committee - RFPs for Neighborhood Planning 2026', []),
        ('Great Rivers Greenway - Personnel, Policy, & Procedures Committee Meeting', []),
        ('Saint Louis MHB Executive Committee and Housing Committee Joint Meeting', []),
        ('2026 Program Year CDBG Funding Priorities and CDBG (Non-Housing)', []),
        ('HHSBD Infrastructure Committee  Meeting', []),
        ('Industrial Development Authority Regular Board Meeting', []),
        ('Board of Public Service Meeting', []),
    ]

    def test_real_titles(self):
        for title, expected in self.REAL_TITLES:
            with self.subTest(title=title):
                self.assertEqual(sorted(self.classify(title)), sorted(expected))

    def test_patterns_are_case_insensitive(self):
        self.assertEqual(self.classify('PUBLIC SAFETY COMMITTEE'), ['public_safety'])

    def test_a_committee_wins_over_its_parent(self):
        self.assertEqual(self.classify('Aldermanic Budget and Public Employees Committee'),
                         ['budget'])

    def test_description_marks_a_committee_the_title_does_not_name(self):
        self.assertEqual(
            self.classify('Special Meeting',
                          'Notice of this Board of Aldermen Committee meeting...'),
            ['aldermen'])

    def test_boilerplate_description_does_not_leak_other_bodies(self):
        self.assertEqual(
            self.classify('Land Clearance for Redevelopment Authority',
                          'Rules mention the St. Louis Development Corporation.'),
            ['lcra'])

    def test_more_than_one_unrelated_body_can_match(self):
        self.assertEqual(sorted(self.classify('SLDC and TIF Commission Joint Meeting')),
                         ['sldc', 'tif'])

    def test_unknown_title_matches_nothing(self):
        self.assertEqual(self.classify('Library Board'), [])
        self.assertEqual(self.classify(None, None), [])


class AssignTests(SeededDBTestCase):
    def held_by(self, meeting_id):
        return sorted(r[0] for r in self.conn.execute(
            "SELECT b.slug FROM topic_links l JOIN bodies b ON b.id = l.to_id "
            "WHERE l.role = 'held_by' AND l.from_id = ?", (meeting_id,)))

    def assign(self, meeting_id, title, description=''):
        with db.transaction(self.conn):
            return bodies.assign_bodies(self.conn, self.matchers, meeting_id, title, description)

    def test_links_a_meeting_to_its_body(self):
        m = add_topic(self.conn, 'meeting', 'Full Board Meeting')
        self.assertEqual(self.assign(m, 'Full Board Meeting'), ['aldermen'])
        self.assertEqual(self.held_by(m), ['aldermen'])

    def test_reassigning_replaces_rather_than_accumulates(self):
        m = add_topic(self.conn, 'meeting', 'x')
        self.assign(m, 'Zoning Hearing')
        self.assign(m, 'Zoning Hearing')
        self.assertEqual(self.held_by(m), ['zoning'])
        self.assign(m, 'Public Safety Committee')
        self.assertEqual(self.held_by(m), ['public_safety'])

    def test_an_unmatched_meeting_is_kept_unlinked_and_logged(self):
        m = add_topic(self.conn, 'meeting', 'Library Board')
        with self.assertLogs('scraper.bodies', 'WARNING') as logs:
            self.assertEqual(self.assign(m, 'Library Board'), [])
        self.assertIn('Library Board', logs.output[0])
        self.assertEqual(self.held_by(m), [])
        self.assertEqual(count(self.conn, 'meetings'), 1)


if __name__ == '__main__':
    unittest.main()
