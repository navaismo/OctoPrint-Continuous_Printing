"""Exercise repeatable preprocessor streams, verification and cleanup."""
from io import BytesIO
from pathlib import Path
import tempfile
from unittest.mock import patch

import flask
from octoprint.access.permissions import Permissions
from octoprint_continuous_printing.plugin import ContinuousPrintingPlugin

JOB = (b'; OCP SEGMENT 1\n@OCP_SEGMENT 1\nG1 X1\n@pause\n'
       b'; OCP SEGMENT 2\n@OCP_SEGMENT 2\nG1 X2\n@pause\n@pause\n')


class Storage:
    def __init__(self, root):
        self.root = Path(root)
        self.fail = False
        self.corrupt = False
        self.fail_dry = False
        self.add_comment = False
        self.unknown = False

    def file_exists(self, location, name):
        return (self.root / name).exists()

    def add_file(self, location, name, wrapper, allow_overwrite=False):
        # Match a preprocessor that consumes the full upload stream without rewinding.
        with wrapper.stream() as stream:
            assert stream.read()
        if self.fail or (self.fail_dry and name.endswith('-dry-run.gcode')):
            (self.root / name).write_bytes(b'')
        elif self.corrupt:
            (self.root / name).write_bytes(b'X' * len(wrapper.stream().read()))
        elif self.add_comment or self.unknown:
            with wrapper.stream() as stream:
                content = stream.read()
            comment = b'; Processed by OctoPrint\n' if self.add_comment else b'; UNKNOWN METADATA\n'
            (self.root / name).write_bytes(content + comment)
        else:
            wrapper.save(str(self.root / name))
        return name

    def path_on_disk(self, location, name):
        return str(self.root / name)

    def remove_file(self, location, name):
        (self.root / name).unlink()


with tempfile.TemporaryDirectory() as root:
    app = flask.Flask(__name__)
    plugin = ContinuousPrintingPlugin()
    plugin._file_manager = Storage(root)
    def save(token, data, dry=False):
        plugin._drafts[token] = {'job': data, 'dry_run': JOB, 'correlation_id': 'test-id'}
        with app.test_request_context(json={'name':token+'.gcode', 'token':token, 'confirmed':True, 'dry_run_only':dry}):
            return ContinuousPrintingPlugin.save.__wrapped__(plugin)
    with patch.object(Permissions.FILES_UPLOAD, 'can', return_value=True):
        result = save('success', JOB)
        assert result.get_json()['saved'] == 'success.gcode'
        assert (Path(root) / 'success.gcode').read_bytes() == JOB
        assert (Path(root) / 'success-dry-run.gcode').read_bytes() == JOB
        plugin._file_manager.add_comment = True
        accepted = save('attribution', JOB)
        assert accepted.get_json()['integrity'][0]['mode'] == 'MARKERS'
        assert (Path(root) / 'attribution.gcode').read_bytes().endswith(b'; Processed by OctoPrint\n')
        plugin._file_manager.add_comment = False
        plugin._file_manager.unknown = True
        accepted = save('unknown', JOB)
        assert accepted.get_json()['integrity'][0]['mode'] == 'MARKERS'
        assert (Path(root) / 'unknown.gcode').read_bytes().endswith(b'; UNKNOWN METADATA\n')
        plugin._file_manager.unknown = False
        plugin._file_manager.fail = True
        response, status = save('failure', JOB)
        assert status == 500 and 'reference test-id' in response.get_json()['error']
        assert not (Path(root) / 'failure.gcode').exists()
        assert not (Path(root) / 'failure-dry-run.gcode').exists()
        response, status = save('empty', b'')
        assert status == 500 and not (Path(root) / 'empty.gcode').exists()
        plugin._file_manager.fail = False
        plugin._file_manager.corrupt = True
        response, status = save('corrupt', JOB)
        assert status == 500 and not (Path(root) / 'corrupt.gcode').exists()
        plugin._file_manager.corrupt = False
        plugin._file_manager.fail_dry = True
        response, status = save('partial', JOB)
        assert status == 500 and not (Path(root) / 'partial.gcode').exists()
        assert not (Path(root) / 'partial-dry-run.gcode').exists()
print('Preprocessor consumption, persisted integrity and cleanup: PASS')
