# coding: utf-8
"""The panel-side control surface that index.html calls."""

import json
import os
import unittest

from support import FakePanel, basic_routes

import aapanel_mcp_main
from mcpd import config as cfg


class Args(dict):
    """Stands in for aaPanel's dict_obj, which allows both attribute and item access."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)


class ControlSurfaceTest(unittest.TestCase):
    def setUp(self):
        self.panel = FakePanel()
        basic_routes(self.panel)
        self.plugin = aapanel_mcp_main.aapanel_mcp_main()

    def tearDown(self):
        self.panel.stop()

    # --------------------------------------------------------------- status

    def test_status_reports_everything_the_overview_renders(self):
        status = self.plugin.get_status()
        self.assertTrue(status['status'])
        self.assertIn('running', status['service'])
        self.assertTrue(status['panel_api']['ok'])
        self.assertEqual(status['tool_counts']['total'], len(self.plugin.registry))
        self.assertGreater(status['tool_counts']['enabled'], 0)
        self.assertIn('sites', status['tool_counts']['by_domain'])
        self.assertTrue(status['endpoint'].endswith('/mcp'))

    def test_enabled_count_matches_the_read_only_default(self):
        status = self.plugin.get_status()
        counts = status['tool_counts']
        self.assertLess(counts['enabled'], counts['total'])
        self.assertTrue(status['tiers']['read'])
        self.assertFalse(status['tiers']['shell'])

    def test_panel_api_test_makes_a_real_call(self):
        result = self.plugin.test_panel_api()
        self.assertTrue(result['status'])
        self.assertEqual(result['sample']['one'], 0.1)

    # ------------------------------------------------------------ panel api

    def _api_config(self):
        with open(self.plugin.panel.api_config_path, encoding='utf-8') as fp:
            return json.load(fp)

    def test_enabling_the_panel_api_opens_it_for_loopback(self):
        os.remove(self.plugin.panel.api_config_path)
        result = self.plugin.enable_panel_api()
        self.assertTrue(result['status'], result['msg'])
        written = self._api_config()
        self.assertTrue(written['open'])
        self.assertIn('127.0.0.1', written['limit_addr'])
        self.assertTrue(written['token'])
        self.assertTrue(result['api_key'], 'a key should have been generated')

    def test_enabling_keeps_an_existing_key(self):
        before = self._api_config()['token']
        result = self.plugin.enable_panel_api()
        after = self._api_config()['token']
        self.assertEqual(before, after)
        self.assertEqual(result['api_key'], '')

    def test_the_api_config_is_not_world_readable(self):
        self.plugin.enable_panel_api()
        mode = os.stat(self.plugin.panel.api_config_path).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    # --------------------------------------------------------------- config

    def _save(self, payload):
        return self.plugin.save_config(Args(data=json.dumps(payload)))

    def test_saving_a_valid_config(self):
        result = self._save({'bind': {'mode': 'bound', 'host': '0.0.0.0', 'port': 9100,
                                      'path': '/mcp', 'tls': {'mode': 'self_signed'}},
                             'limits': {'rate_per_minute': 60}})
        self.assertTrue(result['status'], result['msg'])
        config = cfg.load()
        self.assertEqual(config['bind']['port'], 9100)
        self.assertEqual(config['bind']['host'], '0.0.0.0')
        self.assertEqual(config['limits']['rate_per_minute'], 60)

    def test_a_bad_port_is_refused_with_a_reason(self):
        result = self._save({'bind': {'port': 70000}})
        self.assertFalse(result['status'])
        self.assertIn('between 1 and 65535', result['msg'])

    def test_a_non_numeric_port_is_refused(self):
        self.assertFalse(self._save({'bind': {'port': 'eight thousand'}})['status'])

    def test_an_unknown_bind_mode_is_refused(self):
        self.assertFalse(self._save({'bind': {'mode': 'carrier-pigeon'}})['status'])

    def test_a_custom_certificate_must_exist(self):
        result = self._save({'bind': {'mode': 'bound',
                                      'tls': {'mode': 'custom', 'cert': '/no/such.pem',
                                              'key': '/no/such.key'}}})
        self.assertFalse(result['status'])
        self.assertIn('not found', result['msg'])

    def test_a_path_without_a_leading_slash_is_refused(self):
        self.assertFalse(self._save({'bind': {'path': 'mcp'}})['status'])

    def test_loopback_modes_pin_the_host_and_the_forwarded_header(self):
        self._save({'bind': {'mode': 'bound', 'host': '0.0.0.0'}})
        self._save({'bind': {'mode': 'localhost', 'host': '0.0.0.0'}})
        config = cfg.load()
        self.assertEqual(config['bind']['host'], '127.0.0.1')
        self.assertFalse(config['bind']['trust_forwarded'])

    def test_a_network_port_on_a_loopback_address_is_refused(self):
        # This combination starts cleanly, logs nothing unusual, and refuses every remote
        # client. It has to be caught at save time or it is invisible until someone tries
        # to connect from another machine.
        result = self._save({'bind': {'mode': 'bound', 'host': '127.0.0.1'}})
        self.assertFalse(result['status'])
        self.assertIn('0.0.0.0', result['msg'])
        self.assertEqual(cfg.load()['bind']['mode'], 'localhost', 'nothing should be saved')

    def test_the_loopback_check_holds_when_only_the_mode_is_sent(self):
        # A client that sends {"bind": {"mode": "bound"}} alone inherits the stored
        # 127.0.0.1, so the check cannot live in per-field validation.
        self.assertFalse(self._save({'bind': {'mode': 'bound'}})['status'])

    def test_ipv6_loopback_is_refused_too(self):
        self.assertFalse(self._save({'bind': {'mode': 'bound', 'host': '::1'}})['status'])

    def test_a_real_listen_address_is_accepted(self):
        self.assertTrue(self._save({'bind': {'mode': 'bound', 'host': '0.0.0.0'}})['status'])
        self.assertEqual(cfg.load()['bind']['host'], '0.0.0.0')

    def test_an_install_already_stuck_on_loopback_is_warned_about(self):
        config = cfg.load()
        config['bind'].update({'mode': 'bound', 'host': '127.0.0.1'})
        cfg.save(config)
        warnings = ' '.join(self.plugin.get_status()['warnings'])
        self.assertIn('connection refused', warnings)
        self.assertIn('0.0.0.0', warnings)

    def test_a_healthy_bind_warns_about_nothing(self):
        config = cfg.load()
        config['bind'].update({'mode': 'bound', 'host': '0.0.0.0'})
        config['bind']['tls'] = {'mode': 'self_signed', 'cert': '', 'key': ''}
        cfg.save(config)
        self.assertEqual(self.plugin.get_status()['warnings'], [])

    def test_a_network_port_without_tls_is_called_out(self):
        config = cfg.load()
        config['bind'].update({'mode': 'bound', 'host': '0.0.0.0'})
        cfg.save(config)
        self.assertIn('clear text', ' '.join(self.plugin.get_status()['warnings']))

    def test_proxy_mode_trusts_the_forwarded_header(self):
        self._save({'bind': {'mode': 'proxy'}})
        self.assertTrue(cfg.load()['bind']['trust_forwarded'])

    def test_an_empty_body_is_refused_rather_than_wiping_the_config(self):
        self.assertFalse(self.plugin.save_config(Args(data=''))['status'])
        self.assertFalse(self.plugin.save_config(Args(data='{not json'))['status'])
        self.assertTrue(cfg.load()['auth']['token'])

    def test_regenerating_the_token_changes_it(self):
        before = cfg.load()['auth']['token']
        result = self.plugin.regenerate_token()
        self.assertTrue(result['status'])
        self.assertNotEqual(result['token'], before)
        self.assertEqual(cfg.load()['auth']['token'], result['token'])

    # ---------------------------------------------------------- permissions

    def test_tiers_can_be_switched(self):
        self.assertTrue(self.plugin.set_tier(Args(tier='write', enabled='1'))['status'])
        self.assertTrue(cfg.load()['permissions']['tiers']['write'])
        self.plugin.set_tier(Args(tier='write', enabled='0'))
        self.assertFalse(cfg.load()['permissions']['tiers']['write'])

    def test_an_unknown_tier_is_refused(self):
        self.assertFalse(self.plugin.set_tier(Args(tier='wizard', enabled='1'))['status'])

    def test_a_single_tool_can_be_forced_on_or_off(self):
        self.plugin.set_tool(Args(tool='site_create', state='1'))
        self.assertTrue(cfg.load()['permissions']['tools']['site_create'])
        self.plugin.set_tool(Args(tool='site_create', state='default'))
        self.assertNotIn('site_create', cfg.load()['permissions']['tools'])

    def test_an_unknown_tool_is_refused(self):
        self.assertFalse(self.plugin.set_tool(Args(tool='make_coffee', state='1'))['status'])

    def test_presets_set_the_whole_posture(self):
        self.plugin.apply_preset(Args(preset='full'))
        tiers = cfg.load()['permissions']['tiers']
        self.assertTrue(all(tiers.values()))
        self.plugin.apply_preset(Args(preset='read_only'))
        tiers = cfg.load()['permissions']['tiers']
        self.assertTrue(tiers['read'])
        self.assertFalse(any(v for k, v in tiers.items() if k != 'read'))

    def test_presets_clear_per_tool_overrides(self):
        self.plugin.set_tool(Args(tool='run_shell', state='1'))
        self.plugin.apply_preset(Args(preset='read_only'))
        self.assertEqual(cfg.load()['permissions']['tools'], {})

    def test_the_tool_list_carries_what_the_permissions_table_shows(self):
        data = self.plugin.get_tools()
        row = next(tool for tool in data['tools'] if tool['name'] == 'site_list')
        for key in ('title', 'description', 'domain', 'tier', 'available', 'enabled'):
            self.assertIn(key, row)
        self.assertTrue(row['enabled'])

    # -------------------------------------------------------------- clients

    def test_client_snippets_carry_the_live_token_and_endpoint(self):
        snippets = self.plugin.get_client_config()
        token = cfg.load()['auth']['token']
        self.assertIn(token, snippets['claude_code'])
        self.assertIn(token, snippets['json'])
        self.assertIn(snippets['url'], snippets['claude_code'])
        self.assertIn('aapanel-mcp-stdio', snippets['claude_code_stdio'])
        self.assertEqual(json.loads(snippets['json'])['mcpServers']['aapanel']['type'], 'http')
        self.assertEqual(snippets['name'], 'aapanel')

    # ------------------------------------------------------- panel identity
    # The connect snippets are only as good as the host in them. A panel that answers
    # to a domain should hand out that domain; the IP is what the cert cannot match.

    def _bind_network(self, tls='off'):
        result = self.plugin.save_config(Args(data=json.dumps({
            'bind': {'mode': 'bound', 'host': '0.0.0.0',
                     'tls': {'mode': tls, 'cert': '', 'key': ''}}})))
        self.assertTrue(result['status'], result.get('msg'))

    def test_the_endpoint_uses_the_panel_domain_when_one_is_bound(self):
        self.panel.bind_domain('panel.example.com')
        self.panel.set_public_ip('203.0.113.5')
        self._bind_network()
        status = self.plugin.get_status()
        port = cfg.load()['bind']['port']
        self.assertEqual(status['endpoint'], 'http://panel.example.com:%s/mcp' % port)
        self.assertEqual(status['public_host'], 'panel.example.com')
        self.assertEqual(status['panel_domain'], 'panel.example.com')
        self.assertEqual(status['public_ip'], '203.0.113.5')

    def test_the_endpoint_falls_back_to_the_public_ip(self):
        self.panel.set_public_ip('203.0.113.5')
        self._bind_network()
        self.assertTrue(self.plugin.get_status()['endpoint'].startswith('http://203.0.113.5:'))

    def test_no_panel_host_files_leave_the_placeholder(self):
        self._bind_network()
        self.assertIn('<server-ip>', self.plugin.get_status()['endpoint'])

    def test_the_localhost_mode_endpoint_is_the_tunnel_end(self):
        # In localhost mode the client dials the near end of an SSH tunnel, not the
        # public host, which cannot reach the port at all.
        self.panel.set_public_ip('203.0.113.5')
        self.assertTrue(self.plugin.get_status()['endpoint'].startswith('http://127.0.0.1:'))

    # ---------------------------------------------------------- server name
    # Claude Code prefixes every tool with the server's name, so two panels need two
    # names or the second one is unreachable.

    def test_the_server_name_defaults_to_a_slug_of_the_panel_domain(self):
        self.panel.bind_domain('panel.example.com')
        snippets = self.plugin.get_client_config()
        self.assertEqual(snippets['name'], 'aapanel-panel-example-com')
        self.assertTrue(snippets['is_default'])
        self.assertIn('aapanel-panel-example-com', json.loads(snippets['json'])['mcpServers'])
        self.assertEqual(self.plugin.get_status()['client_name'], 'aapanel-panel-example-com')

    def test_the_server_name_defaults_to_aapanel_without_a_domain(self):
        snippets = self.plugin.get_client_config()
        self.assertEqual(snippets['name'], 'aapanel')
        self.assertEqual(snippets['default_name'], 'aapanel')

    def test_a_saved_server_name_flows_into_every_snippet(self):
        result = self.plugin.set_client_name(Args(name='prod-panel'))
        self.assertTrue(result['status'], result.get('msg'))
        self.assertEqual(result['name'], 'prod-panel')
        snippets = self.plugin.get_client_config()
        self.assertFalse(snippets['is_default'])
        self.assertIn('claude mcp add --transport http prod-panel ', snippets['claude_code'])
        self.assertIn('claude mcp add prod-panel -- ssh', snippets['claude_code_stdio'])
        self.assertIn('prod-panel', json.loads(snippets['json'])['mcpServers'])
        self.assertNotIn('aapanel ', snippets['claude_code'])

    def test_a_bad_server_name_is_refused(self):
        for name in ('my panel', 'a/b', 'x' * 65, 'pänel'):
            result = self.plugin.set_client_name(Args(name=name))
            self.assertFalse(result['status'], name)
            self.assertIn('letters, digits', result['msg'])
        self.assertEqual(cfg.load()['client']['name'], '')

    def test_a_server_name_posted_through_save_config_is_validated_too(self):
        result = self.plugin.save_config(Args(data=json.dumps({'client': {'name': 'my panel'}})))
        self.assertFalse(result['status'])
        self.assertEqual(cfg.load()['client']['name'], '')

    def test_an_empty_server_name_restores_the_default(self):
        self.panel.bind_domain('panel.example.com')
        self.plugin.set_client_name(Args(name='prod'))
        result = self.plugin.set_client_name(Args(name='  '))
        self.assertTrue(result['status'])
        self.assertEqual(result['name'], 'aapanel-panel-example-com')
        self.assertTrue(result['is_default'])
        self.assertEqual(cfg.load()['client']['name'], '')

    def test_ssh_snippets_use_the_public_ip_not_the_domain(self):
        self.panel.bind_domain('panel.example.com')
        self.panel.set_public_ip('203.0.113.5')
        self._bind_network()
        snippets = self.plugin.get_client_config()
        self.assertIn('root@203.0.113.5', snippets['claude_code_stdio'])
        self.assertIn('root@203.0.113.5', snippets['ssh_tunnel'])
        self.assertIn('://panel.example.com:', snippets['url'])

    def test_the_trust_cert_snippet_appears_only_for_self_signed(self):
        self.panel.set_public_ip('203.0.113.5')
        self.assertEqual(self.plugin.get_client_config()['trust_cert'], '')
        self._bind_network(tls='self_signed')
        snippet = self.plugin.get_client_config()['trust_cert']
        self.assertIn('NODE_EXTRA_CA_CERTS', snippet)
        self.assertIn('root@203.0.113.5:', snippet)
        self.assertIn('self_signed.pem', snippet)

    # -------------------------------------------------------------- warnings

    def test_self_signed_on_a_domain_with_a_panel_certificate_suggests_it(self):
        self.panel.bind_domain('panel.example.com')
        self.panel.install_panel_cert()
        self._bind_network(tls='self_signed')
        warnings = self.plugin.get_status()['warnings']
        self.assertTrue(any("panel's own certificate" in text for text in warnings), warnings)

    def test_self_signed_without_a_panel_certificate_stays_quiet(self):
        self.panel.bind_domain('panel.example.com')
        self._bind_network(tls='self_signed')
        warnings = self.plugin.get_status()['warnings']
        self.assertFalse(any("panel's own certificate" in text for text in warnings), warnings)

    def test_audit_reads_back_through_the_control_surface(self):
        from mcpd.audit import AuditLog
        AuditLog(cfg.load()).record(tool='site_list', outcome='ok')
        self.assertEqual(self.plugin.get_audit(Args(limit=10))['entries'][0]['tool'], 'site_list')
        self.plugin.clear_audit()
        self.assertEqual(self.plugin.get_audit(Args(limit=10))['entries'], [])


if __name__ == '__main__':
    unittest.main()
