import unittest

from migrator import bodies as seeder
from scraper import bodies
from shared import db
from tests.test_history import history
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
        ('Housing  Urban Development and Zoning', ['housing']),
        ('Special Housing, Urban Development & Zoning Committee', ['housing']),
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
        ('Planning Commission ZOUP Work Session', ['planning']),
        # No body for the subject of zoning itself.
        ('Informational Webinar: Updated Draft Zoning Regulations for Data Centers', []),
        # Standing city boards and commissions.
        ('Weekly Board of Public Service Meeting - NO MEETING', ['board_public_service']),
        ('Board of Adjustment Public Notice - No Meeting', ['board_adjustment']),
        ('Board of Estimate and Apportionment Special Meeting May 6, 2026', ['board_estimate']),
        ('Board of Building Appeals - Canceled', ['board_building_appeals']),
        ('Civil Service Commission Public Hearing', ['civil_service']),
        ('LRA Regular Session Board Meeting', ['lra']),
        ('CANCELLED DUE TO LACK OF QUORUM - LRA Regular Session Board Meeting', ['lra']),
        ('CANCELED - St Louis Port Authority Regular Board Meeting', ['port_authority']),
        ('***Cancelled*** Industrial Development Authority Regular Board Meeting', ['ida']),
        ('Industrial Development Authority TEFRA Public Hearing - King Louis Square Apartments',
         ['ida']),
        ('Civilian Oversight Board Meeting', ['civilian_oversight']),
        ('*CANCELLED* (PRC) Program Review Committee Meeting', ['prc']),
        ('Building Energy Improvement Board Technical Subcommittee (TSC) Meeting',
         ['building_energy']),
        ('CANCELED - St Louis Local Development Regular Board Meeting', ['local_development']),
        ('CANCELED-Enhanced Enterprise Zone Commission Board Meeting via ZOOM',
         ['enhanced_enterprise_zone']),
        ('Detention Facilities Oversight Board Closed Meeting September 29, 2026',
         ['detention_oversight']),
        ('EMPLOYEES RETIREMENT SYSTEM BOARD OF TRUSTEES MEETING', ['ers']),
        ("Employees' Retirement System Board of Trustees Meeting", ['ers']),
        ('MEETING OF THE BOARD OF ELECTION COMMISSIONERS', ['election_commissioners']),
        ('Board Of Equalization Meeting', ['equalization']),
        # Agencies that post to the city's calendar.
        ('Holly Hills Special Business District Board Meeting', ['holly_hills_sbd']),
        ('SSBD Board of Commissioners Meeting', ['ssbd']),
        ('Soulard CID Board of Directors Meeting', ['soulard_cid']),
        ('Gardenside Subdivision SBD - Meeting of Board of Commissioners', ['gardenside_sbd']),
        ('Forest Park Advisory Board Meeting--CANCELLED', ['forest_park_advisory']),
        ('Carondelet Park Advisory Board Meeting', ['carondelet_park_advisory']),
        ('Tower Grove Park Board of Commissioners Meeting', ['tower_grove_park']),
        ('Saint Louis MHB Board of Trustees Meeting', ['mhb']),
        ('Saint Louis MHB Governance, Finance & Administration Committee Meeting', ['mhb']),
        ('St. Louis Workforce Development Board (SLWDB) Meeting', ['slwdb']),
        ('Finance Committee Meeting for the St. Louis Workforce Development Board', ['slwdb']),
        ('SLWDB WSPI Committee Meeting', ['slwdb']),
        ('WSPI Committee Meeting', ['slwdb']),
        ('Great Rivers Greenway - August 2026 Board of Directors Meeting',
         ['great_rivers_greenway']),
        ('Senior Fund of St. Louis City - Board of Directors Meeting', ['senior_fund']),
        ('St. Louis City Senior Fund Board of Directors', ['senior_fund']),
        ('SLAAA Board of Directors Meeting', ['slaaa']),
        ('St. Louis Area Agency on Aging Advisory Council Meeting', ['slaaa']),
        # Left unmatched on purpose: hearings, task forces, ad hoc selection committees.
        ('Conditional Use Hearing', []),
        ('Liquor application hearings for Full Drink/Sunday and Summer Garden Permit', []),
        ('Poet Laureate Task Force Meeting', []),
        ('DPS Board of Estimate and Apportionment Selection Committee Meeting', []),
        ('Violence Prevention PSA Selection Committee Meeting', []),
        # LRA is not the LCRA, and neither is the Industrial Development Authority the PIEA.
        ('LCRA Holdings Corporation Annual Board Mtg. Via ZOOM', ['lcra']),
        # Look like ours, are not.
        ('Professional Services Agreement Committee Meeting - Department of Health', []),
        ('City Health Insurance Committee Meeting', []),
        ('Industrial Development Authority TEFRA Public Hearing - Murphy Park Preservation',
         ['ida']),
        ('Board of Estimate and Apportionment Meeting and FY27 Budget Vote', ['board_estimate']),
        ('Local Emergency Planning Commission Meeting', ['lepc']),
        ('Selection Committee - RFPs for Neighborhood Planning 2026', []),
        ('Great Rivers Greenway - Personnel, Policy, & Procedures Committee Meeting',
         ['great_rivers_greenway']),
        ('Saint Louis MHB Executive Committee and Housing Committee Joint Meeting', ['mhb']),
        ('2026 Program Year CDBG Funding Priorities and CDBG (Non-Housing)', []),
        ('HHSBD Infrastructure Committee  Meeting', []),
        ('Industrial Development Authority Regular Board Meeting', ['ida']),
        ('Board of Public Service Meeting', ['board_public_service']),
        ('EMPLOYEE RETIREMENT SYSTEM BOARD OF TRUSTEES MEETING', ['ers']),
        ('Grove CID Executive & Finance Committee Meeting', ['grove_cid']),
        ('DTCID Board Meeting', ['dtcid']),
        ('Loughborough Commons CID Notice of Open Meeting 2.19.2026', ['loughborough_commons_cid']),
        ('Public Meeting / Open House for the Loughborough Bridge Reconstruction Project', []),
        ('4101 Laclede CID notice of open board meeting', ['laclede_4101_cid']),
        ('Euclid S CID Board Meeting', ['euclid_south_cid']),
        ('Central West End Southeast SBD Board Meeting', ['cwe_southeast_sbd']),
        ('St Louis Hills SBD Board Meeting', ['st_louis_hills_sbd']),
        ('STL Hills SBD Safety & Security Committee Meeting', ['st_louis_hills_sbd']),
        ("Employees' Retirement System Board of Trustees Meeting", ['ers']),
        # The city's own typo; not worth a pattern that would also catch other authorities.
        ('Industial Development Authority Regular Board Meeting Via Zoom - July 9, 2026', []),
        ('St. Louis Preservation Board Monthly Meeting', ['preservation_board']),
        ('Preservation Board Monthly Meeting', ['preservation_board']),
        ('CANCELLED: Soldiers Memorial Commission Meeting', ['soldiers_memorial']),
        ('STL Airport Commission Meeting - July 1, 2026 at 2:00 p.m.', ['airport_commission']),
        ('St. Louis Lambert International Airport Commission Meeting - June 3, 2026',
         ['airport_commission']),
        ('Affordable Housing Commission Meeting', ['affordable_housing']),
        ('***Canceled*** Clean Energy Development Board Quarterly Board Meeting', ['clean_energy']),
        ('Mechanical Board Meeting', ['mechanical_board']),
        ('Joint Board of Health and Hospitals Meeting', ['health_hospitals']),
        ('Board of Health and Hospitals Meeting - Nov. 19, 2026', ['health_hospitals']),
        ('Tornado Recovery Advisory Committee: Resident and Community Advisors Orientation',
         ['tornado_recovery_advisory']),
        ('November 2026 Quarterly Complete Streets Advisory Committee Meeting',
         ['complete_streets_advisory']),
        ('(Cancelled)  LGBTQIA+ Advisory Board Meeting', ['lgbtqia_advisory']),
        ('April 2026 Prop NS Stabilization Advisory Committee Meeting', ['prop_ns_advisory']),
        ('MHM Subdistrict Commission Budget Committee Meeting', ['mhm_subdistrict']),
        ('Subdistrict Audit Committee and MHM Subdistrict Commission Meeting',
         ['mhm_subdistrict']),
        # Not yet bodies: say so, so adding one later is a visible change.
        ('Monthly Municipal Judges meeting', []),
        ("Citizens' Advisory Committee for Capital Expenditures February 12, 2026",
         ['capital_citizens_advisory']),
        # The bare title is taken to be the capital one: the only one seen so far.
        ("Citizens' Advisory Committee Meeting", ['capital_citizens_advisory']),
        ('Citizens Advisory Committee Meeting', ['capital_citizens_advisory']),
        ('Grant Advisory Committee Meeting', []),
        ('Capital Committee Meeting March 23, 2026', ['capital_committee']),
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


