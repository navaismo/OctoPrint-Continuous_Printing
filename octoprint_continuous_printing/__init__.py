"""Continuous Printing OctoPrint plugin and G-code compiler."""
__plugin_name__ = 'Continuous Printing'
__plugin_pythoncompat__ = '>=3.9,<4'
__version__ = '0.1.0a2'


def get_update_information(*args, **kwargs):
    """Register GitHub releases with OctoPrint's software updater."""
    from . import update_checker
    return {
        'continuous_printing': {
            'displayName': __plugin_name__,
            'displayVersion': __version__,
            'type': 'python_checker',
            'python_checker': update_checker,
            'current': __version__,
            'user': 'navaismo',
            'repo': 'OctoPrint-Continuous_Printing',
            'prerelease': True,
            'pip': 'https://github.com/navaismo/OctoPrint-Continuous_Printing/archive/{target}.zip',
        }
    }


def __plugin_load__():
    from .plugin import ContinuousPrintingPlugin
    global __plugin_implementation__, __plugin_hooks__
    __plugin_implementation__ = ContinuousPrintingPlugin()
    __plugin_hooks__ = {
        'octoprint.comm.protocol.atcommand.queuing': __plugin_implementation__.atcommand,
        'octoprint.comm.protocol.scripts': __plugin_implementation__.script_hook,
        'octoprint.plugin.softwareupdate.check_config': get_update_information,
    }
