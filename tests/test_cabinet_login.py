"""Проверка входа в личный кабинет: python3 -m unittest discover -s tests"""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

import cabinet_login  # noqa: E402

SUB_ID = 'fd25211659d54837'


def make_db(path, settings):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE settings (key TEXT, value TEXT)')
    con.execute('CREATE TABLE inbounds (settings TEXT)')
    con.executemany('INSERT INTO settings VALUES (?, ?)', settings.items())
    clients = [{'email': 'Neo_IM', 'subId': SUB_ID}, {'email': 'nosub'}]
    for _ in range(2):  # один клиент во всех инбаундах
        con.execute('INSERT INTO inbounds VALUES (?)', (json.dumps({'clients': clients}),))
    con.execute('INSERT INTO inbounds VALUES (?)', ('not json',))
    con.commit()
    con.close()


class CabinetLoginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / 'x-ui.db')
        make_db(self.db, {'subPath': '/h0ferujzf2c48q7s/', 'webPort': '1'})
        self.settings, self.clients = cabinet_login.read_db(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def login(self, login, password, settings=None):
        return cabinet_login.check_login(
            settings or self.settings, self.clients, login, password, 'example.com')

    def test_success_redirects_to_subscription(self):
        url = 'https://example.com:2096/h0ferujzf2c48q7s/' + SUB_ID
        self.assertEqual(self.login('Neo_IM', SUB_ID), url)

    def test_login_case_spaces_and_at_sign(self):
        self.assertIsNotNone(self.login('  @neo_im ', f' {SUB_ID} '))

    def test_password_is_exact(self):
        self.assertIsNone(self.login('Neo_IM', SUB_ID.upper()))
        self.assertIsNone(self.login('Neo_IM', SUB_ID[:-1]))

    def test_rejected(self):
        for login, password in [('ghost', SUB_ID), ('nosub', ''), ('', SUB_ID), ('Neo_IM', '')]:
            with self.subTest(login=login):
                self.assertIsNone(self.login(login, password))

    def test_subscription_disabled(self):
        self.assertIsNone(self.login('Neo_IM', SUB_ID, {**self.settings, 'subEnable': 'false'}))

    def test_sub_url_port_and_defaults(self):
        self.assertEqual(cabinet_login.sub_url({}, 'a b', 'd.com'), 'https://d.com:2096/sub/a%20b')
        self.assertEqual(
            cabinet_login.sub_url({'subPort': '443', 'subPath': 'p'}, 'x', 'd.com'), 'https://d.com/p/x')


if __name__ == '__main__':
    unittest.main()
