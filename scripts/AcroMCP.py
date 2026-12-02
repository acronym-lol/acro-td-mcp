from json import loads, dumps
from io import StringIO
import base64
from datetime import datetime
import os
import secrets
import sys
import tempfile
from time import perf_counter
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

        # Follow: the highest operator id before the current write; a count of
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
            ('POST', '/api/par'):       self._handleSetPar,
            ('POST', '/api/dat'):       self._handleDat,
            ('GET', '/api/perf'):       self._handlePerf,
            ('GET', '/api/members'):    self._handleMembers,
            ('POST', '/api/view'):          self._handleView,
            ('GET', '/api/view/result'):    self._handleViewResult,
            ('GET', '/api/values'):         self._handleValues,
            ('GET', '/api/editor'):     self._handleEditor,
            ('GET', '/api/layout'):     self._handleLayout,
            ('POST', '/api/build'):     self._handleBuild,
            ('POST', '/api/arrange'):   self._handleArrange,
            ('GET', '/api/errors'):     self._handleErrors,
            ('POST', '/api/panel/click'): self._handlePanelClick,
        }

        # td_view: a Select TOP that scales TOPs, an OP Viewer TOP that renders anything
        # else (both must exist in the component), captures waiting for later frames by
        # id, and which capture has the OP Viewer
        self._viewSelect = self.ownerComp.op('view_select')
        self._panelOpViewer = self.ownerComp.op('panel_opviewer')
        self._views = {}
        self._viewCount = 0
        self._viewerBusy = None
        try:
            self._clearOldViews()
        except Exception:
            print(traceback.format_exc())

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
            'annotate': self._annotateOn(),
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

        # Finding what the code made costs two passes over every operator, so only for code that can make any
        scanning = core.may_create(code) and self._scanBegin()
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
        for name, captured in (('stdout', stdout_capture), ('stderr', stderr_capture)):
            if captured.getvalue():
                reply[name] = captured.getvalue()
        check = self._afterWrite(self._scanEnd()) if scanning else None
        if check and reply.get('success') is not False:
            reply['check'] = check
        return self._jsonResponse(response, 400 if reply.get('success') is False else 200, reply)

    def _serialize(self, value):
        """A td_execute result as JSON-ready data: TD objects by TDJSON, anything else as text."""
        try:
            return TDJSON.serializeTDData(value)
        except Exception:
            return repr(value)

    def _handleOp(self, request, response):
        """
        An operator's summary; with `pars` (a pattern), full details of the matching
        parameters instead. With `type` instead of a path, the parameters of that operator type.
        """
        pattern = self._getQueryParam(request, 'pars')
        kind = self._getQueryParam(request, 'type')
        if kind and not self._getQueryParam(request, 'path'):
            return self._jsonResponse(response, 200, self._typeInfo(kind, pattern))
        target = self._op(self._getQueryParam(request, 'path'))
        if pattern:
            pars = self._matchPars(target, pattern)
            if not pars:
                alike = core.closest(str(pattern).split()[0].strip('*,'), [p.name for p in target.pars()])
                raise ApiError(404, f'{target.path} has no parameter matching "{pattern}".'
                                    + (f" Closest: {', '.join(alike)}." if alike else ''))
            return self._jsonResponse(response, 200, {'path': target.path, 'type': target.OPType, 'pars': pars})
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
        try:
            depth = int(self._getQueryParam(request, 'depth', '1'))
        except ValueError:
            raise ApiError(400, 'depth must be a whole number')
        tags_str = self._getQueryParam(request, 'tags')
        kind = (self._getQueryParam(request, 'type') or '').strip()
        name = self._getQueryParam(request, 'name')
        wires = str(self._getQueryParam(request, 'wires', 'false')).lower() == 'true'

        target = self._op(path)
        kwargs = {'maxDepth': depth}
        if tags_str:
            kwargs['tags'] = [t.strip() for t in tags_str.split(',')]
        if name:
            kwargs['name'] = name  # TouchDesigner patterns: * and ?
        children = target.findChildren(**kwargs)
        if kind:
            # A family (TOP), an exact type (noiseTOP), or part of one (glsl)
            children = [c for c in children if c.family == kind.upper() or kind.lower() in c.OPType.lower()]

        def short(o, base):
            return o.name if o.parent() == base else o.path

        if wires:
            # Signal order: sources first, so a chain reads left to right
            ids = {c.id for c in children}
            edges = [(i.id, c.id) for c in children for i in c.inputs if i is not None and i.id in ids]
            rank = core.wire_order([c.id for c in children], edges)
            children = sorted(children, key=lambda c: rank[c.id])
        listed = []
        for c in children:
            entry = {'path': c.path, 'type': c.OPType}
            if wires:
                inputs = [short(i, c.parent()) if i is not None else None for i in c.inputs]
                if inputs:
                    entry['inputs'] = inputs
            listed.append(entry)
        return self._jsonResponse(response, 200, {'path': target.path, 'children': listed})

    def _handleSetPar(self, request, response):
        """
        Set parameters from a map, {name: value}, in one undo step. A value is a constant,
        or {"expr"}, {"bind"}, {"reset": true}, {"pulse": true} or {"unbind": true}; a
        sequence's name takes a list of blocks. The old single name/value body still works.
        """
        body = self._parseBody(request)
        target = self._op(body.get('path'))
        pars = body.get('pars')
        if pars is None and body.get('name'):
            pars = {body['name']: body.get('value')}
        if not isinstance(pars, dict) or not pars:
            raise ApiError(400, '"pars" must be an object of parameter names and values')
        if any(v is None for v in pars.values()):
            raise ApiError(400, 'A parameter value is missing (null)')
        with core.undo_block(ui.undo, self._undoName('td_set_par'), self._undoOn(body)):
            done, failed = self._setParValues(target, pars)
        if failed:
            raise ApiError(422, f'{target.path}: ' + (f"set {', '.join(done)}, but " if done else '')
                           + 'these failed:\n- ' + '\n- '.join(failed))
        reply = {'path': target.path, 'set': {n: self._parNow(target, n) for n in done}}
        check = self._afterWrite([], [target])
        if check:
            reply['check'] = check
        return self._jsonResponse(response, 200, reply)

    def _parNow(self, o, name):
        seq = self._sequence(o, name)
        if seq is not None:  # a sequence (which can share its name with a parameter): its block count
            return {'blocks': seq.numBlocks}
        par = getattr(o.par, name, None)
        return core.par_summary(par) if par is not None else None

    def _sequence(self, o, name):
        try:
            return getattr(o.seq, name) if name in [s.name for s in o.seq] else None
        except Exception:
            return None

    def _setParValues(self, o, pars):
        """Set each of `pars` on o; returns (names done, failure messages). A sequence takes a list of blocks."""
        done, failed = [], []
        for name, value in pars.items():
            try:
                seq = self._sequence(o, name) if isinstance(value, list) else None
                if seq is not None:
                    seq.numBlocks = max(1, len(value))
                    for i, block in enumerate(value):
                        if not isinstance(block, dict):
                            raise ApiError(400, f'{o.name}.{name}[{i}] must be an object of block parameters')
                        for suffix, v in block.items():
                            self._setParValue(o, f'{name}{i}{suffix}', v)
                else:
                    self._setParValue(o, name, value)
                done.append(name)
            except ApiError as e:
                failed.append(str(e))
        return done, failed

    # -------------------------------------------------------------------------
    # td_op's parameter details, and operator types
    # -------------------------------------------------------------------------

    def _parDetail(self, p):
        """Everything about one parameter: value, default, label, style, page, menu items, what drives it."""
        try:
            value = core.compact_value(p.eval())
        except Exception as e:  # an expression that can't run, such as a Select DAT's row range before it cooks
            value = None
            error = str(e).strip().splitlines()
        else:
            error = None
        d = {'value': value, 'default': core.compact_value(p.default), 'label': p.label, 'style': p.style}
        if error:
            d['error'] = error[-1][:160]
        if p.page is not None:
            d['page'] = p.page.name
        mode = p.mode.name
        if mode == 'EXPRESSION':
            d['expr'] = p.expr
        elif mode == 'BIND':
            d['bind'] = p.bindExpr
        elif mode == 'EXPORT':
            d['export'] = getattr(p.exportOP, 'path', None)
        if p.isMenu:
            # A menu filled in when its operator cooks is empty (None) on one that never has
            names, labels = list(p.menuNames or []), list(p.menuLabels or [])
            d['menu'] = names if [n.lower() for n in names] == [l.lower() for l in labels] else \
                [f'{n} ({l})' for n, l in zip(names, labels)]
        if p.isNumber:
            if p.clampMin or p.clampMax:
                d['range'] = [core.compact_value(p.min) if p.clampMin else None,
                              core.compact_value(p.max) if p.clampMax else None]
        return d

    def _matchPars(self, o, pattern):
        """Parameters whose names match a pattern list: "resolution*", "tx ty", "Bands,Exposure"."""
        patterns = [p for p in str(pattern).replace(',', ' ').split() if p]
        found = o.pars(*patterns) if patterns else []
        return {p.name: self._parDetail(p) for p in found if p.style not in ('Header',)}

    def _typeInfo(self, kind, pattern=None):
        """
        The parameters of an operator type, read from a probe operator made in a COMP that
        doesn't cook and removed a couple of frames later. Kept, so each type is made once.
        """
        import td
        if kind not in self._opTypes():
            alike = core.closest(str(kind), self._opTypes())
            raise ApiError(400, f'Unknown operator type "{kind}".' + (f" Closest: {', '.join(alike)}." if alike else ''))
        cache = self.__dict__.setdefault('_typeCache', {})
        if kind not in cache:
            holder = self.ownerComp.op('_probe')
            if holder is None:
                holder = self.ownerComp.create(baseCOMP, '_probe')
                holder.allowCooking = False
                holder.expose = False
                holder.nodeX, holder.nodeY = -600, -600
                run("op(args[0]).destroy() if op(args[0]) else None", holder.path,
                    delayRef=op('/ui'), delayFrames=3)
            probe = holder.create(getattr(td, kind))
            cache[kind] = {
                'family': probe.family,
                'inputs': len(probe.inputConnectors),
                'pars': {p.name: self._parDetail(p) for p in probe.pars() if p.style not in ('Header', 'Pulse')
                         and not p.name.startswith('pageindex')},
                'pulses': [p.name for p in probe.pars() if p.style == 'Pulse'],
            }
        info = cache[kind]
        out = {'type': kind, 'family': info['family'], 'inputs': info['inputs']}
        if pattern:
            import fnmatch
            pats = [p.lower() for p in str(pattern).replace(',', ' ').split() if p]
            out['pars'] = {n: d for n, d in info['pars'].items() if any(fnmatch.fnmatch(n.lower(), q) for q in pats)}
        else:
            # Without a pattern, just the names by page, with defaults: the details come with `pars`
            pages = {}
            for n, d in info['pars'].items():
                pages.setdefault(d.get('page') or '', {})[n] = d['default']
            out['pages'] = pages
            if info['pulses']:
                out['pulses'] = info['pulses']
        return out

    # -------------------------------------------------------------------------
    # td_dat: read and edit text and tables
    # -------------------------------------------------------------------------

    def _handleDat(self, request, response):
        """
        Read a DAT (all of it or a range of lines or rows), or edit it: replace everything,
        replace a range, or find and replace. A DAT synced to a file keeps the file's line
        endings: TouchDesigner rewrites it with CRLF otherwise (PROBES.md, DATs).
        """
        body = self._parseBody(request)
        dat = self._op(body.get('path'))
        if dat.family != 'DAT':
            raise ApiError(400, f'{dat.path} is a {dat.OPType}, not a DAT')
        text, rng = body.get('text'), body.get('range')
        find, replace = body.get('find'), body.get('replace')
        if rng is not None:
            if not (isinstance(rng, list) and len(rng) == 2 and all(isinstance(v, int) for v in rng)):
                raise ApiError(400, 'range is [first, last], counted from 1 (lines, or rows of a table)')
        if find is not None and (not isinstance(find, str) or not find or not isinstance(replace, str)):
            raise ApiError(400, 'find needs a non-empty string, and replace a string')
        if text is None and find is None:
            return self._jsonResponse(response, 200, self._readDat(dat, rng))

        old = dat.text
        if find is not None:
            count = old.count(find)
            if count == 0:
                raise ApiError(404, f'{dat.path} has no "{find}" in it')
            new = old.replace(find, replace)
        elif rng is not None:
            lines = old.split('\n')
            ending = old.endswith('\n')
            if ending:
                lines = lines[:-1]
            first, last = rng
            if not (1 <= first <= len(lines) + 1 and first - 1 <= last <= len(lines)):
                raise ApiError(400, f'range {rng} is outside {dat.path}, which has {len(lines)} lines')
            new_lines = [] if text == '' else str(text).split('\n')
            if new_lines and new_lines[-1] == '':
                new_lines = new_lines[:-1]
            lines[first - 1:last] = new_lines
            new = '\n'.join(lines) + ('\n' if ending else '')
            count = None
        else:
            new, count = str(text), None
        synced = self._syncedFile(dat)
        newline = self._fileNewline(synced) if synced else None
        try:
            with core.undo_block(ui.undo, self._undoName('td_dat'), self._undoOn(body)) as recording:
                dat.text = new
                if recording:
                    # TouchDesigner doesn't record DAT text in an undo block (PROBES.md, Undo),
                    # so the step carries a callback that puts the text back
                    ui.undo.addCallback(self._datUndo, {'path': dat.path, 'old': old, 'new': new,
                                                        'file': synced, 'newline': newline})
        except Exception as e:
            raise ApiError(400, f"{dat.path} can't be edited ({e}); its content may come from its inputs or parameters")
        reply = {'path': dat.path}
        if count is not None:
            reply['replaced'] = count
        reply.update({k: v for k, v in self._readDat(dat, None, summary=True).items() if k != 'path'})
        if synced:
            self._writeSynced(synced, dat.text, newline)
            reply['file'] = synced
        check = self._afterWrite([], [dat])
        if check:
            reply['check'] = check
        return self._jsonResponse(response, 200, reply)

    def _datUndo(self, isUndo, info):
        """Undo or redo a td_dat edit, keeping a synced file's line endings."""
        dat = op(info['path'])
        if dat is None:
            return
        dat.text = info['old'] if isUndo else info['new']
        if info.get('file'):
            try:
                self._writeSynced(info['file'], dat.text, info['newline'])
            except ApiError:
                pass

    def _readDat(self, dat, rng, summary=False):
        if dat.isTable:
            out = {'path': dat.path, 'rows': dat.numRows, 'cols': dat.numCols}
            if summary:
                return out
            first, last = rng or [1, min(dat.numRows, 100)]
            out['range'] = [first, last]
            out['cells'] = [[c.val for c in row] for row in dat.rows()[first - 1:last]]
            return out
        text = dat.text
        lines = text.split('\n')
        if text.endswith('\n'):
            lines = lines[:-1]
        out = {'path': dat.path, 'lines': len(lines)}
        if summary:
            return out
        first, last = rng or [1, len(lines)]
        out['range'] = [first, last]
        chunk = '\n'.join(lines[first - 1:last])
        if len(chunk) > 60000:
            chunk = chunk[:60000]
            out['note'] = 'Cut at 60,000 characters: ask for a range'
        out['text'] = chunk
        return out

    def _syncedFile(self, dat):
        """The file a DAT is synced to, or None."""
        sync = getattr(dat.par, 'syncfile', None)
        path = getattr(dat.par, 'file', None)
        if sync is None or path is None or not sync.eval() or not path.eval():
            return None
        return str(path.eval())

    def _fileNewline(self, path):
        try:
            with open(path, 'rb') as f:
                return '\r\n' if b'\r\n' in f.read() else '\n'
        except OSError:
            return '\n'

    def _writeSynced(self, path, text, newline):
        """Write a synced DAT's file ourselves, with the line endings it had."""
        try:
            data = text.replace('\r\n', '\n')
            if newline == '\r\n':
                data = data.replace('\n', '\r\n')
            with open(path, 'w', encoding='utf-8', newline='') as f:
                f.write(data)
        except OSError as e:
            raise ApiError(500, f'The DAT changed, but writing {path} failed: {e}')

    # -------------------------------------------------------------------------
    # td_perf, and Python members for td_help
    # -------------------------------------------------------------------------

    def _handlePerf(self, request, response):
        """What costs time: the frame, and the operators that cooked lately, slowest first."""
        target = self._op(self._getQueryParam(request, 'path', '/'))
        try:
            top = min(50, max(1, int(self._getQueryParam(request, 'top', '10'))))
        except ValueError:
            raise ApiError(400, 'top must be a whole number')
        now = absTime.frame
        inside_system = core.td_system_path(target.path)
        everything = [c for c in target.findChildren() if inside_system or not core.td_system_path(c.path)]
        recent = [c for c in everything if c.cookAbsFrame >= now - 2]
        cost = lambda c: c.cpuCookTime + c.gpuCookTime
        recent.sort(key=cost, reverse=True)
        step = absTime.stepSeconds
        return self._jsonResponse(response, 200, {
            'path': target.path,
            'fps_target': project.cookRate,
            'fps_now': round(1.0 / step, 1) if step else None,
            'frame_ms': round(step * 1000, 2) if step else None,
            'operators': len(everything),
            'cooking': len(recent),
            'cook_ms': round(sum(cost(c) for c in recent), 3),
            'slowest': [{'path': c.path, 'type': c.OPType, 'cpu_ms': round(c.cpuCookTime, 3),
                         'gpu_ms': round(c.gpuCookTime, 3)} for c in recent[:top]],
        })

    def _handleMembers(self, request, response):
        """The Python members of a TouchDesigner class or operator type, with the first line of each doc."""
        import td
        name = (self._getQueryParam(request, 'name') or '').strip().replace(' Class', '').replace(' ', '')
        cls = getattr(td, name, None)
        if not isinstance(cls, type):
            lower = {n.lower(): n for n in dir(td) if isinstance(getattr(td, n, None), type)}
            cls = getattr(td, lower.get(name.lower(), ''), None)
        if not isinstance(cls, type):
            raise ApiError(404, f'No TouchDesigner class {name}. Try a class like Par, OP, COMP, or a type like noiseTOP.')
        members = []
        for m in sorted(n for n in dir(cls) if not n.startswith('_')):
            attr = getattr(cls, m, None)
            doc = (getattr(attr, '__doc__', None) or '').strip().split('\n')[0][:160]
            kind = 'method' if callable(attr) and not isinstance(attr, property) else 'member'
            members.append({'name': m, 'kind': kind, 'doc': doc})
        return self._jsonResponse(response, 200, {'class': cls.__name__, 'members': members[:300]})

    # -------------------------------------------------------------------------
    # The check after writes
    # -------------------------------------------------------------------------

    # Families cooked straight after a write, so their errors show in the same reply
    COOK_AFTER_WRITE = ('TOP', 'CHOP', 'SOP', 'POP', 'DAT')

    def _layoutItem(self, o):
        dock = o.dock if o.dock is not None and o.dock.parent() == o.parent() else None
        return {'name': o.name, 'x': o.nodeX, 'y': o.nodeY, 'w': o.nodeWidth, 'h': o.nodeHeight,
                'dock': dock.name if dock is not None else None}

    def _tidyCheck(self, made, changed=(), moved=()):
        """
        After a write: for the operators it made or moved, overlaps, operators left at 0,0
        and docked operators far from their host; for everything it touched, errors (new
        ones are cooked first, so errors show now rather than next frame). Operators it
        only changed aren't judged on layout: the write didn't put them there.
        None when there's nothing to say.
        """
        own = self.ownerComp.path
        touched, seen = [], set()
        for o in list(made) + list(moved) + list(changed):
            if (o is None or not o.valid or o.id in seen or o.parent() is None
                    or core.follow_skipped(o.path, own)):
                continue
            seen.add(o.id)
            touched.append(o)
        if not touched:
            return None
        out = {}
        placed = {o.id for o in list(made) + list(moved) if o is not None and o.valid}
        networks = {}
        for o in touched:
            if o.id in placed:
                networks.setdefault(o.parent().path, []).append(o.name)
        layout = {}
        for net_path, names in list(networks.items())[:4]:
            net = op(net_path)
            items = [self._layoutItem(c) for c in net.children if c.OPType != 'annotateCOMP']
            report = core.tidy_report(items, names)
            if report:
                layout[net_path] = report
        if layout:
            out['layout'] = layout
            out['hint'] = 'td_arrange tidies a network'
        made_ids = {o.id for o in made if o is not None and o.valid}
        errors = {}
        for o in touched[:40]:
            if o.id in made_ids and o.family in self.COOK_AFTER_WRITE:
                try:
                    o.cook(force=True)
                except Exception:
                    pass
            problems = self._problems(o)
            if problems:
                errors[o.path] = problems
        if errors:
            out['errors'] = dict(list(errors.items())[:10])
        return out or None

    # -------------------------------------------------------------------------
    # td_view: an image of any operator
    # -------------------------------------------------------------------------

    def _handleView(self, request, response):
        """
        A TOP with nothing to wait for comes back in this request: view_select scales it,
        then it's read back and encoded. Anything else (or a TOP after delay_frames or a
        pulse) is captured on later frames, timed on the UI clock so a paused timeline
        doesn't hold it up; the client polls /api/view/result with the id.
        """
        body = self._parseBody(request)
        target = self._op(body.get('path'))
        size_name = body.get('size') or 'medium'
        if size_name not in core.VIEW_SIZES:
            raise ApiError(400, f'size must be one of: {", ".join(core.VIEW_SIZES)}')
        fmt = body.get('format')
        if fmt not in (None, 'jpg', 'png'):
            raise ApiError(400, 'format must be jpg or png')
        try:
            delay = max(0, int(body.get('delay_frames') or 0))
        except (TypeError, ValueError):
            raise ApiError(400, 'delay_frames must be a whole number')
        if self._pulse(body.get('pulse') or []):
            delay = max(delay, 1)  # a pulse takes effect on the next frame

        self._viewCount += 1
        job = {'id': self._viewCount, 'path': target.path, 'size': core.VIEW_SIZES[size_name],
               'format': fmt, 'save': bool(body.get('save')), 'done': False}
        if target.family == 'TOP' and not delay:
            return self._jsonResponse(response, 200, self._viewTop(target, job))

        self._purgeViews()
        self._views[job['id']] = job
        step = '_viewTopLater' if target.family == 'TOP' else '_viewViewerStart'
        # run() counts this frame as one, so delay + 1 lands `delay` frames on
        run(f'args[0].{step}(args[1])', self, job['id'], delayRef=op('/ui'), delayFrames=delay + 1)
        return self._jsonResponse(response, 202, {'status': 'capturing', 'id': job['id']})

    def _handleViewResult(self, request, response):
        try:
            vid = int(self._getQueryParam(request, 'id'))
        except (TypeError, ValueError):
            raise ApiError(400, 'Missing or bad "id"')
        job = self._views.get(vid)
        if job is None:
            raise ApiError(404, f'No capture {vid}: it was already collected, or never started')
        if not job['done']:
            return self._jsonResponse(response, 202, {'status': 'capturing', 'id': vid})
        del self._views[vid]
        if job.get('error'):
            raise ApiError(job.get('status', 500), job['error'])
        return self._jsonResponse(response, 200, job['result'])

    def _purgeViews(self, keep=20):
        """Forget captures nobody collected, oldest first, so the table can't grow."""
        for vid in sorted(self._views)[:-keep or None]:
            if self._views[vid]['done']:
                del self._views[vid]

    def _pulse(self, specs):
        """Pulse parameters given as "/path/to/op.parname"; all are checked before any is pulsed."""
        if isinstance(specs, str):
            specs = [specs]
        pars = []
        for spec in specs:
            path, _, name = str(spec).rpartition('.')
            if not path:
                raise ApiError(400, f'pulse "{spec}" should look like "/path/to/op.parname"')
            pars.append(self._par(self._op(path), name))
        for par in pars:
            par.pulse()
        return len(pars)

    def _viewFinish(self, vid, capture):
        """Run one deferred capture step for job `vid`, keeping its result or error for the poll."""
        job = self._views.get(vid)
        if job is None:
            return
        try:
            target = op(job['path'])
            if target is None:
                raise ApiError(404, f"{job['path']} was deleted before it could be captured")
            job['result'] = capture(target, job)
        except ApiError as e:
            job['error'], job['status'] = str(e), e.status
        except Exception as e:
            job['error'] = f'{type(e).__name__}: {e}'
        job['done'] = True

    def _viewTopLater(self, vid):
        self._viewFinish(vid, self._viewTop)

    def _viewTop(self, target, job):
        sel = self._viewSelect
        if sel is None or not sel.valid:
            raise ApiError(500, 'AcroMCP has no view_select TOP; update AcroMCP.tox')
        w, h = core.view_size(target.width, target.height, job['size'])
        try:
            sel.par.top = target.path
            sel.par.resolutionw, sel.par.resolutionh = w, h
            sel.cook(force=True)
            return self._capture(sel, target, job)
        finally:
            # Idle again: no source, so it holds no reference and no texture
            sel.par.top = ''
            sel.par.resolutionw, sel.par.resolutionh = 4, 4

    def _viewViewerStart(self, vid):
        """Point the OP Viewer at the operator; the capture comes a few frames later."""
        job = self._views.get(vid)
        if job is None:
            return
        if self._viewerBusy not in (None, vid):
            # Another capture has the viewer: try again shortly
            run('args[0]._viewViewerStart(args[1])', self, vid, delayRef=op('/ui'), delayFrames=3)
            return
        viewer = self._panelOpViewer
        target = op(job['path'])
        if viewer is None or not viewer.valid or target is None:
            self._viewFinish(vid, lambda t, j: self._raiseView(viewer))
            return
        self._viewerBusy = vid
        panel = getattr(target, 'isPanel', False)
        aw, ah = core.viewer_aspect(target.width if panel else None, target.height if panel else None)
        # A panel is captured at no more than its own size; anything else at the preset
        scale = 1.0 if panel else 1000.0
        w, h = core.view_size(aw * scale, ah * scale, job['size'])
        viewer.par.opviewer = target.path
        viewer.par.resolutionw, viewer.par.resolutionh = w, h
        run('args[0]._viewViewerCapture(args[1])', self, vid, delayRef=op('/ui'), delayFrames=core.VIEWER_FRAMES)

    def _raiseView(self, viewer):
        if viewer is None or not viewer.valid:
            raise ApiError(500, 'AcroMCP has no panel_opviewer TOP; update AcroMCP.tox')
        raise ApiError(404, 'the operator was deleted before it could be captured')

    def _viewViewerCapture(self, vid, tries=0, previous=None):
        """Look at the OP Viewer every few frames until it has finished drawing, then capture it."""
        viewer = self._panelOpViewer
        job = self._views.get(vid)
        pixels = None
        try:
            if job is not None and viewer is not None and viewer.valid:
                pixels = viewer.numpyArray()
                cover = float(pixels[..., 3].mean()) if pixels is not None else 0.0
                if not core.viewer_settled(previous, cover) and tries + 1 < core.VIEWER_TRIES:
                    run('args[0]._viewViewerCapture(args[1], args[2], args[3])', self, vid, tries + 1, cover,
                        delayRef=op('/ui'), delayFrames=core.VIEWER_STEP)
                    return
            def capture(target, job):
                job['viewer'] = True
                return self._capture(viewer, target, job, pixels)
            self._viewFinish(vid, capture)
        except Exception:
            self._viewFinish(vid, lambda t, j: self._raiseView(viewer))
        self._viewerBusy = None
        if viewer is not None and viewer.valid:
            viewer.par.opviewer = ''
            viewer.par.resolutionw, viewer.par.resolutionh = 4, 4

    def _capture(self, top, target, job, pixels=None):
        """Read `top` back once (unless given its pixels): check it isn't blank, encode it, return or save it."""
        if pixels is None:
            pixels = top.numpyArray()
        if pixels is None:
            raise ApiError(500, f'{target.path} gave no image')
        rgb = pixels[..., :3]
        note = core.blank_note(rgb.min(axis=(0, 1)).tolist(), rgb.max(axis=(0, 1)).tolist(),
                               rgb.mean(axis=(0, 1)).tolist(),
                               float(pixels[..., 3].max()) if pixels.shape[-1] > 3 else 1.0)
        # JPEG for pictures; PNG for viewers, whose text and lines JPEG blurs
        fmt = job['format'] or ('png' if job.get('viewer') else 'jpg')
        data = self._encode(top, pixels, fmt)
        result = {'path': target.path, 'type': target.OPType, 'image': [top.width, top.height], 'format': fmt}
        if target.family == 'TOP':
            result['res'] = [target.width, target.height]
        if note:
            result['note'] = note
        if job['save']:
            result['file'] = self._saveView(target.name, data, fmt)
        else:
            result['data'] = base64.b64encode(data).decode('ascii')
        return result

    def _encode(self, top, pixels, fmt):
        """Encode pixels already read back with OpenCV (fast); TD's own encoder if that fails."""
        try:
            import cv2
            import numpy
            # numpyArray() is float RGBA with the bottom row first; OpenCV wants 8-bit BGR, top first
            u8 = (numpy.clip(pixels[::-1, :, :3], 0.0, 1.0) * 255.0 + 0.5).astype(numpy.uint8)
            params = ([cv2.IMWRITE_JPEG_QUALITY, 85] if fmt == 'jpg' else [cv2.IMWRITE_PNG_COMPRESSION, 3])
            ok, buf = cv2.imencode('.' + fmt, numpy.ascontiguousarray(u8[:, :, ::-1]), params)
            if ok:
                return buf.tobytes()
        except Exception:
            pass
        return bytes(top.saveByteArray('.' + fmt, quality=0.85))

    def _saveView(self, name, data, fmt):
        """Write a capture into this instance's view folder, keeping only the newest ones."""
        folder = core.view_folder(tempfile.gettempdir(), os.getpid())
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, core.view_file_name(name, self._viewCount, fmt))
        with open(path, 'wb') as f:
            f.write(data)
        try:
            names = [(n, os.path.getmtime(os.path.join(folder, n))) for n in os.listdir(folder)]
            for stale in core.stale_files(names):
                os.remove(os.path.join(folder, stale))
        except OSError:
            pass
        return path.replace('\\', '/')

    def _clearOldViews(self):
        """Remove view folders left by TouchDesigners that have exited."""
        base = os.path.dirname(core.view_folder(tempfile.gettempdir(), os.getpid()))
        if not os.path.isdir(base):
            return
        import shutil
        for name in core.dead_view_folders(os.listdir(base), core.is_process_alive):
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)

    # -------------------------------------------------------------------------
    # td_values: numbers instead of pictures
    # -------------------------------------------------------------------------

    def _handleValues(self, request, response):
        target = self._op(self._getQueryParam(request, 'path'))
        try:
            grid = min(16, max(1, int(self._getQueryParam(request, 'grid', '4'))))
        except ValueError:
            raise ApiError(400, 'grid must be a whole number')
        values = self._values(target, grid)
        other_path = self._getQueryParam(request, 'compare_to')
        if other_path:
            other = self._op(other_path, 'compare_to')
            if other.family != target.family:
                raise ApiError(400, f'compare_to must be a {target.family} like {target.path}, not a {other.family}')
            theirs = self._values(other, grid)
            values['compare_to'] = other.path
            values['difference'] = self._difference(target.family, values, theirs)
        return self._jsonResponse(response, 200, values)

    def _values(self, o, grid):
        d = {'path': o.path, 'type': o.OPType}
        family = o.family
        if family == 'TOP':
            d.update(self._topValues(o, grid))
        elif family == 'CHOP':
            d.update({'chans': o.numChans, 'samples': o.numSamples, 'rate': core.compact_value(o.rate)})
            data = o.numpyArray() if o.numChans else None
            shown = o.chans()[:32]
            d['channels'] = [core.channel_stats(c.name, data[i] if data is not None else []) for i, c in enumerate(shown)]
            if o.numChans > len(shown):
                d['more_channels'] = o.numChans - len(shown)
        elif family in ('SOP', 'POP'):
            count = lambda v: v() if callable(v) else v  # POPs have methods, SOPs properties
            d['points'], d['prims'] = count(o.numPoints), count(o.numPrims)
            try:
                b = o.computeBounds()  # after the counts, which cook it
                lo = [core.compact_value(v) for v in (b.min.x, b.min.y, b.min.z)]
                hi = [core.compact_value(v) for v in (b.max.x, b.max.y, b.max.z)]
                if lo != hi:  # a SOP's computeBounds() can come back empty (0,0,0); say nothing then
                    d['bounds'] = {'min': lo, 'max': hi}
            except Exception:
                pass
        elif family == 'DAT':
            if o.isTable:
                d['rows'], d['cols'] = o.numRows, o.numCols
                d['first_rows'] = [[core.compact_value(c.val, 60) for c in row] for row in o.rows()[:10]]
            else:
                text = o.text
                d['chars'], d['lines'] = len(text), text.count('\n') + (1 if text else 0)
                d['start'] = core.compact_value(text, 500)
        elif family == 'COMP':
            counts = {}
            for c in o.children:
                counts[c.family] = counts.get(c.family, 0) + 1
            d['children'] = counts
        else:
            d['note'] = f'td_values has nothing to measure on a {family}; td_view shows it'
        return d

    def _topValues(self, top, grid):
        """Mean, range and a grid of cell averages from a small copy (view_select, mipmapped)."""
        sel = self._viewSelect
        if sel is None or not sel.valid:
            raise ApiError(500, 'AcroMCP has no view_select TOP; update AcroMCP.tox')
        w, h = core.view_size(top.width, top.height, max(64, grid * 16))
        try:
            sel.par.top = top.path
            sel.par.resolutionw, sel.par.resolutionh = w, h
            sel.cook(force=True)
            pixels = sel.numpyArray()
        finally:
            sel.par.top = ''
            sel.par.resolutionw, sel.par.resolutionh = 4, 4
        import numpy
        rgba = pixels[::-1]  # top row first
        rgb = rgba[..., :3]
        r = lambda arr: [round(float(v), 4) for v in arr]
        cells = [[r(block.reshape(-1, 3).mean(axis=0)) for block in numpy.array_split(band, grid, axis=1)]
                 for band in numpy.array_split(rgb, grid, axis=0)]
        out = {'res': [top.width, top.height], 'mean': r(rgba.reshape(-1, 4).mean(axis=0)),
               'min': r(rgb.reshape(-1, 3).min(axis=0)), 'max': r(rgb.reshape(-1, 3).max(axis=0)),
               'grid': core.grid_rows(cells)}
        note = core.blank_note(out['min'], out['max'], out['mean'][:3], float(rgba[..., 3].max()))
        if note:
            out['note'] = note
        return out

    def _difference(self, family, mine, theirs):
        if family == 'TOP':
            return core.compare_grids(mine['grid'], theirs['grid'])
        if family == 'CHOP':
            return core.compare_channels(mine['channels'], theirs['channels'])
        if family in ('SOP', 'POP'):
            return {'points': theirs['points'] - mine['points'], 'prims': theirs['prims'] - mine['prims']}
        if family == 'DAT':
            same = {k: mine.get(k) == theirs.get(k) for k in ('rows', 'cols', 'first_rows', 'chars', 'start') if k in mine}
            return {'same': all(same.values())}
        return None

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

    def _handleEditor(self, request, response):
        """
        The network editor the user is looking at: its network, view, current operator and
        selection. The focused pane if it's a network editor, else the first one.
        """
        pane = ui.panes.current
        if pane is None or pane.type != PaneType.NETWORKEDITOR:
            pane = next((p for p in ui.panes if p.type == PaneType.NETWORKEDITOR), None)
        if pane is None or pane.owner is None:
            return self._jsonResponse(response, 200, {'network': None})
        net = pane.owner
        current = getattr(net, 'currentChild', None)
        return self._jsonResponse(response, 200, {
            'network': net.path,
            'x': round(pane.x, 1), 'y': round(pane.y, 1), 'zoom': round(pane.zoom, 3),
            'pane': pane.name,
            'current': current.path if current is not None else None,
            'selected': [o.path for o in net.selectedChildren],
        })

    # -------------------------------------------------------------------------
    # Follow: pan the network editor to what a write made or changed
    # -------------------------------------------------------------------------

    def _ensureMcpPage(self):
        """The MCP custom page: the Follow toggle (on by default), Follow Time, and Annotate (on). Idempotent."""
        comp = self.ownerComp
        if all(hasattr(comp.par, n) for n in ('Follow', 'Followtime', 'Annotate')):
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
        if not hasattr(comp.par, 'Annotate'):
            annotate = page.appendToggle('Annotate', label='Annotate')[0]
            annotate.default = True
            annotate.val = True
            annotate.help = ('Let td_build frame each group of operators it makes with an annotation: '
                             'a title and a line or two on what the group does. Off, it skips them.')

    def _followOn(self):
        par = getattr(self.ownerComp.par, 'Follow', None)
        return bool(par is not None and par.eval() and not ui.performMode)

    def _scanBegin(self):
        """
        Before a write: note the highest operator id, so _scanEnd finds exactly what the
        write made. A pass over every operator, about 1.2 ms on a 6,000-operator project.
        """
        try:
            self._highId = core.highest_id(root.findChildren(includeUtility=True))
            return True
        except Exception:
            print(traceback.format_exc())
            return False

    def _scanEnd(self):
        """After a write: the operators it made, oldest first."""
        try:
            made = core.made_since(root.findChildren(includeUtility=True), self._highId)
            # TD builds a new annotation's own panel inside it; that isn't the write's work
            inside = tuple(o.path + '/' for o in made if o.OPType == 'annotateCOMP')
            return [o for o in made if not o.path.startswith(inside)] if inside else made
        except Exception:
            print(traceback.format_exc())
            return []

    def _afterWrite(self, made, changed=(), moved=()):
        """Follow what a write made, changed or moved, and check it: returns the check for the reply, or None."""
        touched = [o for o in list(made) + list(moved) + list(changed) if o is not None and o.valid]
        if touched and self._followOn():
            self._followLater(touched)
        try:
            return self._tidyCheck(made, changed, moved)
        except Exception:
            print(traceback.format_exc())
            return None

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
            seconds = 0 if entering else self._followTime()
            rate = max(1.0, float(op('/ui').time.rate))
            if core.follow_frames(seconds, rate) <= 1:
                self._followAnim = None
                pane.x, pane.y, pane.zoom = view
                return
            now = (pane.x, pane.y, pane.zoom)
            # Timed from a frame ago, so this frame already moves the view
            anim = {'pane': pane.id, 'from': now, 'to': view, 'seconds': seconds,
                    'start': perf_counter() - 1.0 / rate, 'last': now}
            self._followAnim = anim
            self._followGlide(anim)
        except Exception:
            print(traceback.format_exc())

    def _followTime(self):
        par = getattr(self.ownerComp.par, 'Followtime', None)
        return par.eval() if par is not None else 0

    def _followGlide(self, anim):
        """
        One frame of a glide, then schedule the next on the UI clock. Each step goes as far as
        the time since the start says, so the glide ends after Follow Time however slowly TD
        is drawing. It stops when a newer glide replaces it, Follow is turned off, or the pane
        isn't where the last step left it: someone panned, zoomed or changed network, and
        Follow doesn't fight them.
        """
        if self._followAnim is not anim:
            return
        try:
            pane = next((p for p in ui.panes if p.id == anim['pane']), None)
            if (pane is None or not self._followOn()
                    or core.view_moved(anim['last'], (pane.x, pane.y, pane.zoom))):
                self._followAnim = None
                return
            t = core.glide_fraction(perf_counter() - anim['start'], anim['seconds'])
            pane.x, pane.y, pane.zoom = core.follow_step(anim['from'], anim['to'], t)
            anim['last'] = (pane.x, pane.y, pane.zoom)
            if t >= 1.0:
                self._followAnim = None
                return
            run('args[0]._followGlide(args[1])', self, anim, delayRef=op('/ui'), delayFrames=2)
        except Exception:
            self._followAnim = None
            print(traceback.format_exc())

    # -------------------------------------------------------------------------
    # td_layout, td_build, td_arrange
    # -------------------------------------------------------------------------

    def _hosts(self, net):
        """A network's operators that stand on their own: not docked to another, not annotations."""
        return [c for c in net.children if c.OPType != 'annotateCOMP'
                and (c.dock is None or c.dock.parent() != net)]

    def _annotations(self, net):
        return [c for c in net.children if c.OPType == 'annotateCOMP']

    def _findEmptyArea(self, base, w, h, start_x=0, start_y=0, margin=50, skip=()):
        """A clear lower-left corner in `base` for a w x h block, clear of operators and annotations not in `skip`."""
        skip_ids = {o.id for o in skip}
        others = [c for c in self._hosts(base) + self._annotations(base) if c.id not in skip_ids]
        return core.find_empty_area(core.get_all_bounds(others), w, h, start_x, start_y, margin)

    def _handleLayout(self, request, response):
        target = self._op(self._getQueryParam(request, 'path', '/'))
        children = []
        for c in target.children:
            entry = {'name': c.name, 'type': c.OPType, 'x': c.nodeX, 'y': c.nodeY, 'w': c.nodeWidth, 'h': c.nodeHeight}
            if c.dock is not None and c.dock.parent() == target:
                entry['dock'] = c.dock.name
            children.append(entry)
        children.sort(key=lambda c: (c['x'], c['y']))
        reply = {'path': target.path, 'children': children}
        space = self._getQueryParam(request, 'space')
        if space:
            try:
                w, h = [int(float(v)) for v in str(space).split(',')]
            except ValueError:
                raise ApiError(400, 'space is "width,height", e.g. "300,200"')
            reply['empty'] = self._findEmptyArea(target, w, h)
        return self._jsonResponse(response, 200, reply)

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

    # Operator types end with their family
    FAMILIES = ('TOP', 'CHOP', 'SOP', 'POP', 'DAT', 'COMP', 'MAT')

    def _opTypes(self):
        """Every operator type name (noiseTOP, lfoCHOP, ...), looked up once."""
        if getattr(self, '_typeNames', None) is None:
            import td
            self._typeNames = sorted(n for n in dir(td) if n.endswith(self.FAMILIES)
                                     and n not in self.FAMILIES and isinstance(getattr(td, n), type))
        return self._typeNames

    def _handleBuild(self, request, response):
        """
        Create, set and wire a group of operators in one call and one undo step. Everything
        is checked before anything changes. An operator that already exists with the same
        name and type is reused, so running the same build again is safe.
        """
        body = self._parseBody(request)
        net = self._op(body.get('parent') or '/', 'parent')
        if not net.isCOMP:
            raise ApiError(400, f'{net.path} is a {net.OPType}; operators go inside a COMP')
        # Framing operators that already exist needs no "ops"
        ops = body.get('ops')
        plan = [] if not ops and body.get('annotate') else self._planBuild(net, ops)
        frames = self._planAnnotate(net, body.get('annotate'), plan)
        annotate_on = self._annotateOn()
        if not annotate_on:
            frames = []

        scanning = self._scanBegin()
        failed = []
        spare = 0  # undo levels opened for annotations to use up (_makeAnnotation)
        with core.undo_block(ui.undo, self._undoName('td_build'), self._undoOn(body)) as undoing:
            for step in plan:
                if step['op'] is None:
                    step['op'] = net.create(step['type'], step['name'])
                    if step['op'].name != step['name']:
                        # Button and Slider COMPs add a 1 to a name without a trailing digit
                        # (play -> play1); renaming sticks, and a re-run then finds it
                        step['op'].name = step['name']
            for step in plan:
                o = step['op']
                if 'comment' in step:
                    o.comment = step['comment']
                for name, value in step['pars'].items():
                    try:
                        self._setParValue(o, name, value)
                    except ApiError as e:
                        failed.append(str(e))
                if step['inputs'] is not None:
                    failed += self._wire(net, o, step['inputs'])
            for frame in frames:
                if frame['op'] is None and undoing:
                    # Making an annotation ends the open undo block (TD's annotation sets
                    # itself up in a block of its own): give it a nested level to end instead
                    ui.undo.startBlock(self._undoName('td_build'))
                    spare += 1
                frame['op'] = self._makeAnnotation(net, frame)
            arrange = body.get('arrange', True) is not False
            if arrange:
                self._placeBuilt(net, plan, frames)
            self._fitAnnotations(net, frames)
            crowded = self._crowdedFrames(net, frames) if arrange else []
            gathered = [f['name'] for f in crowded]
            # Framed where they lie, groups overlap others, or the network is wider than PACK_RATIO
            # (arranged first and annotated last, or framed as built): lay it all out again in
            # rows, as td_arrange does, with Selects where they help
            relay = bool(frames) and arrange and (bool(crowded) or self._tooWide(net))
            regrouped, selects = self._relay(net) if relay else ([], [])
        for _ in range(spare):
            # Close any level an annotation didn't use, should a TD build stop ending them
            try:
                ui.undo.endBlock()
            except Exception:
                break
        made = self._scanEnd() if scanning else []
        created = [s['name'] for s in plan if s['new']]
        updated = [s['name'] for s in plan if not s['new']]
        moved = [s['op'] for s in plan if not s['new'] and s['at'] is not None]
        moved += [o for o in regrouped if o not in moved and o not in made]
        check = self._afterWrite(made, [s['op'] for s in plan if not s['new'] and s['at'] is None and s['op'] not in moved],
                                 moved)
        if failed:
            done = ', '.join(filter(None, [
                f"created {', '.join(created)}" if created else '',
                f"updated {', '.join(updated)}" if updated else '']))
            raise ApiError(422, f'In {net.path}: {done}, but some settings failed:\n- ' + '\n- '.join(failed) +
                           '\nFix them with td_set_par, or run td_build again: it reuses what exists.')
        reply = {'parent': net.path}
        if created:
            reply['created'] = created
        if updated:
            reply['updated'] = updated
        if frames:
            reply['annotated'] = [f['name'] for f in frames]
        if gathered:
            # Their operators were spread out
            reply['gathered'] = gathered
        if regrouped:
            # ... or the network was wide: either way it was all laid out again in rows
            reply['arranged'] = len(regrouped)
        if selects:
            reply['selects'] = [s.name for s in selects]
        if not frames and body.get('annotate') and not annotate_on:
            reply['annotate'] = f'skipped: the Annotate toggle on {self.ownerComp.path} is off'
        if check:
            reply['check'] = check
        return self._jsonResponse(response, 200, reply)

    def _annotateOn(self):
        par = getattr(self.ownerComp.par, 'Annotate', None)
        return par is None or bool(par.eval())

    def _planAnnotate(self, net, specs, plan):
        """
        Check td_build's annotate entries before anything changes: a title, the operators to
        frame (in this network, or made by this build), each in one annotation. Returns
        [{'name', 'title', 'body', 'color', 'ops', 'op'}].
        """
        if not specs:
            return []
        if not isinstance(specs, list):
            raise ApiError(400, '"annotate" must be a list of {"title", "ops"}')
        built = {s['name'] for s in plan}
        frames, framed = [], {}
        for i, spec in enumerate(specs):
            title = spec.get('title') if isinstance(spec, dict) else None
            if not isinstance(title, str) or not title.strip():
                raise ApiError(400, f'annotate[{i}] needs a "title"')
            title = title.strip()
            names = spec.get('ops')
            if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                raise ApiError(400, f'annotate "{title}": "ops" must list the operators it frames, by name')
            for n in names:
                if n in framed:
                    raise ApiError(400, f'{n} is in two annotations ("{framed[n]}" and "{title}"); '
                                        'an operator goes in one')
                framed[n] = title
                if n not in built and (net.op(n) is None or net.op(n).OPType == 'annotateCOMP'):
                    alike = core.closest(n, [c.name for c in self._hosts(net)] + sorted(built))
                    raise ApiError(404, f'annotate "{title}": no operator {n} in {net.path}.'
                                        + (f" Closest: {', '.join(alike)}." if alike else ''))
            name = core.annotation_name(title)
            existing = net.op(name)
            if name in built or (existing is not None and existing.OPType != 'annotateCOMP'):
                raise ApiError(409, f'annotate "{title}" would be named {name}, which an operator already has. '
                                    'Pick another title.')
            if any(f['name'] == name for f in frames):
                raise ApiError(400, f'Two annotations would be named {name}; give them different titles')
            color = spec.get('color')
            if isinstance(color, str) and color.lower() in core.FRAME_COLORS:
                color = list(core.FRAME_COLORS[color.lower()])
            elif color is not None and not (isinstance(color, list) and len(color) == 3 and all(
                    isinstance(v, (int, float)) and 0 <= v <= 1 for v in color)):
                raise ApiError(400, f'annotate "{title}": "color" is one of {", ".join(core.FRAME_COLORS)}, '
                                    'or [r, g, b], each 0 to 1')
            body = spec.get('body')
            frames.append({'name': name, 'title': title, 'body': None if body is None else str(body),
                           'color': color, 'ops': names, 'op': existing})
        return frames

    def _makeAnnotation(self, net, frame):
        """Make the annotation, or update the one a previous run made, with its title, body and colour."""
        o = frame['op']
        new = o is None
        if new:
            o = net.create(annotateCOMP, frame['name'])
            if o.name != frame['name']:
                o.name = frame['name']  # TD names a new annotation annotate1, ...; renaming sticks
        o.par.Mode = 'annotate'
        o.par.Titletext = frame['title']
        if frame['body'] is not None:
            o.par.Bodytext = frame['body']
        color = frame['color']
        if color is None and new:  # the next colour no other annotation here has
            color = core.next_frame_color([(a.par.Backcolorr.eval(), a.par.Backcolorg.eval(), a.par.Backcolorb.eval())
                                           for a in self._annotations(net) if a.id != o.id])
        if color:
            o.par.Backcolorr, o.par.Backcolorg, o.par.Backcolorb = color
        # Remember what it frames, so td_arrange keeps this group however the frames sit;
        # an operator moving here leaves any other annotation's list
        names = list(frame['ops'])
        if not new:
            # A re-run doesn't name the Selects a layout put in this group in place of wires: keep them
            kinds = {k for k, _ in self.SELECTS.values()}
            names += [n for n in (o.fetch(self.FRAMED_KEY, None, search=False) or [])
                      if n not in names and net.op(n) is not None and net.op(n).OPType in kinds]
            frame['ops'] = names  # and fit the annotation around them
        for other in self._annotations(net):
            if other.id != o.id and other.fetch(self.FRAMED_KEY, None, search=False):
                rest = [n for n in other.fetch(self.FRAMED_KEY) if n not in names]
                other.store(self.FRAMED_KEY, rest)
        o.store(self.FRAMED_KEY, names)
        return o

    # Storage key on an annotation td_build made: the names of the operators it frames
    FRAMED_KEY = 'acromcp_framed'

    def _crowdedFrames(self, net, frames):
        """The annotations whose fitted box covers another annotation or an operator it doesn't frame."""
        hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        crowded = []
        for frame in frames:
            o = frame['op']
            box = (o.nodeX, o.nodeY, o.nodeX + o.nodeWidth, o.nodeY + o.nodeHeight)
            mine = set()
            for n in frame['ops']:
                m = net.op(n)
                mine.add(m.id)
                if m.dock is not None:
                    mine.add(m.dock.id)
            others = [a for a in self._annotations(net) if a.id != o.id]
            others += [h for h in self._hosts(net) if h.id not in mine]
            for x in others:
                b = core.get_bounds(x)
                if hit(box, (b['x'], b['y'], b['x'] + b['width'], b['y'] + b['height'])):
                    crowded.append(frame)
                    break
        return crowded

    def _tooWide(self, net):
        """Whether the network's operators and annotations span more than PACK_RATIO times their height."""
        boxes = [core.get_bounds(o) for o in self._hosts(net) + self._annotations(net)]
        if not boxes:
            return False
        w = max(b['x'] + b['width'] for b in boxes) - min(b['x'] for b in boxes)
        h = max(b['y'] + b['height'] for b in boxes) - min(b['y'] for b in boxes)
        return w > core.PACK_RATIO * max(h, 1)

    def _relay(self, net):
        """
        Lay the whole network out as td_arrange does: each annotation's operators together
        inside it, the annotations in rows like text, and a Select in place of each wire that
        would run back across them, when that lays out better. Keeps the network's top-left
        corner. Returns (operators moved, Selects made).
        """
        hosts = self._hosts(net)
        frames = self._framesOf(net, hosts)
        made = self._wrapWithSelects(net, hosts, frames) if frames else []
        self._arrange(net, hosts, avoid_others=False, frames=frames)
        return hosts, made

    def _fitAnnotations(self, net, frames):
        """Size each annotation around the operators it frames, wherever they are."""
        for frame in frames:
            boxes = []
            for n in frame['ops']:
                b = core.get_bounds(net.op(n))
                boxes.append((b['x'], b['y'], b['x'] + b['width'], b['y'] + b['height']))
            o = frame['op']
            x, y, w, h = core.fit_frame(boxes, frame['title'], str(o.par.Bodytext.eval()), int(o.par.Titleheight.eval()))
            o.nodeX, o.nodeY, o.nodeWidth, o.nodeHeight = x, y, w, h

    def _planBuild(self, net, specs):
        """Check every operator spec before anything changes: names, types, positions and inputs."""
        import re
        import td
        if not isinstance(specs, list) or not specs:
            raise ApiError(400, '"ops" must be a non-empty list of operators (or leave it out and give "annotate")')
        plan, names = [], set()
        for i, spec in enumerate(specs):
            if not isinstance(spec, dict):
                raise ApiError(400, f'ops[{i}] must be an object with a "name"')
            name = spec.get('name')
            if not isinstance(name, str) or not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', name):
                raise ApiError(400, f'ops[{i}]: "name" must be an operator name: letters, digits and _')
            if name in names:
                raise ApiError(400, f'{name} is in "ops" twice')
            names.add(name)
            existing = net.op(name)
            kind = spec.get('type')
            op_type = None
            if existing is not None:
                if kind and str(kind).lower() != existing.OPType.lower():
                    raise ApiError(409, f'{existing.path} already exists as a {existing.OPType}, not a {kind}. '
                                        'Pick another name, or delete it first.')
            else:
                if not kind:
                    raise ApiError(400, f'{name} doesn\'t exist yet, so it needs a "type", e.g. "noiseTOP"')
                op_type = getattr(td, str(kind), None)
                if not isinstance(op_type, type) or kind not in self._opTypes():
                    alike = core.closest(str(kind), self._opTypes())
                    raise ApiError(400, f'Unknown operator type "{kind}".'
                                        + (f" Closest: {', '.join(alike)}." if alike else '')
                                        + ' Types look like noiseTOP or lfoCHOP.')
            pars = spec.get('pars') or {}
            if not isinstance(pars, dict):
                raise ApiError(400, f'{name}: "pars" must be an object of parameter names and values')
            inputs = spec.get('inputs')
            if inputs is not None and not isinstance(inputs, list):
                raise ApiError(400, f'{name}: "inputs" must be a list (empty disconnects them all)')
            at = spec.get('at')
            if at is not None and not (isinstance(at, list) and len(at) == 2
                                       and all(isinstance(v, (int, float)) for v in at)):
                raise ApiError(400, f'{name}: "at" must be [x, y]')
            step = {'name': name, 'type': op_type, 'op': existing, 'new': existing is None,
                    'pars': pars, 'inputs': inputs, 'at': at}
            if 'comment' in spec:
                step['comment'] = str(spec['comment'])
            plan.append(step)
        # Every input names an operator in this network: one that exists, or one this build makes
        for step in plan:
            for src in step['inputs'] or []:
                if src is None or src in names:
                    continue
                if not isinstance(src, str):
                    raise ApiError(400, f"{step['name']}: inputs are operator names, paths or null")
                found = op(src) if src.startswith('/') else net.op(src)
                if found is None:
                    alike = core.closest(src.rsplit('/', 1)[-1], [c.name for c in net.children] + sorted(names))
                    raise ApiError(404, f"{step['name']}: no operator {src} to wire in {net.path}."
                                        + (f" Closest: {', '.join(alike)}." if alike else ''))
                if found.parent() != net:
                    raise ApiError(400, f"{step['name']}: {found.path} is in another network, and wires stay "
                                        'in one. Bring it in with a Select TOP, CHOP, SOP or DAT.')
        return plan

    def _setParValue(self, o, name, value):
        """
        Set one parameter: a constant, {"expr": ...} or {"bind": ...}. A menu takes an item's
        name or label; anything else gets the list of items. Raises ApiError on a bad name or value.
        """
        par = self._par(o, name)
        if isinstance(value, dict):
            if 'expr' in value:
                par.expr = str(value['expr'])
                par.mode = ParMode.EXPRESSION
            elif 'bind' in value:
                par.bindExpr = str(value['bind'])
                par.mode = ParMode.BIND
            elif value.get('reset'):
                par.reset()
            elif value.get('pulse'):
                par.pulse()
            elif value.get('unbind'):
                # Keep the value it has now, as a constant
                current = par.eval()
                par.mode = ParMode.CONSTANT
                par.val = current
            else:
                raise ApiError(400, f'{o.name}.{name}: an object value is {{"expr"}}, {{"bind"}}, '
                                    '{"reset": true}, {"pulse": true} or {"unbind": true}')
            return par
        if par.style == 'Menu' and isinstance(value, str) and value not in par.menuNames:
            low = value.lower()
            match = next((n for n, label in zip(par.menuNames, par.menuLabels)
                          if low in (n.lower(), label.lower())), None)
            if match is None:
                # Suggest by name, by label, or by a name the value starts with ("Harmonic Summation" -> harmonic)
                alike = core.closest(value, list(par.menuNames))
                alike += [n for n, label in zip(par.menuNames, par.menuLabels)
                          if n not in alike and (low.startswith(n.lower()) or label.lower() in core.closest(low, [label.lower()]))]
                raise ApiError(400, f"{o.name}.{name} has no menu item \"{value}\"."
                                    + (f" Closest: {', '.join(alike[:3])}." if alike else '')
                                    + f" Items: {', '.join(par.menuNames[:30])}")
            value = match
        par.val = value
        par.mode = ParMode.CONSTANT
        return par

    def _wire(self, net, o, inputs):
        """Wire o's inputs to exactly these (names or paths; null leaves one open). Returns failures."""
        failed = []
        for index, src in enumerate(inputs):
            connectors = o.inputConnectors  # multi-input operators grow a connector as each is used
            if index >= len(connectors):
                failed.append(f'{o.name} takes {len(connectors)} inputs; {len(inputs)} were given')
                break
            conn = connectors[index]
            if src is None:
                if conn.connections:
                    conn.disconnect()
                continue
            source = op(src) if src.startswith('/') else net.op(src)
            current = conn.connections[0].owner if conn.connections else None
            if current != source and not self._selects(current, source):
                conn.connect(source)
        for conn in reversed(list(o.inputConnectors)[len(inputs):]):
            if conn.connections:
                conn.disconnect()
        return failed

    def _placeBuilt(self, net, plan, frames=()):
        """
        Put what a build made somewhere tidy, each annotation's new operators together;
        what already existed stays where it is.
        """
        for step in plan:
            if step['at'] is not None:
                self._moveTo(step['op'], int(step['at'][0]), int(step['at'][1]))
        fresh = [s['op'] for s in plan if s['new'] and s['at'] is None]
        if not fresh:
            return
        made = {s['name']: s['op'] for s in plan if s['new'] and s['at'] is None}
        groups = []
        for frame in frames:
            members = [made[n] for n in frame['ops'] if n in made]
            if members:
                groups.append((frame['op'], members))
        self._arrange(net, fresh, near_inputs=True, frames=groups)

    def _moveTo(self, o, x, y):
        """Move an operator, taking its docked operators along (a script move alone leaves them behind)."""
        dx, dy = x - o.nodeX, y - o.nodeY
        o.nodeX, o.nodeY = x, y
        for d in o.docked:
            d.nodeX, d.nodeY = d.nodeX + dx, d.nodeY + dy

    def _layoutNode(self, o, net):
        """An operator as core.layout() takes it."""
        # Inputs spread over the wired ones: inputConnectors also counts spares (a GLSL TOP
        # with one wire has 3), which would tilt every wire into a multi-input operator
        wired = [k + 1 for k, c in enumerate(o.inputConnectors) if c.connections]
        return {'id': o.id, 'x': o.nodeX, 'y': o.nodeY, 'w': o.nodeWidth, 'h': o.nodeHeight,
                'nin': max(wired or [1]),
                'docked': [{'id': d.id, 'w': d.nodeWidth, 'h': d.nodeHeight, 'x': d.nodeX}
                           for d in o.docked if d.parent() == net]}

    def _wiresInto(self, o):
        """(from id, to id, input index) for each wired input of o."""
        out = []
        for k, conn in enumerate(o.inputConnectors):
            if conn.connections:
                out.append((conn.connections[0].owner.id, o.id, k))
        return out

    def _frameSpec(self, a, member_ids):
        """An annotation as core.layout_framed() takes it."""
        p = a.par
        return {'id': a.id, 'members': member_ids, 'title': str(p.Titletext.eval()), 'body': str(p.Bodytext.eval()),
                'title_h': int(p.Titleheight.eval()),
                'x': a.nodeX, 'y': a.nodeY, 'w': a.nodeWidth, 'h': a.nodeHeight}

    def _enclosing(self, o):
        """The annotations around o, as TouchDesigner sees it."""
        try:
            found = o.enclosedBy
            return list((found() if callable(found) else found) or [])
        except Exception:
            return []

    def _framesOf(self, net, hosts):
        """
        The annotations in `net`, each with what it directly frames: [(annotation, [members])].
        An annotation td_build made frames exactly what td_build gave it, wherever those sit
        (its box may have been stretched over others). Any other annotation frames what's
        around it, and an annotation inside it: each operator or annotation goes to the
        smallest one around it.
        """
        annots = self._annotations(net)
        if not annots:
            return []
        area = lambda a: (a.nodeWidth * a.nodeHeight, a.id)
        members = {a.id: [] for a in annots}
        by_name = {o.name: o for o in hosts}
        declared, claimed = {}, {}
        for a in annots:
            names = a.fetch(self.FRAMED_KEY, None, search=False)
            declared[a.id] = names is not None
            for n in names or []:
                o = net.op(n)
                o = (o.dock if o is not None and o.dock is not None and o.dock.parent() == net else o)
                if o is not None and o.name in by_name and o.id not in claimed:
                    claimed[o.id] = a.id
        for o in hosts:
            if o.id in claimed:
                members[claimed[o.id]].append(o)
                continue
            around = [a for a in self._enclosing(o) if a.id in members and not declared[a.id]]
            if around:
                members[min(around, key=area).id].append(o)
        for a in annots:
            around = [b for b in annots if b is not a and not declared[b.id] and area(b) > area(a)
                      and b.nodeX <= a.nodeX and b.nodeY <= a.nodeY
                      and b.nodeX + b.nodeWidth >= a.nodeX + a.nodeWidth
                      and b.nodeY + b.nodeHeight >= a.nodeY + a.nodeHeight]
            if around:
                members[min(around, key=area).id].append(a)
        return [(a, members[a.id]) for a in annots]

    def _layoutInputs(self, net, hosts, frames):
        """`hosts` and `frames` as core.layout_framed() takes them: (nodes, edges, frame specs)."""
        ids = {o.id for o in hosts}
        nodes = [self._layoutNode(o, net) for o in hosts]
        edges = [e for o in hosts for e in self._wiresInto(o) if e[0] in ids]
        specs = [self._frameSpec(a, [m.id for m in members]) for a, members in frames]
        return nodes, edges, specs

    def _refLinks(self, hosts):
        """
        (from id, to id) for each parameter that names another of `hosts`, as a Select's names
        its source: the order frames read in follows these as well as wires. A Feedback
        operator's points back round its loop, so it doesn't count.
        """
        ids = {o.id for o in hosts}
        out = []
        for o in hosts:
            if o.OPType.startswith('feedback'):
                continue
            for p in o.pars():
                if not p.isOP:
                    continue
                try:
                    v = p.eval()
                except Exception:
                    continue
                if getattr(v, 'id', None) in ids and v.id != o.id:
                    out.append((v.id, o.id))
        return out

    # The Select for each family, and the parameter naming its source. A Select DAT reshapes
    # tables and a Select COMP picks panels, so DAT and COMP wires stay wires.
    SELECTS = {'TOP': ('selectTOP', 'top'), 'CHOP': ('selectCHOP', 'chops'), 'POP': ('selectPOP', 'pop'),
               'SOP': ('selectSOP', 'sops'), 'MAT': ('selectMAT', 'selectmat')}

    def _selects(self, sel, src):
        """Whether `sel` is a Select of `src` (as a layout puts in place of a wire), so it stands in for it."""
        kind = self.SELECTS.get(getattr(src, 'family', None))
        if sel is None or kind is None or sel.OPType != kind[0] or sel.parent() != src.parent():
            return False
        return getattr(sel.par, kind[1]).val in (src.name, src.path)

    def _freeName(self, net, base):
        name, n = base, 1
        while net.op(name) is not None:
            n += 1
            name = f'{base}{n}'
        return name

    def _wrapHint(self, net, hosts, frames, size):
        """What "selects" would do for a network laid out wider than PACK_RATIO, or None if nothing."""
        plan = self._planSelects(net, hosts, frames)
        if not plan['selects']:
            return None
        count = plan['selects']
        now, then = size[0] / max(size[1], 1), plan['size'][0] / max(plan['size'][1], 1)
        return (f'{now:.1f}:1 wide. Without "selects": false the annotations wrap into rows, about {then:.1f}:1, '
                f'with {count} Select{"s" if count > 1 else ""} in place of wires')

    def _planSelects(self, net, hosts, frames):
        """core.plan_selects for this network: which wires Selects would stand in for, if any."""
        nodes, edges, specs = self._layoutInputs(net, hosts, frames)
        return core.plan_selects(nodes, edges, specs, refs=self._refLinks(hosts),
                                 can_select=lambda i: op(i) is not None and op(i).family in self.SELECTS)

    def _wrapWithSelects(self, net, hosts, frames):
        """
        Each wire that rows of frames would send back, from one row to another or back along a
        row, becomes a Select of its source in the receiving operator's frame, so the rows can
        wrap with no wire running back across them; only when that lays out better than the
        network does without (core.plan_selects). Adds the Selects to `hosts` and their frames' members (and to
        the list td_build keeps on its annotations). Returns the Selects made.
        """
        import td
        plan = self._planSelects(net, hosts, frames)
        frame_of = {m.id: (a, members) for a, members in frames for m in members}
        made, by_key = [], {}
        for a, b, k in plan['wires']:
            src, dst = op(a), op(b)
            kind = self.SELECTS[src.family]
            frame = frame_of.get(dst.id)
            key = (src.id, frame[0].id if frame else None)
            sel = by_key.get(key)
            if sel is None and frame:
                # One a previous layout made, should the wire have been put back since
                sel = by_key[key] = next((m for m in frame[1] if self._selects(m, src)), None)
            if sel is None:
                sel = net.create(getattr(td, kind[0]), self._freeName(net, 'select_' + src.name))
                setattr(sel.par, kind[1], src.name)
                sel.nodeX, sel.nodeY = dst.nodeX - sel.nodeWidth - core.LAYOUT_GAP_X, dst.nodeY
                by_key[key] = sel
                made.append(sel)
                hosts.append(sel)
                if frame:
                    frame[1].append(sel)
                    declared = frame[0].fetch(self.FRAMED_KEY, None, search=False)
                    if declared is not None:
                        frame[0].store(self.FRAMED_KEY, list(declared) + [sel.name])
            dst.inputConnectors[k].connect(sel)
        return made

    def _arrange(self, net, hosts, near_inputs=False, avoid_others=True, frames=(), info=None):
        """
        Lay out `hosts` (and their docked operators) tidily. `frames` is [(annotation, [members])]:
        each annotation's members (hosts, or annotations also in `frames`) are laid out together
        inside it, and it's resized around them; the frames go in rows like text. With
        near_inputs, the group goes just right of the operators that feed it; otherwise it keeps
        its current top-left corner. With avoid_others, it then moves to the nearest spot clear
        of everything else. Returns the group's [width, height]; `info`, a dict, gets what
        core.layout_framed reports.
        """
        ids = {o.id for o in hosts}
        nodes, edges, specs = self._layoutInputs(net, hosts, frames)
        annots = [a for a, _ in frames]
        if frames:
            # top-left corner at (0, 0); frames in rows like text, wired groups kept whole
            pos, boxes = core.layout_framed(nodes, edges, specs, pack=True, info=info, refs=self._refLinks(hosts))
        else:
            pos, boxes = core.layout(nodes, edges), {}
        sizes = {}
        for o in hosts:
            sizes[o.id] = (o.nodeWidth, o.nodeHeight)
            for d in o.docked:
                sizes[d.id] = (d.nodeWidth, d.nodeHeight)
        for i, (_, _, w, h) in boxes.items():
            sizes[i] = (w, h)
        width = max(x + sizes[i][0] for i, (x, _) in pos.items())
        height = -min(y for _, y in pos.values())

        feeders = [i for o in hosts for i in o.inputs if i is not None and i.id not in ids and i.parent() == net]
        if near_inputs and feeders:
            left = max(f.nodeX + f.nodeWidth for f in feeders) + core.LAYOUT_GAP_X
            top = max(f.nodeY + f.nodeHeight for f in feeders)
        elif near_inputs:
            left, top = self._findEmptyArea(net, width, height, skip=list(hosts) + annots)
            top += height
        else:
            now = [core.get_bounds(o) for o in list(hosts) + annots]
            left = min(b['x'] for b in now)
            top = max(b['y'] + b['height'] for b in now)
        if avoid_others:
            left, bottom = self._findEmptyArea(net, width, height, left, top - height, margin=40,
                                               skip=list(hosts) + annots)
            top = bottom + height
        for i, (x, y) in pos.items():
            o = op(i)
            o.nodeX, o.nodeY = int(left + x), int(top + y)
            if i in boxes:
                o.nodeWidth, o.nodeHeight = boxes[i][2], boxes[i][3]
        return [int(width), int(height)]

    def _handleArrange(self, request, response):
        body = self._parseBody(request)
        if not body.get('path'):
            raise ApiError(400, 'Missing "path": the component to tidy')
        net = self._op(body.get('path'))
        if not net.isCOMP:
            raise ApiError(400, f'{net.path} is a {net.OPType}, not a COMP')
        names = body.get('ops')
        hosts = self._hosts(net)
        if names:
            if not isinstance(names, list):
                raise ApiError(400, '"ops" must be a list of operator names')
            by_name = {o.name: o for o in hosts}
            chosen = []
            for n in names:
                o = by_name.get(n)
                if o is None:
                    alike = core.closest(str(n), list(by_name))
                    raise ApiError(404, f'{net.path} has no operator {n} to arrange'
                                        + (f" (docked operators move with their host). Closest: {', '.join(alike)}."
                                           if alike else '.'))
                chosen.append(o)
            hosts = chosen
        # The whole network keeps each annotation's operators together inside it; named
        # operators move on their own and annotations stay where they are
        frames = [] if names else self._framesOf(net, hosts)
        if not hosts and not frames:
            return self._jsonResponse(response, 200, {'path': net.path, 'arranged': 0})
        # On by default: a Select only goes where the layout comes out better for it
        selects = body.get('selects', True) is not False and bool(frames)
        with core.undo_block(ui.undo, self._undoName('td_arrange'), self._undoOn(body)):
            made = self._wrapWithSelects(net, hosts, frames) if selects else []
            size = self._arrange(net, hosts, avoid_others=bool(names), frames=frames)
        reply = {'path': net.path, 'arranged': len(hosts), 'size': size}
        if frames:
            reply['annotations'] = len(frames)
        if made:
            reply['selects'] = [s.name for s in made]
        elif frames and size[0] > core.PACK_RATIO * size[1]:
            hint = self._wrapHint(net, hosts, frames, size)
            if hint:
                reply['hint'] = hint
        check = self._afterWrite([], moved=hosts)
        if check:
            reply['check'] = check
        return self._jsonResponse(response, 200, reply)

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