class ReconcileTests(SeededDBTestCase):
    def held_by(self, meeting_id):
        return sorted(r[0] for r in self.conn.execute(
            "SELECT b.slug FROM topic_links l JOIN bodies b ON b.id = l.to_id "
            "WHERE l.role = 'held_by' AND l.from_id = ?", (meeting_id,)))

    def reconcile(self, meeting_id, title, description=''):
        with db.transaction(self.conn):
            return bodies.reconcile_held_by(self.conn, self.matchers, meeting_id, title, description)

    def test_links_a_meeting_to_its_body(self):
        m = add_topic(self.conn, 'meeting', 'Full Board Meeting')
        self.assertEqual(self.reconcile(m, 'Full Board Meeting'), ['aldermen'])
        self.assertEqual(self.held_by(m), ['aldermen'])

    def test_reconciling_replaces_rather_than_accumulates(self):
        m = add_topic(self.conn, 'meeting', 'x')
        self.reconcile(m, 'Board of Adjustment Meeting')
        self.reconcile(m, 'Board of Adjustment Meeting')
        self.assertEqual(self.held_by(m), ['board_adjustment'])
        self.reconcile(m, 'Public Safety Committee')
        self.assertEqual(self.held_by(m), ['public_safety'])

    def test_reconciling_again_with_nothing_new_writes_nothing(self):
        m = add_topic(self.conn, 'meeting', 'x')
        self.reconcile(m, 'Public Safety Committee')
        before = count(self.conn, 'history')
        self.assertEqual(self.reconcile(m, 'Public Safety Committee'), ['public_safety'])
        self.assertEqual(count(self.conn, 'history'), before)

    def test_only_the_difference_is_written(self):
        m = add_topic(self.conn, 'meeting', 'x')
        self.reconcile(m, 'SLDC and TIF Commission Joint Meeting')
        before = count(self.conn, 'history')
        self.assertEqual(self.reconcile(m, 'SLDC Board Meeting'), ['sldc'])  # drops tif, keeps sldc
        tif = next(b.id for b in self.matchers if b.slug == 'tif')
        written = history(self.conn)[before:]
        self.assertEqual([(t, row_id, op, d['to_id']) for t, row_id, op, d in written],
                         [('topic_links', m, 'D', tif)])

    def test_an_unmatched_meeting_is_kept_unlinked(self):
        m = add_topic(self.conn, 'meeting', 'Library Board')
        self.assertEqual(self.reconcile(m, 'Library Board'), [])
        self.assertEqual(self.held_by(m), [])
        self.assertEqual(count(self.conn, 'meetings'), 1)


if __name__ == '__main__':
    unittest.main()
