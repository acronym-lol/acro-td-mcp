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

    # -------------------------------------------------------------------------
    # Handlers
    # -------------------------------------------------------------------------

    def _handleHealth(self, request, response):
        return self._jsonResponse(response, 200, {
            'status': 'ok',
            'td_version': app.version,
            'td_build': app.build,
            'project': project.name,
            'osName': app.osName,
        })

    def _handleExec(self, request, response):
        body = self._parseBody(request)
        code = body.get('code', '')
        if not code:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "code" in request body'
            })

        from_op = body.get('from_op', '/')
        context = op(from_op)
        if context is None:
            return self._jsonResponse(response, 404, {
                'error': f'Context operator not found: {from_op}'
            })

        # capture stdout/stderr
        stdout_capture = StringIO()
        stderr_capture = StringIO()
        old_stdout, old_stderr = sys.stdout, sys.stderr

        following = self._followBegin()
        try:
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture

            # try eval first (expressions), fall back to exec (statements)
            try:
                result = eval(code)
                return self._jsonResponse(response, 200, {
                    'success': True,
                    'result': TDJSON.serializeTDData(result),
                    'type': type(result).__name__,
                    'stdout': stdout_capture.getvalue(),
                    'stderr': stderr_capture.getvalue(),
                    'from_op': context.path,
                })
            except SyntaxError:
                pass

            # eval failed with SyntaxError, try exec
            exec_globals = {'__builtins__': __builtins__, 'me': context}
            exec_locals = {}
            exec(code, exec_globals, exec_locals)
            result = {k: str(v) for k, v in exec_locals.items()
                      if not k.startswith('_')}
            return self._jsonResponse(response, 200, {
                'success': True,
                'result': result if result else None,
                'type': 'exec',
                'stdout': stdout_capture.getvalue(),
                'stderr': stderr_capture.getvalue(),
                'from_op': context.path,
            })
        except Exception as e:
            return self._jsonResponse(response, 400, {
                'success': False,
                'error': str(e),
                'traceback': traceback.format_exc(),
                'stdout': stdout_capture.getvalue(),
                'stderr': stderr_capture.getvalue(),
                'from_op': from_op,
            })
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            if following:
                self._followEnd()

    def _handleOp(self, request, response):
        path = self._getQueryParam(request, 'path')
        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" query parameter'
            })

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

        extra = self._getQueryParam(request, 'extra', '*')
        op_data = TDJSON.opToJSONOp(target, extraAttrs=extra)

        return self._jsonResponse(response, 200, {
            'op': {
                'name': target.name,
                'path': target.path,
                'type': target.OPType,
                'family': target.family,
                'params': op_data,
            }
        })

    def _handleChildren(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        depth = int(self._getQueryParam(request, 'depth', '1'))
        tags_str = self._getQueryParam(request, 'tags')

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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
        path = self._getQueryParam(request, 'path')
        name = self._getQueryParam(request, 'name')
        if not path or not name:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" and/or "name" query parameters'
            })

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

        par = getattr(target.par, name, None)
        if par is None:
            return self._jsonResponse(response, 404, {
                'error': f'Parameter not found: {name} on {path}'
            })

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
        path = body.get('path')
        name = body.get('name')
        value = body.get('value')

        if not path or not name or value is None:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path", "name", or "value" in request body'
            })

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

        par = getattr(target.par, name, None)
        if par is None:
            return self._jsonResponse(response, 404, {
                'error': f'Parameter not found: {name} on {path}'
            })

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

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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
        run('args[0]._savePanelCapture()', self, delayFrames=2)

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
        run('args[0]._resetPanelOpViewer()', self, delayFrames=2)

    def _handlePanelCaptureStart(self, request, response):
        body = self._parseBody(request)
        path = body.get('path')
        if not path:
            return self._jsonResponse(response, 400, {
                'error': 'Missing "path" in request body'
            })

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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
        run('args[0]._setPanelResolution()', self, delayFrames=2)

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

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

        bounds = core.get_bounds(target)
        return self._jsonResponse(response, 200, {
            'path': target.path,
            'name': target.name,
            'bounds': bounds,
        })

    def _handleLayout(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

        errors_list = []

        def collect(o):
            err_str = o.errors()
            warn_str = o.warnings()
            errs = err_str.split('\n') if err_str else []
            warns = warn_str.split('\n') if warn_str else []
            errs = [e.strip() for e in errs if e.strip()]
            warns = [w.strip() for w in warns if w.strip()]
            if errs or warns:
                errors_list.append({
                    'path': o.path,
                    'name': o.name,
                    'type': o.OPType,
                    'errors': errs,
                    'warnings': warns,
                })

        collect(target)
        if recurse and hasattr(target, 'findChildren'):
            for child in target.findChildren():
                collect(child)

        return self._jsonResponse(response, 200, {
            'path': target.path,
            'count': len(errors_list),
            'errors': errors_list,
        })

    def _handleFindEmpty(self, request, response):
        path = self._getQueryParam(request, 'path', '/')
        w = int(self._getQueryParam(request, 'w', '300'))
        h = int(self._getQueryParam(request, 'h', '200'))
        margin = int(self._getQueryParam(request, 'margin', '50'))

        target = op(path)
        if target is None:
            return self._jsonResponse(response, 404, {
                'error': f'Operator not found: {path}'
            })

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
