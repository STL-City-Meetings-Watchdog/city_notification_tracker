import tempfile
import unittest
from pathlib import Path

from migrator import bodies
from tests.test_schema import DBTestCase, add_topic, count


def write_yaml(test, text):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / 'body_db_seeds.yaml'
    path.write_text(text, encoding='utf-8')
    return path


class LoadTests(unittest.TestCase):
    def test_the_real_file_loads(self):
        slugs = [b.slug for b in bodies.load()]
        self.assertIn('aldermen', slugs)
        self.assertEqual(len(slugs), len(set(slugs)))

    def rejects(self, text, fragment):
        path = write_yaml(self, text)
        with self.assertRaisesRegex(ValueError, fragment):
            bodies.load(path)

    def test_rejects_bad_files(self):
        self.rejects('just a string\n', 'top-level')
        self.rejects('bodies:\n  - {slug: a, title: A, matches: [x]}\n', 'unknown field')
        self.rejects('bodies:\n  - {slug: A, title: A}\n', 'slug')
        self.rejects('bodies:\n  - {slug: a}\n', 'title')
        self.rejects('bodies:\n  - {slug: a, title: A, match: "x"}\n', 'list of strings')
        self.rejects('bodies:\n  - {slug: a, title: A, match: ["("]}\n', 'bad pattern')
        self.rejects('bodies:\n  - {slug: a, title: A}\n  - {slug: a, title: B}\n', 'duplicate')
        self.rejects('bodies:\n  - {slug: a, title: A, parent: nope}\n', 'not a body')
        self.rejects('bodies:\n  - {slug: a, title: A, parent: b}\n'
                     '  - {slug: b, title: B, parent: a}\n', 'loops')

    def test_repeated_patterns_are_collapsed(self):
        path = write_yaml(self, "bodies:\n  - {slug: a, title: A, match: ['x', 'y', 'x']}\n")
        self.assertEqual(bodies.load(path)[0].match, ('x', 'y'))


class SeedTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()

    def seed(self, text):
        return bodies.seed(self.conn, bodies.load(write_yaml(self, text)))

    def parent_of(self, slug):
        row = self.conn.execute(
            "SELECT p.slug FROM topic_links l "
            "JOIN bodies c ON c.id = l.from_id JOIN bodies p ON p.id = l.to_id "
            "WHERE l.role = 'part_of' AND c.slug = ?", (slug,)).fetchone()
        return row[0] if row else None

    def matchers_of(self, slug):
        return sorted(tuple(r) for r in self.conn.execute(
            'SELECT m.field, m.pattern FROM body_matchers m '
            'JOIN bodies b ON b.id = m.body_id WHERE b.slug = ?', (slug,)))

    def test_seeding_the_real_file_twice_changes_nothing(self):
        wanted = bodies.load()
        bodies.seed(self.conn, wanted)
        tables = ('topics', 'bodies', 'topic_links', 'body_matchers')
        before = [count(self.conn, t) for t in tables]
        bodies.seed(self.conn, wanted)
        self.assertEqual(before, [count(self.conn, t) for t in tables])
        self.assertEqual(count(self.conn, 'bodies'), len(wanted))
        self.assertEqual(self.parent_of('budget'), 'aldermen')

    def test_seeding_the_real_file_again_records_nothing_in_history(self):
        bodies.seed(self.conn, bodies.load())
        before = count(self.conn, 'history')
        self.assertGreater(before, 0)
        bodies.seed(self.conn, bodies.load())
        self.assertEqual(count(self.conn, 'history'), before)

    def test_matchers_are_stored_by_field(self):
        self.seed("bodies:\n  - slug: a\n    title: A\n    match: ['x', 'y']\n"
                  "    description_match: ['d']\n    exclude: ['e']\n")
        self.assertEqual(self.matchers_of('a'),
                         [('description', 'd'), ('exclude', 'e'), ('title', 'x'), ('title', 'y')])

    def test_matchers_follow_the_file_in_both_directions(self):
        self.seed("bodies:\n  - {slug: a, title: A, match: ['x', 'y']}\n")
        self.seed("bodies:\n  - {slug: a, title: A, match: ['y', 'z']}\n")
        self.assertEqual(self.matchers_of('a'), [('title', 'y'), ('title', 'z')])
        self.seed('bodies:\n  - {slug: a, title: A}\n')
        self.assertEqual(self.matchers_of('a'), [])

    def test_matchers_go_when_their_body_does(self):
        ids = self.seed("bodies:\n  - {slug: a, title: A, match: ['x']}\n")
        self.conn.execute('DELETE FROM topics WHERE id = ?', (ids['a'],))
        self.assertEqual(count(self.conn, 'body_matchers'), 0)

    def test_parent_may_be_listed_after_its_child(self):
        self.seed('bodies:\n  - {slug: kid, title: Kid, parent: mom}\n'
                  '  - {slug: mom, title: Mom}\n')
        self.assertEqual(self.parent_of('kid'), 'mom')

    def test_title_is_updated_but_other_fields_are_not_clobbered(self):
        ids = self.seed('bodies:\n  - {slug: a, title: Old}\n')
        self.conn.execute("UPDATE topics SET summary = 'scraped', source_url = 'u' WHERE id = ?",
                          (ids['a'],))
        self.seed('bodies:\n  - {slug: a, title: New}\n')
        row = self.conn.execute('SELECT title, summary, source_url FROM topics WHERE id = ?',
                                (ids['a'],)).fetchone()
        self.assertEqual(tuple(row), ('New', 'scraped', 'u'))

    def test_changing_or_dropping_the_parent_is_followed(self):
        base = '  - {slug: a, title: A}\n  - {slug: b, title: B}\n'
        self.seed('bodies:\n' + base + '  - {slug: k, title: K, parent: a}\n')
        self.assertEqual(self.parent_of('k'), 'a')
        self.seed('bodies:\n' + base + '  - {slug: k, title: K, parent: b}\n')
        self.assertEqual(self.parent_of('k'), 'b')
        self.seed('bodies:\n' + base + '  - {slug: k, title: K}\n')
        self.assertIsNone(self.parent_of('k'))

    def snapshot(self):
        return [tuple(r) for r in self.conn.execute(
            'SELECT t.id, t.title, b.slug FROM topics t JOIN bodies b USING (id) ORDER BY t.id')], \
            sorted(tuple(r) for r in self.conn.execute('SELECT * FROM body_matchers')), \
            sorted(tuple(r) for r in self.conn.execute('SELECT * FROM topic_links'))

    def test_a_body_missing_from_the_file_is_an_error_and_nothing_changes(self):
        self.seed("bodies:\n  - {slug: a, title: A}\n  - {slug: b, title: B, match: ['x']}\n")
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "'b' \\(B\\)"):
            self.seed("bodies:\n  - {slug: a, title: Changed, match: ['new']}\n")
        self.assertEqual(self.snapshot(), before)   # the title edit was rolled back too

    def test_a_mistyped_slug_does_not_quietly_create_a_second_body(self):
        self.seed('bodies:\n  - {slug: aldermen, title: Board of Aldermen}\n')
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, 'aldermen'):
            self.seed('bodies:\n  - {slug: alderman, title: Board of Aldermen}\n')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(count(self.conn, 'bodies'), 1)

    def test_a_body_with_no_slug_counts_as_drift(self):
        add_topic(self.conn, 'body', 'Nameless')
        with self.assertRaisesRegex(RuntimeError, 'Nameless'):
            self.seed('bodies:\n  - {slug: a, title: A}\n')

    def test_the_connection_is_usable_after_the_error(self):
        self.seed('bodies:\n  - {slug: a, title: A}\n')
        with self.assertRaises(RuntimeError):
            self.seed('bodies:\n  - {slug: z, title: Z}\n')
        self.assertFalse(self.conn.in_transaction)
        self.seed('bodies:\n  - {slug: a, title: A2}\n')

    def test_adopts_a_body_that_already_exists_in_the_database(self):
        tid = add_topic(self.conn, 'body', 'Made by a scraper', slug='a')
        ids = self.seed('bodies:\n  - {slug: a, title: A}\n')
        self.assertEqual(ids['a'], tid)
        self.assertEqual(count(self.conn, 'bodies'), 1)


if __name__ == '__main__':
    unittest.main()
