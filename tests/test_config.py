# coding: utf-8
"""Pure helpers in mcpd.config and the panel identity readers in mcpd.panel_client."""

import unittest

from support import FakePanel

from mcpd import config as cfg
from mcpd.panel_client import panel_hosts


class ClientNameTest(unittest.TestCase):
    def test_the_default_name_is_aapanel_without_a_domain(self):
        self.assertEqual(cfg.default_client_name(''), 'aapanel')

    def test_the_default_name_is_a_slug_of_the_domain(self):
        self.assertEqual(cfg.default_client_name('Panel.Example.com'),
                         'aapanel-panel-example-com')

    def test_the_default_name_fits_the_mcp_limit(self):
        name = cfg.default_client_name('a' * 70 + '.example.com')
        self.assertLessEqual(len(name), 64)
        self.assertFalse(name.endswith('-'))
        self.assertTrue(cfg.valid_client_name(name))

    def test_valid_names(self):
        for name in ('aapanel', 'prod-panel', 'panel_2', 'A1', 'x' * 64):
            self.assertTrue(cfg.valid_client_name(name), name)

    def test_invalid_names(self):
        for name in ('', 'my panel', 'a/b', 'x' * 65, 'pänel', 'a.b'):
            self.assertFalse(cfg.valid_client_name(name), repr(name))

    def test_the_stored_name_wins_when_valid(self):
        config = {'client': {'name': 'prod'}}
        self.assertEqual(cfg.client_name(config, 'panel.example.com'), 'prod')

    def test_an_empty_stored_name_falls_back_to_the_domain(self):
        config = {'client': {'name': ''}}
        self.assertEqual(cfg.client_name(config, 'panel.example.com'),
                         'aapanel-panel-example-com')

    def test_the_client_section_has_an_empty_default(self):
        # Empty means "follow the panel domain". A literal default here would pin every
        # install to one name and defeat the point of deriving it.
        self.assertEqual(cfg.DEFAULT_CONFIG['client'], {'name': ''})


class PanelHostsTest(unittest.TestCase):
    def setUp(self):
        self.panel = FakePanel()

    def tearDown(self):
        self.panel.stop()

    def test_nothing_known_gives_empty_strings(self):
        self.assertEqual(panel_hosts(), {'domain': '', 'ip': '', 'host': ''})

    def test_the_domain_is_preferred_over_the_ip(self):
        self.panel.bind_domain('panel.example.com')
        self.panel.set_public_ip('203.0.113.5')
        hosts = panel_hosts()
        self.assertEqual(hosts['domain'], 'panel.example.com')
        self.assertEqual(hosts['ip'], '203.0.113.5')
        self.assertEqual(hosts['host'], 'panel.example.com')

    def test_the_ip_is_used_when_no_domain_is_bound(self):
        self.panel.set_public_ip('203.0.113.5')
        self.assertEqual(panel_hosts()['host'], '203.0.113.5')

    def test_the_domain_is_normalised(self):
        self.panel.bind_domain('  https://Panel.Example.com:8888/  ')
        self.assertEqual(panel_hosts()['domain'], 'panel.example.com')

    def test_garbage_in_domain_conf_is_ignored(self):
        self.panel.bind_domain('not a domain')
        self.panel.set_public_ip('203.0.113.5')
        hosts = panel_hosts()
        self.assertEqual(hosts['domain'], '')
        self.assertEqual(hosts['host'], '203.0.113.5')

    def test_only_the_first_ip_line_counts(self):
        self.panel.set_public_ip('203.0.113.5\n198.51.100.7')
        self.assertEqual(panel_hosts()['ip'], '203.0.113.5')


if __name__ == '__main__':
    unittest.main()
