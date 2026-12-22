"""Check review configuration and static script reporting with OctoPrint installed."""
from types import SimpleNamespace
from unittest.mock import patch
from octoprint_continuous_printing.plugin import ContinuousPrintingPlugin

plugin = ContinuousPrintingPlugin()
plugin._printer_profile_manager = SimpleNamespace(get_current_or_default=lambda: {'name':'test', 'volume': {'width':200, 'depth':200, 'height':200}})
values = {'limits_verified': False, 'pause_scripts_reviewed': False,
          'mark_margin':10, 'mark_length':5, 'mark_flow':1, 'fabric_center_offset':0,
          'z_lift':50, 'dry_offset':10, 'xy_feedrate':3000, 'z_feedrate':600}
plugin._settings = SimpleNamespace(get=lambda key:values.get(key[0]),
                                   get_float=lambda key:values.get(key[0]),
                                   get_boolean=lambda key:bool(values.get(key[0])))
scripts = {'afterPrintPaused':'{% if false %}\nG1 X0 E-1\n{% endif %}', 'beforePrintResumed':''}
settings = SimpleNamespace(loadScript=lambda kind, name, source:scripts[name])
with patch('octoprint.settings.settings', return_value=settings):
    context = plugin._context()
    assert context['scripts'][0]['status'] == 'disabled'
    assert context['scripts'][0]['contains_extrusion']
    assert context['scripts'][1]['status'] == 'missing'
    config = plugin._simple_config({'transport_axis':'Y'}, True)
    assert config['limits'] == [[0,200],[0,200],[0,200]]
    assert config['parking_xy'] == [0,200]
    assert config['fabric_center_mm'] == 100
    assert not config['limits_verified'] and not config['pause_scripts_reviewed']
    values.update(xmin=-13, xmax=220, ymin=-15, ymax=227, zmin=0, zmax=250,
                  parking_x=1, parking_y=210, limits_verified=True)
    configured = plugin._simple_config({'transport_axis':'Y'}, True)
    assert configured['limits'] == [[-13,220],[-15,227],[0,250]]
    assert configured['parking_xy'] == [1,210] and configured['limits_verified']
print('Profile defaults, overrides and script reporting: PASS')
