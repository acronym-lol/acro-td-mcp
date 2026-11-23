from json import loads, dumps
from io import StringIO
from datetime import datetime
import os
import secrets
import sys
import tempfile
import traceback

from CallbacksExt import CallbacksExt
from AcroVersionExt import AcroVersionExt

from TDStoreTools import StorageManager
import TDJSON
TDF = op.TDModules.mod.TDFunctions


def _loadCore():
    """
    The pure-logic module (scripts/acromcp_core.py), or None if it can't be found.

    It normally comes from the `acromcp_core` Text DAT next to this one. A
    component saved before that DAT existed still finds the file beside this
    extension's synced file on disk.
    """
    try:
        import acromcp_core
        return acromcp_core
    except ImportError:
        pass
    try:
        import importlib.util
        path = os.path.join(os.path.dirname(me.par.file.eval()), 'acromcp_core.py')
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location('acromcp_core', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    except Exception:
        pass
    return None


core = _loadCore()


class ApiError(Exception):
    """A request that can't be done: the router answers it with `status` and the message."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class _OpFrom:
    """
    td_execute's `op`: relative paths resolve from the call's `from_op`, as they would in
    a script there. Anything else (absolute paths, ids, patterns, shortcuts such as
    op.TDResources) goes to TouchDesigner's own `op`.
    """

    def __init__(self, context):
        self._context = context

    def __call__(self, *paths, **kwargs):
        if (len(paths) == 1 and not kwargs and isinstance(paths[0], str)
                and not paths[0].startswith('/')):
            return self._context.op(paths[0])
        return op(*paths, **kwargs)

    def __getattr__(self, name):
        return getattr(op, name)


class AcroMCP(CallbacksExt, AcroVersionExt):

    """ TouchDesigner MCP bridge - HTTP API for external tools """

    def __init__(self, ownerComp):
        # the component to which this extension is attached
        self.ownerComp = ownerComp

        # init callbacks
        self.callbackDat = self.ownerComp.par.Callbackdat.eval()
        try:
            CallbacksExt.__init__(self, ownerComp)
        except:
            self.ownerComp.addScriptError(traceback.format_exc() + \
                    "Error in CallbacksExt __init__. See textport.")
            print()
            print("Error initializing callbacks - " + self.ownerComp.path)
            print(traceback.format_exc())
        # run onInit callback
        try:
            self.DoCallback('onInit', {'ownerComp':self.ownerComp})
        except:
            self.ownerComp.addScriptError(traceback.format_exc() + \
                    "Error in custom onInit callback. See textport.")
            print(traceback.format_exc())

        # the component to which data is stored
        self.dataComp = ownerComp.op('data')

        # stored items (persistent across saves and re-initialization):
        storedItems = [
            # Only 'name' is required...
            {'name': 'Data', 'default': None, 'readOnly': False,
                                     'property': True, 'dependable': True},
        ]
        self.stored = StorageManager(self, self.dataComp, storedItems)

        # Initialize version tracking mixin (creates Version param page if needed)
        AcroVersionExt.__init__(self, ownerComp)

        # reference to webserver dat
        self.webserverDat = ownerComp.op('webserver')
        try:
            self._listenLocally()
        except Exception:
            print(traceback.format_exc())

        # Follow: the highest operator id seen, found on the first write; a count of
        # shows, so a late pan can tell a newer one has come; and whether a pan into
        # a new network is still waiting for the owner change to land
        self._highId = None
        self._followGen = 0
        self._followEntering = False
        # The glide under way, if any (see _followGlide)
        self._followAnim = None
        try:
            self._ensureMcpPage()
        except Exception:
            print(traceback.format_exc())

        # route table: (method, path) -> handler
        self.routes = {
            ('GET', '/'):               self._handleHealth,
            ('POST', '/api/exec'):      self._handleExec,
            ('GET', '/api/op'):         self._handleOp,
            ('GET', '/api/children'):   self._handleChildren,
            ('GET', '/api/par'):        self._handleGetPar,
            ('POST', '/api/par'):       self._handleSetPar,
            ('GET', '/api/top'):                self._handleTopPreview,
            ('GET', '/api/editor/pane'):        self._handleEditorPane,
            ('GET', '/api/editor/selection'):   self._handleEditorSelection,
            ('GET', '/api/bounds'):     self._handleBounds,
            ('GET', '/api/layout'):     self._handleLayout,
            ('GET', '/api/errors'):     self._handleErrors,
            ('GET', '/api/find-empty'): self._handleFindEmpty,
            ('POST', '/api/panel/start'): self._handlePanelCaptureStart,
            ('GET', '/api/panel/result'): self._handlePanelCaptureResult,
            ('POST', '/api/panel/click'): self._handlePanelClick,
        }

        # Reference to persistent opviewer for panel captures (must exist in component)
        self._panelOpViewer = self.ownerComp.op('panel_opviewer')
        self._panelCaptureState = None

        # Per-session secret every request must carry. Set by _registerInstance();
        # until then all requests are rejected.
        self._token = None

        if core is None:
            self.ownerComp.addScriptError(
                'AcroMCP: acromcp_core not found. Add a Text DAT named acromcp_core '
                'synced to scripts/acromcp_core.py, or update AcroMCP.tox.')
            return

        # Register this instance in the shared registry
        try:
            self._registerInstance()
        except Exception as e:
            print(f"AcroMCP: Failed to register instance: {e}")
            print(traceback.format_exc())

    # -------------------------------------------------------------------------
    # Instance Registry Management
    # -------------------------------------------------------------------------

    def _registerInstance(self):
        """Register this TD instance in the shared registry (logic in acromcp_core)."""
        path = core.registry_path()
        # This instance's webserver may already be listening on its saved port
        own_port = (self.ownerComp.par.Webserverport.eval()
                    if hasattr(self.ownerComp.par, 'Webserverport') else None)
        instances, entry = core.plan_registration(
            core.read_registry(path),
            pid=os.getpid(),
            project_name=project.name,
            project_path=project.folder,
            now_iso=datetime.now().isoformat(),
            new_token=lambda: secrets.token_urlsafe(32),
            pick_port=lambda others: core.find_available_port(others, own_port=own_port),
        )
        self._token = entry['token']

        # Set the webserver port parameter
        if hasattr(self.ownerComp.par, 'Webserverport'):
            self.ownerComp.par.Webserverport = entry['port']

        core.write_registry(path, instances)
        print("=" * 60)
        print(f"AcroMCP - registered on port {entry['port']}")
        print("=" * 60)

    def _listenLocally(self):
        """
        Listen on 127.0.0.1 only, where the build allows it. AcroMCP runs any Python it's
        sent, so nothing off this machine should even reach it; the access check still
        refuses other addresses on builds without the parameter (before 2025.33060).
        """
        par = getattr(self.webserverDat.par, 'localaddress', None) if self.webserverDat else None
        if par is not None and par.eval() != '127.0.0.1' and '127.0.0.1' in par.menuNames:
            par.val = '127.0.0.1'

    def _unregisterInstance(self):
        """Remove this TD instance from the shared registry."""
        path = core.registry_path()
        core.write_registry(path, core.without_pid(core.read_registry(path), os.getpid()))

    def Destroy(self):
        """Called when component is destroyed - unregister from registry."""
        try:
            self._unregisterInstance()
        except Exception:
            pass  # Don't let cleanup errors prevent shutdown

    def onExit(self):
        """Called by AcroCore when TD is closing - unregister from registry."""
        try:
            self._unregisterInstance()
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # HTTP Router
    # -------------------------------------------------------------------------

    def onHTTPRequestWebServer(self, webServerDAT, request, response):
        if core is None:
            return self._jsonResponse(response, 500, {
                'error': 'AcroMCP is missing acromcp_core; see the component\'s script errors'})
        # Rules and reasoning are in acromcp_core.check_access
        rejection = core.check_access(request, self._token)
        if rejection:
            status, message = rejection
            if status == 401:
                response['WWW-Authenticate'] = 'Bearer'
            return self._jsonResponse(response, status, {'error': message})

        uri = request['uri'].split('?')[0]
        method = request['method']

        handler = self.routes.get((method, uri))
        if handler:
            try:
                self.DoCallback('onRequest', {
                    'method': method,
                    'uri': uri,
                    'pars': request.get('pars', {}),
                })
                result = handler(request, response)
                return result
            except ApiError as e:
                return self._jsonResponse(response, e.status, {'error': str(e)})
            except Exception as e:
                self.DoCallback('onError', {
                    'method': method,
                    'uri': uri,
                    'error': str(e),
                })
                return self._jsonResponse(response, 500, {
                    'error': str(e),
                    'traceback': traceback.format_exc()
                })
        else:
            return self._jsonResponse(response, 404, {
                'error': f'Not found: {method} {uri}'
            })

    # -------------------------------------------------------------------------
    # Response Helpers
    # -------------------------------------------------------------------------

    def _jsonResponse(self, response, status, data):
        response['statusCode'] = status
        response['statusReason'] = 'OK' if status == 200 else 'Error'
        response['data'] = dumps(data, default=str)
        return response

    def _parseBody(self, request):
        body = request.get('data', b'')
        if not body:
            return {}
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        return loads(body)

    def _getQueryParam(self, request, name, default=None):
        pars = request.get('pars', {})
        return pars.get(name, default)

    def _op(self, path, what='path'):
        """The operator at `path`, or an ApiError (400 if missing, 404 with likely names if not found)."""
        if not path:
            raise ApiError(400, f'Missing "{what}"')
        target = op(path)
        if target is not None:
            return target
        # Say where the path stops matching, and what's there instead
        parts = [p for p in str(path).split('/') if p]
        found, depth = root, 0
        for part in parts:
            child = found.op(part) if hasattr(found, 'op') else None
            if child is None:
                break
            found, depth = child, depth + 1
        message = f'Operator not found: {path}.'
        if str(path).startswith('/') and depth < len(parts) and hasattr(found, 'children'):
            names = [c.name for c in found.children]
            alike = core.closest(parts[depth], names)
            if alike:
                message += f" {found.path} has {', '.join(alike)}."
            elif names:
                message += f' {found.path} has {len(names)} children; td_children lists them.'
            else:
                message += f' {found.path} is empty.'
        raise ApiError(404, message)

    def _par(self, target, name):
        """The parameter `name` of `target`, or an ApiError naming the closest ones."""
        if not name:
            raise ApiError(400, 'Missing "name"')
        par = getattr(target.par, name, None)
        if par is not None:
            return par
        alike = core.closest(name, [p.name for p in target.pars()])
        hint = f" Closest: {', '.join(alike)}." if alike else ''
        raise ApiError(404, f'{target.path} ({target.OPType}) has no parameter "{name}".{hint} '
                            'Names are the internal ones, e.g. resolutionw, not "Resolution".')

    def _undoName(self, tool):
        return f'AcroMCP: {tool}'

    def _undoOn(self, body=None):
        """Record writes as undo steps, unless the request says not to or undo is off in TD."""
        if body is not None and body.get('undo') is False:
            return False
        return bool(ui.undo.globalState)

    # -------------------------------------------------------------------------
    # Handlers
    # -------------------------------------------------------------------------

    def _handleHealth(self, request, response):
        step = absTime.stepSeconds
        return self._jsonResponse(response, 200, {
            'status': 'ok',
            'td_version': app.version,
            'td_build': app.build,
            # The build the open project was last saved with; differs after an upgrade
            'saved_build': project.saveBuild,
            'project': project.name,
            'osName': app.osName,
            'fps_target': project.cookRate,
            'fps_now': round(1.0 / step, 1) if step else None,
            # A paused timeline stops feedback, simulations and delayed run() calls
            'playing': bool(root.time.play),
            'perform_mode': bool(ui.performMode),
            'follow': self._followOn(),
            'samples_folder': app.samplesFolder,
        })

    def _handleExec(self, request, response):
        body = self._parseBody(request)
        code = body.get('code', '')
        if not code:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "code" in request body'
            })

        context = self._op(body.get('from_op') or '/', 'from_op')
        # One namespace for the whole run, so functions and comprehensions see the
        # code's own names. me, op() and parent() work from from_op.
        namespace = {
            '__builtins__': __builtins__,
            '__name__': '__td_execute__',
            'me': context,
            'op': _OpFrom(context),
            'parent': context.parent,
        }

        stdout_capture = StringIO()
        stderr_capture = StringIO()
        old_stdout, old_stderr = sys.stdout, sys.stderr

        following = self._followBegin()
        try:
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture
            with core.undo_block(ui.undo, self._undoName('td_execute'), self._undoOn(body)):
                kind, value = core.run_code(code, namespace)
            reply = {}
            if value is not None:
                reply['result'] = self._serialize(value)
                reply['type'] = type(value).__name__
            elif kind == 'eval':
                reply['result'] = None
        except Exception as e:
            reply = {
                'success': False,
                'error': f'{type(e).__name__}: {e}',
                'traceback': core.user_traceback(e),
            }
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            if following:
                self._followEnd()
        for name, captured in (('stdout', stdout_capture), ('stderr', stderr_capture)):
            if captured.getvalue():
                reply[name] = captured.getvalue()
        return self._jsonResponse(response, 400 if reply.get('success') is False else 200, reply)

    def _serialize(self, value):
        """A td_execute result as JSON-ready data: TD objects by TDJSON, anything else as text."""
        try:
            return TDJSON.serializeTDData(value)
        except Exception:
            return repr(value)

    def _handleOp(self, request, response):
        target = self._op(self._getQueryParam(request, 'path'))
        every = str(self._getQueryParam(request, 'all', 'false')).lower() == 'true'
        return self._jsonResponse(response, 200, self._opSummary(target, every))

    def _opSummary(self, o, every=False):
        """
        What td_op returns: wires, flags, size, problems, and the parameters that differ
        from their defaults (all of them with `every`). A component's custom parameters
        are always listed, since they are its interface.
        """
        d = {'path': o.path, 'type': o.OPType, 'family': o.family}
        if o.comment:
            d['comment'] = o.comment
        inputs = [i.path for i in o.inputs if i is not None]
        outputs = [i.path for i in o.outputs if i is not None]
        if inputs:
            d['inputs'] = inputs
        if outputs:
            d['outputs'] = outputs
        flags = [f for f in ('bypass', 'lock', 'display', 'render', 'viewer') if getattr(o, f, False)]
        if not o.expose:
            flags.append('hidden')
        if o.isCOMP and not o.allowCooking:
            flags.append('cooking off')
        if flags:
            d['flags'] = flags
        d['node'] = [o.nodeX, o.nodeY, o.nodeWidth, o.nodeHeight]
        if o.dock is not None:
            d['dock'] = o.dock.path
        if o.docked:
            d['docked'] = [x.name for x in o.docked]
        d.update(self._familyInfo(o))
        d.update(self._problems(o))
        pars = {}
        for p in o.pars():
            if p.style in ('Pulse', 'Header') or not (every or p.isCustom or not p.isDefault):
                continue
            try:
                pars[p.name] = core.par_summary(p)
            except Exception as e:
                pars[p.name] = f'<{type(e).__name__}: {e}>'
        d['pars'] = pars
        return d

    def _familyInfo(self, o):
        """A line of facts about an operator's output, by family."""
        try:
            if o.family == 'TOP':
                return {'res': [o.width, o.height]}
            if o.family == 'CHOP':
                info = {'chans': o.numChans, 'samples': o.numSamples, 'rate': core.compact_value(o.rate)}
                if o.numChans:
                    info['names'] = [c.name for c in o.chans()[:8]]
                return info
            if o.family in ('SOP', 'POP'):
                return {'points': o.numPoints, 'prims': o.numPrims}
            if o.family == 'DAT':
                if o.isTable:
                    return {'rows': o.numRows, 'cols': o.numCols}
                return {'chars': len(o.text)}
            if o.family == 'COMP':
                return {'children': len(o.children)}
        except Exception:
            pass
        return {}

    def _problems(self, o):
        """An operator's errors, warnings and Python errors, plus a failed shader's compile errors."""
        glsl = 'glsl' in o.OPType.lower()
        if glsl and getattr(o, 'totalCooks', 1) == 0:
            # Nothing views it yet, so it has never compiled: a compile error would stay
            # hidden until something does. A forced cook compiles it now (PROBES.md, Errors).
            try:
                o.cook(force=True)
            except Exception:
                pass
        out = {}
        for key, text in (('errors', o.errors()), ('warnings', o.warnings()),
                          ('script_errors', o.scriptErrors() if hasattr(o, 'scriptErrors') else '')):
            lines = [line.strip() for line in (text or '').split('\n') if line.strip()]
            if lines:
                out[key] = lines
        if glsl and any('compile' in w.lower() for w in out.get('warnings', [])):
            info = next((x for x in o.docked if x.OPType == 'infoDAT'), None) or o.parent().op(o.name + '_info')
            compile_errors = core.glsl_compile_errors(info.text if info is not None else '')
            if compile_errors:
                out['compile_errors'] = compile_errors
        return out

    def _handleChildren(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        depth = int(self._getQueryParam(request, 'depth', '1'))
        tags_str = self._getQueryParam(request, 'tags')

        target = self._op(path)

        kwargs = {'maxDepth': depth}
        if tags_str:
            kwargs['tags'] = [t.strip() for t in tags_str.split(',')]

        children = target.findChildren(**kwargs)
        child_list = []
        for child in children:
            child_list.append({
                'name': child.name,
                'path': child.path,
                'type': child.OPType,
                'family': child.family,
            })

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'children': child_list,
        })

    def _handleGetPar(self, request, response):
        target = self._op(self._getQueryParam(request, 'path'))
        par = self._par(target, self._getQueryParam(request, 'name'))
        return self._jsonResponse(response, 200, {
            'name': par.name,
            'value': par.eval(),
            'default': par.default,
            'type': par.style,
            'label': par.label,
            'page': par.page.name,
        })

    def _handleSetPar(self, request, response):
        body = self._parseBody(request)
        value = body.get('value')
        target = self._op(body.get('path'))
        par = self._par(target, body.get('name'))
        if value is None:
            raise ApiError(400, 'Missing "value"')

        with core.undo_block(ui.undo, self._undoName('td_set_par'), self._undoOn(body)):
            par.val = value
        if self._followOn():
            self._followLater([target])
        return self._jsonResponse(response, 200, {
            'ok': True,
            'name': par.name,
            'value': par.eval(),
        })

    def _handleTopPreview(self, request, response):
        path = self._getQueryParam(request, 'path')
        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" query parameter'
            })

        target = self._op(path)

        if target.family != 'TOP':
            return self._jsonResponse(response, 400, {
                'error': f'Operator is not a TOP: {path} (family: {target.family})'
            })

        # save TOP to a temp PNG file
        tmp_dir = tempfile.gettempdir()
        filename = f'td_top_preview_{target.name}.png'
        filepath = os.path.join(tmp_dir, filename)
        target.save(filepath)

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'name': target.name,
            'type': target.OPType,
            'width': target.width,
            'height': target.height,
            'file': filepath,
        })

    # -------------------------------------------------------------------------
    # Panel Capture (Two-Phase)
    # -------------------------------------------------------------------------

    def _resetPanelOpViewer(self):
        """Reset opviewer to idle state (scheduled via run() after capture).
        Does NOT clear state - state is cleared when starting a new capture."""
        if self._panelOpViewer:
            self._panelOpViewer.par.opviewer = ''
            self._panelOpViewer.par.resolutionw = 4
            self._panelOpViewer.par.resolutionh = 4

    def _setPanelResolution(self):
        """Set resolution after path is set."""
        if self._panelCaptureState is None:
            return
        target = op(self._panelCaptureState['target_path'])
        if target:
            self._panelOpViewer.par.resolutionw = target.width if hasattr(target, 'width') else 1920
            self._panelOpViewer.par.resolutionh = target.height if hasattr(target, 'height') else 1080
        # Schedule save with extra time for panel content to render
        run('args[0]._savePanelCapture()', self, delayRef=op('/ui'), delayFrames=2)

    def _savePanelCapture(self):
        """Save the captured image."""
        if self._panelCaptureState is None:
            return

        filepath = self._panelCaptureState['file']
        self._panelOpViewer.save(filepath)
        self._panelCaptureState['width'] = self._panelOpViewer.width
        self._panelCaptureState['height'] = self._panelOpViewer.height
        self._panelCaptureState['ready'] = True

        # Don't clear state here - keep it for polling. State is cleared when next capture starts.
        # Schedule opviewer reset
        run('args[0]._resetPanelOpViewer()', self, delayRef=op('/ui'), delayFrames=2)

    def _handlePanelCaptureStart(self, request, response):
        body = self._parseBody(request)
        path = body.get('path')
        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" in request body'
            })

        target = self._op(path)

        if target.family != 'COMP':
            return self._jsonResponse(response, 400, {
                'error': f'Operator is not a COMP: {path} (family: {target.family})'
            })

        # Check if capture in progress (not yet ready)
        if self._panelCaptureState is not None and not self._panelCaptureState.get('ready'):
            return self._jsonResponse(response, 409, {
                'error': 'Capture already in progress'
            })

        # Generate output filepath
        tmp_dir = tempfile.gettempdir()
        filename = f'td_panel_preview_{target.name}.png'
        filepath = os.path.join(tmp_dir, filename)

        # Store capture state
        self._panelCaptureState = {
            'target_path': target.path,
            'target_name': target.name,
            'target_type': target.OPType,
            'file': filepath,
            'ready': False,
        }

        # Frame 0: Set path only (resolution set after delay)
        self._panelOpViewer.par.opviewer = target.path

        # Schedule resolution set with extra time for panel to load
        run('args[0]._setPanelResolution()', self, delayRef=op('/ui'), delayFrames=2)

        return self._jsonResponse(response, 202, {
            'status': 'capturing',
            'file': filepath,
        })

    def _handlePanelCaptureResult(self, request, response):
        if self._panelCaptureState is None:
            return self._jsonResponse(response, 404, {
                'error': 'No capture in progress'
            })

        if not self._panelCaptureState.get('ready'):
            return self._jsonResponse(response, 202, {'status': 'capturing'})

        state = self._panelCaptureState
        return self._jsonResponse(response, 200, {
            'status': 'ready',
            'path': state['target_path'],
            'name': state['target_name'],
            'type': state['target_type'],
            'width': state['width'],
            'height': state['height'],
            'file': state['file'],
        })

    def _handlePanelClick(self, request, response):
        """Simulate a mouse click on a panel COMP at normalized coordinates."""
        body = self._parseBody(request)
        path = body.get('path')
        u = body.get('u')
        v = body.get('v')

        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" in request body'
            })
        if u is None or v is None:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "u" and/or "v" coordinates in request body'
            })

        target = self._op(path)

        if not hasattr(target, 'interactMouse'):
            return self._jsonResponse(response, 400, {
                'error': f'Operator does not support interactMouse(): {path} (type: {target.OPType})'
            })

        # Optional parameters - use leftClick/middleClick/rightClick for number of clicks
        click_count = body.get('clickCount', 1)
        left = body.get('left', True)
        middle = body.get('middle', False)
        right = body.get('right', False)

        # Convert button flags to click counts for interactMouse
        left_click = click_count if left else 0
        middle_click = click_count if middle else 0
        right_click = click_count if right else 0

        try:
            with core.undo_block(ui.undo, self._undoName('td_panel_click'), self._undoOn(body)):
                target.interactMouse(u, v, leftClick=left_click, middleClick=middle_click, rightClick=right_click)
            return self._jsonResponse(response, 200, {
                'ok': True,
                'path': target.path,
                'u': u,
                'v': v,
                'clickCount': click_count,
            })
        except Exception as e:
            return self._jsonResponse(response, 500, {
                'error': str(e),
                'traceback': traceback.format_exc()
            })

    def _handleEditorPane(self, request, response):
        try:
            pane = ui.panes.current
            if pane is None or pane.type != PaneType.NETWORKEDITOR:
                return self._jsonResponse(response, 200, {'pane': None})

            return self._jsonResponse(response, 200, {
                'pane': {
                    'networkPath': pane.owner.path,
                    'x': pane.x,
                    'y': pane.y,
                    'zoom': pane.zoom,
                    'name': pane.name,
                }
            })
        except Exception as e:
            return self._jsonResponse(response, 200, {'pane': None})

    def _handleEditorSelection(self, request, response):
        try:
            pane = ui.panes.current
            if pane is None or pane.owner is None:
                return self._jsonResponse(response, 200, {'operators': []})

            operators = []
            for o in pane.owner.selectedChildren:
                operators.append({
                    'path': o.path,
                    'name': o.name,
                    'type': o.OPType,
                    'family': o.family,
                })

            return self._jsonResponse(response, 200, {
                'operators': operators,
            })
        except Exception as e:
            return self._jsonResponse(response, 200, {'operators': []})

    # -------------------------------------------------------------------------
    # Follow: pan the network editor to what a write made or changed
    # -------------------------------------------------------------------------

    def _ensureMcpPage(self):
        """The MCP custom page: the Follow toggle (on by default) and Follow Time. Idempotent."""
        comp = self.ownerComp
        if hasattr(comp.par, 'Follow') and hasattr(comp.par, 'Followtime'):
            return
        page = next((p for p in comp.customPages if p.name == 'MCP'), None) or comp.appendCustomPage('MCP')
        if not hasattr(comp.par, 'Follow'):
            follow = page.appendToggle('Follow', label='Follow')[0]
            follow.default = True
            follow.val = True
            follow.help = ('Pan the first network editor to the operators an MCP write makes '
                           'or changes, so you can watch the work.')
        if not hasattr(comp.par, 'Followtime'):
            seconds = page.appendFloat('Followtime', label='Follow Time')[0]
            seconds.default = 0.5
            seconds.val = 0.5
            seconds.min = 0
            seconds.clampMin = True
            seconds.normMax = 2
            seconds.enableExpr = 'me.par.Follow'
            seconds.help = ('Seconds the network editor takes to glide to new work in the same network. '
                            '0 jumps straight there. Work in another network is always a cut.')

    def _followOn(self):
        par = getattr(self.ownerComp.par, 'Follow', None)
        return bool(par is not None and par.eval() and not ui.performMode)

    def _followBegin(self):
        """Before a write: catch up on operators made since, so only this write's are followed."""
        if not self._followOn():
            return False
        try:
            if self._highId is None:
                # About 1 ms on a 6,000-operator project, once
                self._highId = max(o.id for o in root.findChildren(includeUtility=True))
            else:
                _, self._highId = core.scan_new(op, self._highId)
            return True
        except Exception:
            print(traceback.format_exc())
            return False

    def _followEnd(self):
        """After a write: show the operators it made."""
        try:
            made, self._highId = core.scan_new(op, self._highId)
            self._followLater(made)
        except Exception:
            print(traceback.format_exc())

    def _followLater(self, ops_):
        """Show these operators two frames from now, timed on the UI clock.

        The wait keeps all editor work (pane owner, selection, view) out of the frame
        that made the change: Embody had TD hang on that (their issue #57). The UI
        clock (/ui) is the only one that keeps counting while the timeline is paused,
        which is how TD usually sits while you edit; on the default clock, run() would
        wait until play (see PROBES.md, Network editor)."""
        ids = [o.id for o in ops_ if o is not None and o.valid]
        if ids:
            run('args[0]._followShow(args[1])', self, ids,
                delayRef=op('/ui'), delayFrames=core.FOLLOW_DELAY_FRAMES)

    def _followShow(self, ids):
        try:
            if not self._followOn():  # turned off, or perform mode, since the write
                return
            own = self.ownerComp.path
            live = [o for o in (op(i) for i in ids)
                    if o is not None and o.valid and o.parent() is not None
                    and not core.follow_skipped(o.path, own)]
            group = core.follow_group([(o.parent().path, core.get_bounds(o)) for o in live])
            if group is None:
                return
            parentPath, box = group
            network = op(parentPath)
            pane = next((p for p in ui.panes if p.type == PaneType.NETWORKEDITOR), None)
            if pane is None or network is None:
                return
            [o for o in live if o.parent().path == parentPath][-1].current = True
            self._followGen += 1
            if pane.owner == network and not self._followEntering:
                self._followPan(pane, box, False)
                return
            # A new owner takes effect at the end of the frame, with that network's saved
            # view: x/y set now would land in the old network's view. So pan after it has.
            # A show that comes while that pan is still waiting replaces it. You can't glide
            # between networks (each has its own coordinates), so this one is a cut.
            if pane.owner != network:
                self._followAnim = None
                pane.owner = network
            self._followEntering = True
            run('args[0]._followEnter(args[1], args[2], args[3])', self, pane, box, self._followGen,
                delayRef=op('/ui'), delayFrames=core.FOLLOW_DELAY_FRAMES)
        except Exception:
            print(traceback.format_exc())

    def _followEnter(self, pane, box, gen):
        if gen != self._followGen:  # a newer show has its own pan waiting
            return
        self._followEntering = False
        self._followPan(pane, box, True)

    def _followPan(self, pane, box, entering):
        """Bring `box` into view: a cut when entering a network, else a glide of Follow Time."""
        try:
            bl, tr = pane.bottomLeft, pane.topRight
            anim = self._followAnim
            gliding = anim is not None and anim['pane'] == pane.id and not entering
            # With a glide under way, judge from where it will end, not where it is now
            x, y, zoom = anim['to'] if gliding else (pane.x, pane.y, pane.zoom)
            view = core.follow_view(
                box, (x, y), zoom, (tr.x - bl.x, tr.y - bl.y),
                core.PARAM_PANEL_PX if pane.showParameters else 0, entering)
            if not view:
                return
            frames = 0 if entering else core.follow_frames(self._followTime(), op('/ui').time.rate)
            if frames <= 1:
                self._followAnim = None
                pane.x, pane.y, pane.zoom = view
                return
            now = (pane.x, pane.y, pane.zoom)
            anim = {'pane': pane.id, 'from': now, 'to': view, 'frames': frames, 'last': now}
            self._followAnim = anim
            self._followGlide(anim, 1)
        except Exception:
            print(traceback.format_exc())

    def _followTime(self):
        par = getattr(self.ownerComp.par, 'Followtime', None)
        return par.eval() if par is not None else 0

    def _followGlide(self, anim, step):
        """
        One frame of a glide, then schedule the next on the UI clock. It stops when a newer
        glide replaces it, Follow is turned off, or the pane isn't where the last step left
        it: someone panned, zoomed or changed network, and Follow doesn't fight them.
        """
        if self._followAnim is not anim:
            return
        try:
            pane = next((p for p in ui.panes if p.id == anim['pane']), None)
            if (pane is None or not self._followOn()
                    or core.view_moved(anim['last'], (pane.x, pane.y, pane.zoom))):
                self._followAnim = None
                return
            pane.x, pane.y, pane.zoom = core.follow_step(anim['from'], anim['to'], step / anim['frames'])
            anim['last'] = (pane.x, pane.y, pane.zoom)
            if step >= anim['frames']:
                self._followAnim = None
                return
            run('args[0]._followGlide(args[1], args[2])', self, anim, step + 1,
                delayRef=op('/ui'), delayFrames=2)
        except Exception:
            self._followAnim = None
            print(traceback.format_exc())

    # -------------------------------------------------------------------------
    # Utility Helpers
    # -------------------------------------------------------------------------

    def _findEmptyArea(self, base, w, h, start_x=0, start_y=0, margin=50):
        """Find a clear position in base that doesn't overlap existing children."""
        all_bounds = core.get_all_bounds(base.findChildren(maxDepth=1))
        return core.find_empty_area(all_bounds, w, h, start_x, start_y, margin)

    # -------------------------------------------------------------------------
    # Utility Route Handlers
    # -------------------------------------------------------------------------

    def _handleBounds(self, request, response):
        path = self._getQueryParam(request, 'path')
        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" query parameter'
            })

        target = self._op(path)

        bounds = core.get_bounds(target)
        return self._jsonResponse(response, 200, {
            'path': target.path,
            'name': target.name,
            'bounds': bounds,
        })

    def _handleLayout(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        target = self._op(path)

        children = []
        for child in target.findChildren(maxDepth=1):
            children.append({
                'name': child.name,
                'path': child.path,
                'type': child.OPType,
                'family': child.family,
                'x': child.nodeX,
                'y': child.nodeY,
                'width': child.nodeWidth,
                'height': child.nodeHeight,
            })

        # sort by X then Y
        children.sort(key=lambda c: (c['x'], c['y']))

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'children': children,
        })

    def _handleErrors(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        recurse_str = self._getQueryParam(request, 'recurse', 'true')
        recurse = recurse_str.lower() != 'false'

        target = self._op(path)
        candidates = [target]
        if recurse and hasattr(target, 'findChildren'):
            # TouchDesigner's own networks (/sys, /ui, ...) only when asked for directly
            inside_system = core.td_system_path(target.path)
            candidates += [c for c in target.findChildren()
                           if inside_system or not core.td_system_path(c.path)]
        found = []
        for o in candidates:
            problems = self._problems(o)
            if problems:
                found.append(dict({'path': o.path, 'type': o.OPType}, **problems))

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'count': len(found),
            'errors': found,
        })

    def _handleFindEmpty(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        w = int(self._getQueryParam(request, 'w', '300'))
        h = int(self._getQueryParam(request, 'h', '200'))
        margin = int(self._getQueryParam(request, 'margin', '50'))

        target = self._op(path)

        position = self._findEmptyArea(target, w, h, margin=margin)

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'position': {'x': position[0], 'y': position[1]},
        })

    # -------------------------------------------------------------------------
    # WebSocket Handlers (unchanged)
    # -------------------------------------------------------------------------

    def onWebSocketOpenWebServer(self, webServerDAT, client, uri):
        return

    def onWebSocketCloseWebServer(self, webServerDAT, client):
        return

    def onWebSocketReceiveTextWebServer(self, webServerDAT, client, data):
        webServerDAT.webSocketSendText(client, data)
        return

    def onWebSocketReceiveBinaryWebServer(self, webServerDAT, client, data):
        webServerDAT.webSocketSendBinary(client, data)
        return

    def onWebSocketReceivePingWebServer(self, webServerDAT, client, data):
        webServerDAT.webSocketSendPong(client, data=data)
        return

    def onWebSocketReceivePongWebServer(self, webServerDAT, client, data):
        return

    def onServerStartWebServer(self, webServerDAT):
        return

    def onServerStopWebServer(self, webServerDAT):
        return

    # pulse parameter to open extension
    def pulse_Editextension(self):
        self.ownerComp.op('AcroMCP').par.edit.pulse()
