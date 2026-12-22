"""OctoPrint interface for the existing unified compiler."""
import base64
import hashlib
import io
import os
import re
import secrets
import tempfile
import threading
import time

import flask
import octoprint.plugin
from octoprint.access.permissions import Permissions
from octoprint.filemanager.util import DiskFileWrapper
from octoprint.filemanager.storage import StorageError
from octoprint.server.util.flask import restricted_access

from .observer import JobObserver, read_metadata
from .lcd_bridge import LcdBridge
from .workflow import compile_job, preview
from .ux import inspect_source, suggest_anchors
from .printer_config import resolve as resolve_printer_config
from .virtual_compiler import disabled_pause_scripts
from .dry_run import disabled_dry_run_scripts
from .core.conditional import _cached_segment
from . import diagnostics
from .integrity import verify


class ContinuousPrintingPlugin(octoprint.plugin.BlueprintPlugin,
                               octoprint.plugin.TemplatePlugin,
                               octoprint.plugin.AssetPlugin,
                               octoprint.plugin.StartupPlugin,
                               octoprint.plugin.SettingsPlugin,
                               octoprint.plugin.EventHandlerPlugin):
    def __init__(self):
        self._drafts = {}
        self._lock = threading.Lock()
        self._observer = None
        self._lcd_bridge = None

    def get_template_configs(self):
        return [{'type': 'tab', 'name': 'Continuous Printing', 'custom_bindings': True},
                {'type': 'settings', 'name': 'Continuous Printing', 'custom_bindings': False}]

    def is_template_autoescaped(self):
        return True

    def get_settings_defaults(self):
        return {'xmin': None, 'xmax': None, 'ymin': None, 'ymax': None, 'zmin': None, 'zmax': None, 'limits_verified': False,
                'parking_x': None, 'parking_y': None, 'z_lift': 50.0,
                'xy_feedrate': 3000.0, 'z_feedrate': 600.0, 'dry_offset': 10.0,
                'mark_margin': 10.0, 'mark_length': 5.0, 'mark_flow': 1.0,
                'fabric_center_offset': 0.0, 'pause_scripts_reviewed': False,
                'lcd_enabled': True, 'debug_logging': False, 'fixture_height': 4.32,
                'transition_clearance_z': 10.0, 'anti_oozing': True, 'standby_temperature': 175.0,
                'purge_enabled': False, 'purge_zone_reviewed': False, 'purge_length': 1.0}

    def on_after_startup(self):
        from octoprint.settings import settings
        diagnostics.configure(settings().getBaseFolder('logs'), self._settings.get_boolean(['debug_logging']))
        diagnostics.logger().info('Continuous Printing diagnostics started')

    def on_settings_save(self, data):
        result = octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        diagnostics.set_debug(self._settings.get_boolean(['debug_logging']))
        diagnostics.logger().info('Diagnostic logging level updated: %s', 'DEBUG' if self._settings.get_boolean(['debug_logging']) else 'INFO')
        return result

    def get_assets(self):
        return {'js': ['js/continuous_printing.js'], 'css': ['css/continuous_printing.css']}

    def _paths(self, sources, minimum=2):
        if not isinstance(sources, list) or len(sources) < minimum:
            raise ValueError('select at least %d G-code file(s)' % minimum)
        result = []
        for path in sources:
            if (not isinstance(path, str) or os.path.isabs(path) or '\\' in path or
                    any(part in ('', '.', '..') for part in path.split('/')) or
                    not path.lower().endswith(('.gcode', '.gco', '.g')) or
                    not self._file_manager.file_exists('local', path)):
                raise ValueError('invalid local G-code selection')
            result.append(self._file_manager.path_on_disk('local', path))
        return result

    def _context(self):
        from octoprint.settings import settings
        profile = self._printer_profile_manager.get_current_or_default() or {}
        volume = profile.get('volume') or {}
        scripts = []
        for name in ('afterPrintPaused', 'beforePrintResumed'):
            source = settings().loadScript('gcode', name, source=True) or ''
            disabled = bool(re.search(r'{%\s*if\s+(?:false|0)\s*%}', source, re.I))
            extrusion = bool(re.search(r'(?im)^\s*G(?:0|1)\s+[^;\n]*\bE[-+0-9.]', source))
            motion = bool(re.search(r'(?im)^\s*G(?:0|1)\s+[^;\n]*\b[XYZ]|^\s*G27\b', source))
            scripts.append({'name': name, 'status': 'disabled' if disabled else 'present' if source.strip() else 'missing',
                            'contains_extrusion': extrusion, 'motion_detected': motion})
        return {'volume': {'width': volume.get('width'), 'depth': volume.get('depth'), 'height': volume.get('height'),
                           'formFactor': volume.get('formFactor', 'rectangular'), 'origin': volume.get('origin', 'lowerleft')},
                'profile': profile.get('name'), 'limits_verified': self._settings.get_boolean(['limits_verified']),
                'limits_configured': all(self._settings.get([key]) not in (None, '') for key in ('xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax')),
                'fabric_center_offset': self._settings.get_float(['fabric_center_offset']),
                'parking_configured': all(self._settings.get([key]) not in (None, '') for key in ('parking_x', 'parking_y')),
                'scripts_reviewed': self._settings.get_boolean(['pause_scripts_reviewed']), 'scripts': scripts}

    @octoprint.plugin.BlueprintPlugin.route('/context', methods=['GET'])
    @restricted_access
    def context(self):
        return flask.jsonify(self._context())

    @octoprint.plugin.BlueprintPlugin.route('/script-drafts', methods=['GET'])
    @restricted_access
    def script_drafts(self):
        try:
            config = self._simple_config({'transport_axis': 'Y'}, True)
            printing = disabled_pause_scripts(config)
            dry = disabled_dry_run_scripts(config)
            diagnostics.logger().info('Pause script drafts: standby=%s temperature=%s; resume restores saved target before extrusion; purge=%s',
                                      config.get('anti_oozing'), config.get('standby_temperature'), config.get('purge_enabled'))
            return flask.jsonify(printing={'pause': printing[0], 'resume': printing[1]},
                                 dry_run={'pause': dry[0], 'resume': dry[1]})
        except (KeyError, TypeError, ValueError, OSError) as exc:
            return flask.jsonify(error=str(exc)), 400

    @octoprint.plugin.BlueprintPlugin.route('/inspect', methods=['POST'])
    @restricted_access
    def inspect_sources(self):
        if not Permissions.FILES_UPLOAD.can():
            flask.abort(403)
        correlation = secrets.token_hex(6)
        try:
            request = flask.request.get_json(force=True)
            sources = request['sources']
            paths = self._paths(sources, minimum=1)
            analyses = []
            for path in paths:
                try:
                    analysis = inspect_source(path)
                    analysis['analysis_status'] = 'ready'
                except (ValueError, OSError, UnicodeError) as exc:
                    message = str(exc)
                    match = re.search(r'\bline (\d+)', message)
                    number = int(match.group(1)) if match else None
                    command = None
                    if number:
                        try:
                            with open(path, encoding='utf-8', errors='replace') as source:
                                command = next((line.rstrip('\r\n')[:500] for i, line in enumerate(source, 1) if i == number), None)
                        except OSError:
                            pass
                    analysis = {'name': os.path.basename(path), 'analysis_status': 'failed',
                                'error': {'message': message + ' (reference ' + correlation + ')', 'line': number, 'command': command}}
                    diagnostics.logger().warning('[%s] Source analysis failed: filename=%s line=%s command=%r error=%s',
                                                 correlation, os.path.basename(path), number, command, message)
                analyses.append(analysis)
                if analysis['analysis_status'] == 'ready':
                    diagnostics.logger().debug('[%s] Source analysis ready: filename=%s sha256=%s layers=%s paths=%s',
                                               correlation, analysis['name'], analysis['sha256'], analysis['layers'], len(analysis['paths']))
            axis = request.get('axis', 'Y')
            if axis not in ('X', 'Y'):
                raise ValueError('invalid fabric transport axis')
            suggestions = ([] if request.get('manual_alignment') else
                           [suggest_anchors(a, b, axis) if a['analysis_status'] == b['analysis_status'] == 'ready' else None for a,b in zip(analyses, analyses[1:])])
            return flask.jsonify(sources=analyses, suggestions=suggestions)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            diagnostics.logger().exception('[%s] Source inspection failed', correlation)
            return flask.jsonify(error='%s (reference %s)' % (exc, correlation), correlation_id=correlation), 400
        except Exception:
            diagnostics.logger().exception('[%s] Unexpected source inspection error', correlation)
            return flask.jsonify(error='Source inspection failed (reference %s)' % correlation, correlation_id=correlation), 500

    def _simple_config(self, config, compiling, paths=()):
        context = self._context()
        volume = context['volume']
        overrides = {}
        for key in ('xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax', 'parking_x', 'parking_y'):
            overrides[key] = (None if self._settings.get([key]) in (None, '') else self._settings.get_float([key]))
        overrides['limits_verified'] = context['limits_verified']
        resolved = resolve_printer_config(volume, overrides, paths if compiling else ())
        config = dict(config)
        config.update(plate_width_mm=volume['width'], plate_depth_mm=volume['depth'],
                      mark_margin_mm=self._settings.get_float(['mark_margin']),
                      mark_length_mm=self._settings.get_float(['mark_length']),
                      mark_flow_multiplier=self._settings.get_float(['mark_flow']))
        across = volume['depth'] if config.get('transport_axis') == 'X' else volume['width']
        config['fabric_center_mm'] = across/2 + self._settings.get_float(['fabric_center_offset'])
        if compiling:
            config.update(limits=resolved['limits'], parking_xy=resolved['parking_xy'],
                          z_lift_mm=self._settings.get_float(['z_lift']),
                          dry_run_z_offset_mm=self._settings.get_float(['dry_offset']),
                          xy_feedrate=self._settings.get_float(['xy_feedrate']),
                          z_feedrate=self._settings.get_float(['z_feedrate']),
                          fixture_height_mm=self._settings.get_float(['fixture_height']),
                          transition_clearance_z=self._settings.get_float(['transition_clearance_z']),
                          anti_oozing=self._settings.get_boolean(['anti_oozing']),
                          standby_temperature=self._settings.get_float(['standby_temperature']),
                          purge_enabled=self._settings.get_boolean(['purge_enabled']),
                          purge_zone_reviewed=self._settings.get_boolean(['purge_zone_reviewed']),
                          purge_length_mm=self._settings.get_float(['purge_length']),
                          pause_scripts_reviewed=context['scripts_reviewed'] and all(script['status'] == 'present' for script in context['scripts']),
                          limits_verified=resolved['bounds_status'] == 'VERIFIED_OVERRIDE',
                          printer_configuration=resolved)
            if resolved['startup_service_extensions']:
                config['home_xyz'] = resolved['home_xyz']
        return config

    @octoprint.plugin.BlueprintPlugin.route('/prepare', methods=['POST'])
    @restricted_access
    def prepare(self):
        if not Permissions.FILES_UPLOAD.can():
            flask.abort(403)
        correlation = secrets.token_hex(6)
        started = time.monotonic()
        cache_before = _cached_segment.cache_info()
        paths = []
        try:
            request = flask.request.get_json(force=True)
            sources = request['sources']
            paths = self._paths(sources)
            config = request['configuration']
            if request.get('simple'):
                config = self._simple_config(config, not request.get('preview_only'), paths)
            if request.get('preview_only'):
                geometry, svg = preview(paths, config)
                return flask.jsonify(geometry=geometry, svg=base64.b64encode(svg).decode('ascii'))
            for path in paths:
                with open(path, 'rb') as source:
                    data = source.read()
                diagnostics.logger().info('[%s] Source name=%s bytes=%d sha256=%s', correlation, os.path.basename(path), len(data), hashlib.sha256(data).hexdigest())
            if config.get('anti_oozing') and not config.get('pause_scripts_reviewed'):
                diagnostics.logger().warning('[%s] Pause/resume script compatibility is unverified; standby cannot be assumed safe', correlation)
            diagnostics.logger().info('[%s] Compile segments=%d fabric_width=%s axis=%s transitions=%s dry_run=%s',
                                      correlation, len(paths), config.get('fabric_width_mm'), config.get('transport_axis'),
                                      config.get('transitions'), bool(request.get('dry_run')))
            result = compile_job(paths, sources, config, bool(request.get('dry_run')))
            result['correlation_id'] = correlation
            for index, segment in enumerate(result['geometry'].get('segments', []), 1):
                diagnostics.logger().info('[%s] Source analysis segment=%d sha256=%s deposited_moves=%s unresolved=%d',
                                          correlation, index, segment.get('source_sha256'),
                                          segment.get('candidate_deposit_moves'), len(segment.get('unresolved_moves', [])))
            for checkpoint in result['report'].get('checkpoints', []):
                diagnostics.logger().info('[%s] Checkpoint=%s transition_clearance_z=%s', correlation, checkpoint['id'], checkpoint.get('transition_travel_z'))
            if config.get('anti_oozing'):
                diagnostics.logger().warning('[%s] Standby requested=%s C; reviewed pause/resume scripts must issue standby and restore temperature before extrusion', correlation, config.get('standby_temperature'))
            for kind in ('job', 'dry_run'):
                if kind not in result:
                    continue
                output = result[kind]
                if not isinstance(output, bytes) or not output:
                    raise ValueError('%s compiler output is empty' % kind)
                lines = output.splitlines()
                executable = sum(bool(re.match(rb'^\s*[GM]\d+\b', line)) for line in lines)
                checkpoints = sum(line.strip().lower() == b'@pause' for line in lines)
                diagnostics.logger().info('[%s] Output kind=%s bytes=%d sha256=%s executable=%d checkpoints=%d',
                                          correlation, kind, len(output), hashlib.sha256(output).hexdigest(), executable, checkpoints)
            cache_after = _cached_segment.cache_info()
            diagnostics.logger().info('[%s] Analysis cache hits=%d misses=%d layers=%s marks=%s duration_ms=%.1f',
                                      correlation, cache_after.hits-cache_before.hits, cache_after.misses-cache_before.misses,
                                      result['report'].get('layers'), result['report'].get('assembly', {}).get('marks'),
                                      (time.monotonic()-started)*1000)
            token = secrets.token_urlsafe(24)
            with self._lock:
                self._drafts = {token: result}
            return flask.jsonify(token=token, correlation_id=correlation, report=result['report'], geometry=result['geometry'],
                                 dry_run_report=result.get('dry_run_report'),
                                 svg=base64.b64encode(result['svg']).decode('ascii'))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            match = re.search(r'\bline (\d+)', str(exc))
            if match:
                number = int(match.group(1))
                segment = re.search(r'\bs(\d+):', str(exc))
                candidates = [paths[int(segment.group(1))-1]] if segment and 0 < int(segment.group(1)) <= len(paths) else paths
                for path in candidates:
                    try:
                        with open(path, encoding='utf-8', errors='replace') as source:
                            command = next((line.rstrip('\r\n')[:500] for i, line in enumerate(source, 1) if i == number), None)
                        diagnostics.logger().warning('[%s] Source error filename=%s line=%d command=%r', correlation, os.path.basename(path), number, command)
                    except OSError:
                        diagnostics.logger().exception('[%s] Could not inspect source error line', correlation)
            diagnostics.logger().exception('[%s] Compilation failed', correlation)
            return flask.jsonify(error='%s (reference %s)' % (exc, correlation), correlation_id=correlation), 400
        except Exception:
            diagnostics.logger().exception('[%s] Unexpected compilation error', correlation)
            return flask.jsonify(error='Compilation failed (reference %s)' % correlation, correlation_id=correlation), 500

    @octoprint.plugin.BlueprintPlugin.route('/save', methods=['POST'])
    @restricted_access
    def save(self):
        if not Permissions.FILES_UPLOAD.can():
            flask.abort(403)
        correlation = secrets.token_hex(6)
        request = flask.request.get_json(force=True) or {}
        name = request.get('name', '')
        if (not isinstance(name, str) or os.path.basename(name) != name or
                not name.lower().endswith('.gcode') or name.startswith('.')):
            return flask.jsonify(error='choose a simple .gcode filename (reference %s)' % correlation, correlation_id=correlation), 400
        with self._lock:
            draft = self._drafts.pop(request.get('token'), None)
        if not draft:
            return flask.jsonify(error='draft expired; compile again (reference %s)' % correlation, correlation_id=correlation), 400
        correlation = draft.get('correlation_id', correlation)
        if request.get('confirmed') is not True:
            return flask.jsonify(error='review confirmation is required (reference %s)' % correlation, correlation_id=correlation), 400
        dry_only = request.get('dry_run_only') is True
        if dry_only and 'dry_run' not in draft:
            return flask.jsonify(error='dry run was not prepared (reference %s)' % correlation, correlation_id=correlation), 400
        if not dry_only and self._file_manager.file_exists('local', name):
            return flask.jsonify(error='output already exists (reference %s)' % correlation, correlation_id=correlation), 409
        dry_name = name[:-6] + '-dry-run.gcode'
        if 'dry_run' in draft and self._file_manager.file_exists('local', dry_name):
            return flask.jsonify(error='dry-run output already exists (reference %s)' % correlation, correlation_id=correlation), 409
        outputs = ([] if dry_only else [(name, draft.get('job'), False)])
        if 'dry_run' in draft:
            outputs.append((dry_name, draft['dry_run'], True))
        created, active = [], None
        integrity_results = []
        log = diagnostics.logger()
        try:
            for filename, data, is_dry in outputs:
                if not isinstance(data, bytes) or not data:
                    raise ValueError('compiler output for %s is empty' % filename)
                valid, reason = verify(data, io.BytesIO(data), dry_run=is_dry)
                if not valid:
                    raise ValueError('invalid compiler output for %s: %s' % (filename, reason))
            for filename, data, is_dry in outputs:
                if self._file_manager.file_exists('local', filename):
                    raise FileExistsError('output already exists: ' + filename)
                active = filename
                expected = hashlib.sha256(data).hexdigest()
                with tempfile.TemporaryDirectory(prefix='ocp-output-') as directory:
                    temp_path = os.path.join(directory, 'candidate.gcode')
                    with open(temp_path, 'wb') as temp:
                        temp.write(data)
                        temp.flush()
                        os.fsync(temp.fileno())
                    wrapper = DiskFileWrapper(filename, temp_path, move=False)
                    log.info('[%s] Storage location=local filename=%s implementation=DiskFileWrapper input_bytes=%d temporary_bytes=%d stream_position=0 sha256=%s',
                             correlation, filename, len(data), os.path.getsize(temp_path), expected)
                    result = self._file_manager.add_file('local', filename, wrapper, allow_overwrite=False)
                    actual_name = result or filename
                    active = actual_name
                    created.append(actual_name)
                    with open(self._file_manager.path_on_disk('local', actual_name), 'rb') as stored:
                        digest = hashlib.sha256()
                        size = 0
                        for chunk in iter(lambda: stored.read(1024 * 1024), b''):
                            digest.update(chunk)
                            size += len(chunk)
                        stored.seek(0)
                        matches, reason = verify(data, stored, dry_run=is_dry)
                    actual = digest.hexdigest()
                    log.info('[%s] Storage result=%s persisted_bytes=%d persisted_sha256=%s integrity=%s',
                             correlation, actual_name, size, actual, 'PASS' if matches else 'FAIL')
                    if not matches:
                        raise ValueError('stored file %s failed validation: %s' % (filename, reason))
                    log.info('[%s] Preprocessing validation filename=%s mode=%s compiler_sha256=%s persisted_sha256=%s',
                             correlation, filename, 'MARKERS', expected, actual)
                    integrity_results.append({'filename': actual_name, 'mode': 'MARKERS',
                                              'compiler_sha256': expected, 'persisted_sha256': actual,
                                              'compiler_bytes': len(data), 'persisted_bytes': size})
                    if hasattr(self._file_manager, 'get_metadata'):
                        try:
                            metadata = self._file_manager.get_metadata('local', actual_name) or {}
                            log.info('[%s] Storage metadata filename=%s recorded_size=%s keys=%s',
                                     correlation, actual_name, metadata.get('size'), sorted(metadata))
                        except Exception:
                            log.exception('[%s] Could not read storage metadata filename=%s', correlation, actual_name)
                    active = None
            return flask.jsonify(saved=None if dry_only else name, dry_run=dry_name if 'dry_run' in draft else None,
                                 correlation_id=correlation, integrity=integrity_results)
        except Exception as exc:
            log.exception('[%s] Storage failed: %s', correlation, exc)
            # Never remove an existing file reported by the storage API as a collision.
            collision = isinstance(exc, FileExistsError) or (isinstance(exc, StorageError) and getattr(exc, 'code', None) == StorageError.ALREADY_EXISTS)
            cleanup = list(created)
            if active and not collision and active not in cleanup:
                cleanup.append(active)
            for target in cleanup:
                try:
                    if self._file_manager.file_exists('local', target):
                        self._file_manager.remove_file('local', target)
                    log.warning('[%s] Storage cleanup filename=%s result=complete', correlation, target)
                except Exception:
                    log.exception('[%s] Storage cleanup failed filename=%s', correlation, target)
            return flask.jsonify(error='Could not save a verified output: %s (reference %s)' % (exc, correlation), correlation_id=correlation), 500

    def on_event(self, event, payload):
        if self._observer and event in ('PrintPaused', 'PrintResumed'):
            diagnostics.logger().info('Native %s: segment=%s local_layer=%s global_layer=%s; checkpoint details not reported by host',
                                      event, self._observer.segment, self._observer.local_layer, self._observer.global_layer)
        if event in ('PrintDone', 'PrintCancelled', 'PrintFailed', 'Disconnected'):
            if self._observer:
                diagnostics.logger().info('Continuous job event=%s', event)
            if self._lcd_bridge:
                self._lcd_bridge.end()
            self._observer = None

    def script_hook(self, comm, script_type, script_name, *args, **kwargs):
        if script_type == 'gcode' and script_name == 'beforePrintStarted':
            if self._lcd_bridge:
                self._lcd_bridge.end()
            self._observer = None
            try:
                job = self._printer.get_current_job() or {}
                file = job.get('file') or {}
                path = file.get('path')
                if file.get('origin') != 'local' or not path:
                    return
                with open(self._file_manager.path_on_disk('local', path), 'rb') as stream:
                    prefix = stream.read(65536)
                    if b'; OCP TOTAL_LAYERS ' not in prefix:
                        return
                    metadata = read_metadata(prefix + stream.read())
                if metadata and metadata['explicit_host_markers']:
                    diagnostics.logger().info('Continuous job recognized: filename=%s mode=%s segments=%d layers=%d',
                                              os.path.basename(path), metadata['mode'], metadata['segment_count'], metadata['total_layers'])
                    self._observer = JobObserver(metadata)
                    if self._settings.get_boolean(['lcd_enabled']) and self._lcd_bridge is None:
                        self._lcd_bridge = LcdBridge(self._plugin_manager, self._printer, diagnostics.logger())
                    if self._settings.get_boolean(['lcd_enabled']) and self._lcd_bridge:
                        self._lcd_bridge.begin(path, metadata['total_layers'])
            except (ValueError, OSError):
                diagnostics.logger().exception('Could not read continuous job metadata')
        return None

    def atcommand(self, comm, phase, command, parameters, tags=None, **kwargs):
        if not self._observer or command.upper() not in ('OCP_SEGMENT', 'OCP_LAYER'):
            return
        try:
            event = self._observer.handle(command, parameters)
            if event:
                diagnostics.logger().info('Job marker: type=%s segment=%s local_layer=%s global_layer=%s',
                                          event['type'], self._observer.segment, self._observer.local_layer, self._observer.global_layer)
                if self._lcd_bridge:
                    self._lcd_bridge.emit(event)
                public_event = {k: v for k, v in event.items() if k != 'thumbnail_lines'}
                self._plugin_manager.send_plugin_message(self._identifier, public_event)
        except ValueError:
            diagnostics.logger().exception('Invalid continuous job marker')
            self._observer = None
