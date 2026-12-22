"""Check the OctoPrint software-update registration."""
import sys
import types
import unittest
from unittest.mock import Mock, patch

import octoprint_continuous_printing as plugin
from packaging.version import Version


class SoftwareUpdateTests(unittest.TestCase):
    def test_release_configuration_and_version_order(self):
        check = plugin.get_update_information()['continuous_printing']
        self.assertEqual(check['current'], plugin.__version__)
        self.assertEqual((check['user'], check['repo']),
                         ('navaismo', 'OctoPrint-Continuous_Printing'))
        self.assertEqual(check['type'], 'python_checker')
        self.assertTrue(callable(check['python_checker'].get_latest))
        self.assertTrue(check['prerelease'])
        self.assertEqual(Version('v0.1.0-alpha2'), Version(check['current']))
        self.assertGreater(Version(check['current']), Version('0.1.0a1'))
        self.assertGreater(Version('v0.1.0-beta'), Version(check['current']))
        self.assertGreater(Version('v0.1.0'), Version(check['current']))
        self.assertEqual(check['pip'].format(target='v0.1.0-alpha'),
                         'https://github.com/navaismo/OctoPrint-Continuous_Printing/archive/v0.1.0-alpha.zip')

    def test_hook_registered_on_plugin_load(self):
        module = types.ModuleType('octoprint_continuous_printing.plugin')
        module.ContinuousPrintingPlugin = type('StubPlugin', (), {
            'atcommand': lambda *args: None,
            'script_hook': lambda *args: None,
        })
        with patch.dict(sys.modules, {'octoprint_continuous_printing.plugin': module}):
            plugin.__plugin_load__()
        self.assertIs(plugin.__plugin_hooks__['octoprint.plugin.softwareupdate.check_config'],
                      plugin.get_update_information)

    def test_prerelease_comparison_uses_complete_tags(self):
        check = plugin.get_update_information()['continuous_printing']
        checks = types.ModuleType('octoprint.plugins.softwareupdate.version_checks')
        checks.check_github_apiresponse = Mock()
        checks.check_github_ratelimit = Mock()
        errors = types.ModuleType('octoprint.plugins.softwareupdate.exceptions')
        errors.NetworkError = type('NetworkError', (Exception,), {})
        modules = {'octoprint.plugins.softwareupdate.version_checks': checks,
                   'octoprint.plugins.softwareupdate.exceptions': errors}
        def release(tag, draft=False):
            return {'tag_name': tag, 'name': tag, 'draft': draft,
                    'prerelease': True, 'html_url': 'https://example.test/release'}
        response = Mock(links={})
        with patch.dict(sys.modules, modules), patch('requests.get', return_value=response):
            for releases, current in [([release('v0.1.0-alpha2')], True),
                                      ([release('v0.1.0-alpha1')], True),
                                      ([release('v0.1.0-alpha3'), release('v0.1.0-alpha2')], False),
                                      ([release('v0.1.0-beta'), release('v0.1.0-alpha2')], False),
                                      ([release('v0.1.0')], False),
                                      ([release('v0.0.9')], True),
                                      ([release('invalid'), release('v0.1.0-alpha2')], True),
                                      ([release('v0.2.0', draft=True), release('v0.1.0-alpha2')], True)]:
                response.json.return_value = releases
                _, result = check['python_checker'].get_latest('continuous_printing', check)
                self.assertIs(result, current)


if __name__ == '__main__':
    unittest.main()
