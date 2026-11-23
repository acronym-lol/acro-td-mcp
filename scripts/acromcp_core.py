"""
Pure logic for AcroMCP: no TouchDesigner names, standard library only.

AcroMCP.py keeps the TD glue and imports this module, so everything here can be
unit tested with a plain Python (test/py/). Inside TD the module is a Text DAT
named `acromcp_core` in /AcroMCP, synced to this file, and imported by name.

Operators are duck-typed: anything with nodeX, nodeY, nodeWidth, nodeHeight
(and `docked`, `name`, `path` where used) works, so tests pass simple fakes.
"""

import ast
import contextlib
import difflib
import hmac
import ipaddress
import json
import linecache
import os
import socket
import tempfile
import traceback

REGISTRY_FILENAME = 'acro-td-mcp-instances.json'
PORT_RANGE = (54200, 54209)


# -----------------------------------------------------------------------------
# Request access
# -----------------------------------------------------------------------------

def header(request, name):
    """Case-insensitive lookup of an HTTP header in the webserverDAT request dict."""
    name = name.lower()
    for key, value in request.items():
        if isinstance(key, str) and key.lower() == name:
            return str(value)
    return ''


def host_part(address):
    """Strip the port from 'host:port' or '[v6]:port'."""
    address = (address or '').strip()
    if address.startswith('['):
        return address[1:].split(']', 1)[0]
    if address.count(':') == 1:
        return address.split(':', 1)[0]
    return address


def is_loopback_client(address):
    """True if the client address (as reported by the webserverDAT) is this machine."""
    try:
        ip = ipaddress.ip_address(host_part(address))
    except ValueError:
        return False
    if getattr(ip, 'ipv4_mapped', None):
        ip = ip.ipv4_mapped
    return ip.is_loopback


def is_loopback_host(host):
    """True if the Host header names this machine. Blocks DNS rebinding."""
    return host_part(host).lower() in ('localhost', '127.0.0.1', '::1')


def check_access(request, token):
    """
    Return (status, message) to reject the request, or None to allow it.

    The token is the real protection. The webserverDAT listens on every
    network interface and a 'clientAddress' request header can overwrite
    the address it reports, so the address and Host checks are defense in
    depth. The Host check blocks DNS rebinding; the Origin check keeps web
    pages out (the MCP server never sends one).
    """
    if not is_loopback_client(request.get('clientAddress', '')):
        return 403, 'AcroMCP only accepts requests from this machine'
    if not is_loopback_host(header(request, 'Host')):
        return 403, 'AcroMCP only accepts requests addressed to localhost'
    if header(request, 'Origin'):
        return 403, 'AcroMCP does not accept requests from web pages'
    scheme, _, sent = header(request, 'Authorization').partition(' ')
    if (not token or scheme.lower() != 'bearer'
            or not hmac.compare_digest(sent.strip().encode(), token.encode())):
        return 401, 'Missing or wrong AcroMCP token (it is in the instance registry)'
    if request.get('method') == 'POST':
        content_type = header(request, 'Content-Type').split(';')[0].strip().lower()
        if content_type != 'application/json':
            return 415, 'POST bodies must be sent as Content-Type: application/json'
    return None


# -----------------------------------------------------------------------------
# Instance registry
# -----------------------------------------------------------------------------

def registry_path(directory=None):
    """Path of the shared instance registry file."""
    return os.path.join(directory or tempfile.gettempdir(), REGISTRY_FILENAME)


def read_registry(path):
    """The registry's instances, or [] if the file is missing or unreadable."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r') as f:
            return json.load(f).get('instances', [])
    except (ValueError, IOError, AttributeError):
        return []


def write_registry(path, instances):
    """Write the registry, readable by this user only (it holds the tokens)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump({'instances': instances}, f, indent=2)
    if os.name != 'nt':
        # os.open's mode only applies when it creates the file
        os.chmod(path, 0o600)


def is_port_listening(port):
    """True if something already accepts connections on the port."""
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.2):
            return True
    except OSError:
        return False


def is_port_reserved(port):
    """
    True if the OS refuses to bind the port at all - on Windows, a range
    reserved by WinNAT (Hyper-V, WSL, Docker). Such a port looks free to
    netstat, but the webserver can never listen on it.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('0.0.0.0', port))
    except PermissionError:
        return True
    except OSError:
        # In use - possibly by this instance's own webserver. The registry
        # already tracks other instances.
        return False
    return False


def is_process_alive(pid):
    """True if a process with this PID is running."""
    if not pid:
        return False
    if os.name == 'nt':
        # os.kill(pid, 0) isn't a probe on Windows (signal 0 is CTRL_C_EVENT)
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: running, not ours
        try:
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def clean_stale_entries(instances, alive=is_process_alive):
    """Remove entries whose process has exited."""
    # Not a port test: on Windows, binding localhost succeeds while another
    # TD's webserver listens on 0.0.0.0, so live instances looked stale and
    # the next instance took their port.
    return [inst for inst in instances if alive(inst.get('pid'))]


def find_available_port(instances, own_port=None, start=PORT_RANGE[0], max_port=PORT_RANGE[1],
                        reserved=is_port_reserved, listening=is_port_listening):
    """
    The lowest port not used by other instances, not reserved by the OS, and
    with nothing else listening on it. TD's webserver will share a port that's
    already in use, so a bind test alone can't catch that. `own_port` is this
    instance's saved port, which its own webserver may already be listening on.
    """
    used_ports = {inst.get('port') for inst in instances}
    for port in range(start, max_port + 1):
        if port in used_ports or reserved(port):
            continue
        if port != own_port and listening(port):
            continue
        return port
    raise RuntimeError(f"No available ports in range {start}-{max_port}")


def plan_registration(instances, pid, project_name, project_path, now_iso, new_token,
                      pick_port, alive=is_process_alive):
    """
    Work out this instance's registry entry and the registry to write.

    On re-init (e.g. after editing AcroMCP.py) the process keeps its port and
    token, so the MCP client isn't stranded; its old entry is replaced. Stale
    entries are dropped. `pick_port(others)` is only called when the old port
    is missing or now taken. `new_token()` is only called when there is no
    token to keep. Returns (instances_to_write, entry).
    """
    mine = next((inst for inst in instances if inst.get('pid') == pid), {})
    others = [inst for inst in instances if inst.get('pid') != pid]
    others = clean_stale_entries(others, alive)

    port = mine.get('port')
    if not port or port in {inst.get('port') for inst in others}:
        port = pick_port(others)

    entry = {
        'port': port,
        'project_name': project_name,
        'project_path': project_path.replace('\\', '/'),
        'pid': pid,
        'started': mine.get('started') or now_iso,
        'token': mine.get('token') or new_token(),
    }
    return others + [entry], entry


def without_pid(instances, pid):
    """The registry with this process's entry removed."""
    return [inst for inst in instances if inst.get('pid') != pid]


# -----------------------------------------------------------------------------
# Network layout
# -----------------------------------------------------------------------------

def get_bounds(target):
    """Axis-aligned bounding box of an operator, including its docked operators."""
    x, y = target.nodeX, target.nodeY
    w, h = target.nodeWidth, target.nodeHeight

    min_x, min_y = x, y
    max_x, max_y = x + w, y + h

    docked = []
    for d in target.docked:
        dx, dy = d.nodeX, d.nodeY
        dw, dh = d.nodeWidth, d.nodeHeight
        min_x = min(min_x, dx)
        min_y = min(min_y, dy)
        max_x = max(max_x, dx + dw)
        max_y = max(max_y, dy + dh)
        docked.append({
            'name': d.name, 'path': d.path,
            'x': dx, 'y': dy, 'width': dw, 'height': dh,
        })

    return {
        'x': min_x, 'y': min_y,
        'width': max_x - min_x, 'height': max_y - min_y,
        'docked': docked,
    }


def get_all_bounds(children):
    """Bounds of each operator in `children` (the direct children of a COMP)."""
    results = []
    for child in children:
        b = get_bounds(child)
        b['name'] = child.name
        b['path'] = child.path
        results.append(b)
    return results


def check_overlap(b1, b2):
    """True if two bounding boxes overlap. Touching edges don't count."""
    if b1['x'] + b1['width'] <= b2['x']:
        return False
    if b2['x'] + b2['width'] <= b1['x']:
        return False
    if b1['y'] + b1['height'] <= b2['y']:
        return False
    if b2['y'] + b2['height'] <= b1['y']:
        return False
    return True


def find_empty_area(all_bounds, w, h, start_x=0, start_y=0, margin=50):
    """A position for a w x h block that keeps `margin` clear of every bounding box."""
    if not all_bounds:
        return [start_x, start_y]

    # Candidate positions: the start, and right of and below each child
    candidates = [(start_x, start_y)]
    for b in all_bounds:
        candidates.append((b['x'] + b['width'] + margin, b['y']))
        candidates.append((b['x'], b['y'] + b['height'] + margin))

    # Nearest to the start position first
    candidates.sort(key=lambda c: (c[0] - start_x) ** 2 + (c[1] - start_y) ** 2)

    for cx, cy in candidates:
        test = {'x': cx, 'y': cy, 'width': w, 'height': h}
        overlaps = False
        for b in all_bounds:
            padded = {
                'x': b['x'] - margin, 'y': b['y'] - margin,
                'width': b['width'] + margin * 2,
                'height': b['height'] + margin * 2,
            }
            if check_overlap(test, padded):
                overlaps = True
                break
        if not overlaps:
            return [cx, cy]

    # Fallback: far to the right of the rightmost child
    max_right = max(b['x'] + b['width'] for b in all_bounds)
    return [max_right + margin, start_y]


# -----------------------------------------------------------------------------
# Tidy layout (td_build, td_arrange, the check after writes)
# -----------------------------------------------------------------------------

LAYOUT_GAP_X = 70     # between columns
LAYOUT_GAP_Y = 40     # between operators in a column
DOCK_GAP = 30         # from a host's bottom down to its docked row, as TouchDesigner places them
DOCK_SPACE = 30       # between docked operators in that row
STRAY_DOCK = 200      # a docked operator farther than this from its host's box is stray


def dock_offsets(docks):
    """
    Where docked operators go relative to their host's lower-left corner: a row under the
    host, as TouchDesigner places a GLSL TOP's DATs (PROBES.md, Layout). `docks` is
    [(id, width, height)]; returns {id: (dx, dy)}.
    """
    out, x = {}, 0
    for did, w, h in docks:
        out[did] = (x, -DOCK_GAP - h)
        x += w + DOCK_SPACE
    return out


def _block(node):
    """The width and height a node takes with its docked row under it."""
    docks = node.get('docked') or []
    if not docks:
        return node['w'], node['h']
    row_w = sum(d['w'] for d in docks) + DOCK_SPACE * (len(docks) - 1)
    return max(node['w'], row_w), node['h'] + DOCK_GAP + max(d['h'] for d in docks)


def _reading_order(node):
    """Top to bottom, then left to right, by where a node is now."""
    return (-(node['y'] + node['h']), node['x'])


def layout(nodes, edges, origin=(0, 0), gap_x=LAYOUT_GAP_X, gap_y=LAYOUT_GAP_Y, row_width=None):
    """
    Positions for a tidy network.

    Wired operators form columns, left to right in wire order, each column ordered to cut
    crossing wires, and each operator level with its inputs where there's room. Separate
    wired groups stack downward; unwired operators fill rows under them. Docked operators
    sit in a row under their host.

    `nodes` is [{'id', 'w', 'h', 'x', 'y', 'docked': [{'id', 'w', 'h'}]}], with x and y the
    current lower-left corner (used only to keep the existing reading order); `edges` is
    [(from_id, to_id)]. Returns {id: (x, y)}, lower-left corners for every node and docked
    operator, with the layout's top-left corner at `origin`.
    """
    by_id = {n['id']: n for n in nodes}
    preds = {i: [] for i in by_id}
    succs = {i: [] for i in by_id}
    for a, b in edges:
        if a in by_id and b in by_id and a != b and a not in preds[b]:
            preds[b].append(a)
            succs[a].append(b)
    size = {i: _block(n) for i, n in by_id.items()}
    order = sorted(by_id, key=lambda i: _reading_order(by_id[i]))

    # Wired groups (connected components), top-most first
    groups, seen = [], set()
    for start in order:
        if start in seen or not (preds[start] or succs[start]):
            continue
        group, stack = [], [start]
        seen.add(start)
        while stack:
            c = stack.pop()
            group.append(c)
            for nb in preds[c] + succs[c]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        groups.append(sorted(group, key=order.index))

    tops = {}  # id -> (left, top) of its block; tops go negative downward
    top = 0.0
    for group in groups:
        placed, height = _layout_group(group, preds, succs, size, gap_x, gap_y)
        for i, (x, t) in placed.items():
            tops[i] = (x, top + t)
        top -= height + gap_y * 2

    loose = [i for i in order if not (preds[i] or succs[i])]
    if loose:
        width = row_width or max([x + size[i][0] for i, (x, _) in tops.items()] + [1200])
        x, row_h = 0.0, 0.0
        for i in loose:
            w, h = size[i]
            if x > 0 and x + w > width:
                top -= row_h + gap_y
                x, row_h = 0.0, 0.0
            tops[i] = (x, top)
            x += w + gap_x
            row_h = max(row_h, h)

    ox, oy = origin
    out = {}
    for i, (left, t) in tops.items():
        n = by_id[i]
        hx, hy = ox + left, oy + t - n['h']
        out[i] = (int(round(hx)), int(round(hy)))
        docks = [(d['id'], d['w'], d['h']) for d in n.get('docked') or []]
        for did, (dx, dy) in dock_offsets(docks).items():
            out[did] = (int(round(hx + dx)), int(round(hy + dy)))
    return out


def _layers(group, preds, succs):
    """Each node's column: the longest wire path to it. A loop is broken where it's entered first."""
    members = set(group)
    waiting = {i: sum(1 for p in preds[i] if p in members) for i in group}
    layer, queue = {}, [i for i in group if waiting[i] == 0]
    while len(layer) < len(group):
        if not queue:
            # Only loops are left: start one at the node with the fewest unplaced inputs
            rest = [i for i in group if i not in layer]
            queue = [min(rest, key=lambda i: (sum(1 for p in preds[i] if p not in layer), group.index(i)))]
        i = queue.pop(0)
        if i in layer:
            continue
        layer[i] = max([layer[p] + 1 for p in preds[i] if p in layer] or [0])
        for s in succs[i]:
            if s in members and s not in layer:
                waiting[s] -= 1
                if waiting[s] <= 0:
                    queue.append(s)
    return layer


def _layout_group(group, preds, succs, size, gap_x, gap_y):
    """Columns for one wired group: returns ({id: (left, top)}, height)."""
    layer = _layers(group, preds, succs)
    cols = [[] for _ in range(max(layer.values()) + 1)]
    for i in group:  # group is in reading order, the starting order in each column
        cols[layer[i]].append(i)

    def rank():
        return {i: (k + 0.5) / len(col) for col in cols for k, i in enumerate(col)}

    # Barycentre sweeps: order each column by where its inputs (then outputs) sit
    for _ in range(4):
        for k in range(1, len(cols)):
            r = rank()
            cols[k].sort(key=lambda i: sum(r[p] for p in preds[i]) / len(preds[i]) if preds[i] else r[i])
        for k in range(len(cols) - 2, -1, -1):
            r = rank()
            cols[k].sort(key=lambda i: sum(r[s] for s in succs[i]) / len(succs[i]) if succs[i] else r[i])

    placed, x, bottom = {}, 0.0, 0.0
    for col in cols:
        prev_bottom = None
        for i in col:
            w, h = size[i]
            inputs = [placed[p][1] for p in preds[i] if p in placed]
            t = sum(inputs) / len(inputs) if inputs else (0.0 if prev_bottom is None else prev_bottom - gap_y)
            if prev_bottom is not None:
                t = min(t, prev_bottom - gap_y)
            placed[i] = (x, t)
            prev_bottom = t - h
            bottom = min(bottom, prev_bottom)
        x += max(size[i][0] for i in col) + gap_x
    return placed, -bottom


def wire_order(ids, edges):
    """
    Each id's place in signal order: sources first, then what they feed, keeping the given
    order among equals. Loops don't stop it. Returns {id: rank}.
    """
    preds = {i: [] for i in ids}
    succs = {i: [] for i in ids}
    for a, b in edges:
        if a in preds and b in preds and a != b:
            preds[b].append(a)
            succs[a].append(b)
    given = {i: k for k, i in enumerate(ids)}
    layer = _layers(list(ids), preds, succs)
    ranked = sorted(ids, key=lambda i: (layer[i], given[i]))
    return {i: k for k, i in enumerate(ranked)}


def tidy_report(items, watch=None, stray=STRAY_DOCK, limit=8):
    """
    What's untidy in one network, for the check after a write. `items` is
    [{'name', 'x', 'y', 'w', 'h', 'dock': the host's name or None}]. With `watch` (the
    names a write made or moved), only problems that involve them. Returns only the
    non-empty keys: overlaps (pairs of names), at_origin (watched operators left at 0,0
    beside others), stray_docks (docked operators far from their host).
    """
    boxes = {it['name']: it for it in items}
    watched = [n for n in (boxes if watch is None else watch) if n in boxes]
    box = lambda it: {'x': it['x'], 'y': it['y'], 'width': it['w'], 'height': it['h']}
    overlaps, seen = [], set()
    for a in watched:
        for b, other in boxes.items():
            pair = tuple(sorted((a, b)))
            if b == a or pair in seen:
                continue
            seen.add(pair)
            if check_overlap(box(boxes[a]), box(other)):
                overlaps.append(list(pair))
    # Left at 0,0 only means something for operators a write just made
    at_origin = [n for n in watched if watch is not None and len(boxes) > 1
                 and boxes[n]['x'] == 0 and boxes[n]['y'] == 0 and not boxes[n].get('dock')]
    stray_docks = []
    for n in (boxes if watch is None else set(watched) | {it['name'] for it in items if it.get('dock') in watched}):
        it = boxes[n]
        host = boxes.get(it.get('dock') or '')
        if host is None:
            continue
        gap_x = max(host['x'] - (it['x'] + it['w']), it['x'] - (host['x'] + host['w']), 0)
        gap_y = max(host['y'] - (it['y'] + it['h']), it['y'] - (host['y'] + host['h']), 0)
        if max(gap_x, gap_y) > stray:
            stray_docks.append(n)
    out = {}
    for key, found in (('overlaps', overlaps), ('at_origin', sorted(at_origin)), ('stray_docks', sorted(stray_docks))):
        if found:
            out[key] = found[:limit]
    return out


# -----------------------------------------------------------------------------
# Running code (td_execute)
# -----------------------------------------------------------------------------

# The file name td_execute code runs under: tracebacks show it, with the code's own lines
CODE_FILENAME = '<td_execute>'


def run_code(code, namespace):
    """
    Run `code` in `namespace` the way a notebook cell runs, and return (kind, value).

    A lone expression is evaluated: ('eval', its value). Statements are executed, and
    when the last one is an expression its value comes back: ('exec', value or None).
    Everything shares the one namespace, so functions and comprehensions see the code's
    top-level names. A SyntaxError propagates unchanged.
    """
    # Register the source so tracebacks can quote the code's lines
    linecache.cache[CODE_FILENAME] = (len(code), None, code.splitlines(True), CODE_FILENAME)
    try:
        expression = compile(code, CODE_FILENAME, 'eval')
    except SyntaxError:
        expression = None
    if expression is not None:
        return 'eval', eval(expression, namespace)
    tree = ast.parse(code, CODE_FILENAME, 'exec')
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    exec(compile(tree, CODE_FILENAME, 'exec'), namespace)
    if last is None:
        return 'exec', None
    return 'exec', eval(compile(ast.Expression(last.value), CODE_FILENAME, 'eval'), namespace)


def user_traceback(exc, filename=CODE_FILENAME):
    """
    The traceback of an exception from td_execute code, starting at the code's own
    frames: AcroMCP's frames above them are noise to whoever wrote the code.
    """
    te = traceback.TracebackException.from_exception(exc)
    frames = list(te.stack)
    first = next((i for i, f in enumerate(frames) if f.filename == filename), None)
    te.stack = traceback.StackSummary.from_list(frames[first:] if first is not None else [])
    return ''.join(te.format()).strip()


# -----------------------------------------------------------------------------
# Undo
# -----------------------------------------------------------------------------

@contextlib.contextmanager
def undo_block(undo, name, enable=True):
    """
    Make everything inside one undo step named `name`, given TouchDesigner's `ui.undo`.

    AcroMCP's requests run with undo recording off, but a block records anyway
    (PROBES.md, Undo). An empty block leaves no step, so wrapping a request that ends
    up changing nothing costs nothing. The block always closes, even on an exception,
    keeping what changed before it. Changes deferred with run() aren't part of it.
    """
    opened = False
    if enable and undo is not None:
        try:
            undo.startBlock(name)
            opened = True
        except Exception:
            pass
    try:
        yield opened
    finally:
        if opened:
            try:
                undo.endBlock()
            except Exception:
                pass


# -----------------------------------------------------------------------------
# Reading operators (td_op, td_errors)
# -----------------------------------------------------------------------------

def glsl_compile_errors(info_text, limit=20):
    """
    The error lines of a GLSL operator's `_info` DAT text, which is where TouchDesigner
    puts compile errors (the operator itself only warns). The summary line is dropped.
    """
    errors = []
    for line in (info_text or '').splitlines():
        line = line.strip()
        if line.lower().startswith('error') and 'compilation errors' not in line:
            errors.append(line)
    return errors[:limit]


def compact_value(value, max_len=200):
    """A parameter value made small for a reply: floats to 6 significant digits, operators
    as their paths, long strings cut short."""
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):
            return str(value)
        rounded = float('%.6g' % value)
        return int(rounded) if rounded.is_integer() and abs(rounded) < 1e15 else rounded
    if not isinstance(value, str):
        path = getattr(value, 'path', None)
        value = path if isinstance(path, str) else str(value)
    return value if len(value) <= max_len else value[:max_len] + '...'


def par_summary(par):
    """
    One parameter for a reply: its value, or for a parameter driven by something else,
    what drives it and the value it gives.
    """
    value = compact_value(par.eval())
    mode = getattr(getattr(par, 'mode', None), 'name', 'CONSTANT')
    if mode == 'EXPRESSION':
        return {'expr': par.expr, 'value': value}
    if mode == 'BIND':
        return {'bind': par.bindExpr, 'value': value}
    if mode == 'EXPORT':
        return {'export': getattr(getattr(par, 'exportOP', None), 'path', None), 'value': value}
    return value


def closest(name, candidates, n=3):
    """Up to n of `candidates` that look like `name`, most alike first, for a 'did you mean'."""
    lower = {}
    for c in candidates:
        lower.setdefault(c.lower(), c)
    key = name.lower()
    found = difflib.get_close_matches(key, list(lower), n=n, cutoff=0.6)
    # Names that start with it too, e.g. 'resolution' -> resolutionw, resolutionh
    found += sorted(c for c in lower if c.startswith(key) and c != key and c not in found)
    return [lower[f] for f in found[:n]]


# -----------------------------------------------------------------------------
# Images and values (td_view, td_values)
# -----------------------------------------------------------------------------

# td_view's sizes: the longest side in pixels. Images never grow past their source.
VIEW_SIZES = {'small': 256, 'medium': 512, 'large': 1024}

# An OP Viewer TOP takes a varying number of frames to draw what it's pointed at: a CHOP
# graph was black after 3 and drawn by 10, a table half drawn at 10 (PROBES.md, Images).
# So the first look comes VIEWER_FRAMES on (as run(delayFrames=...), which counts the
# current frame), then every VIEWER_STEP frames until viewer_settled(), at most VIEWER_TRIES times.
VIEWER_FRAMES = 5
VIEWER_STEP = 3
VIEWER_TRIES = 8


def viewer_settled(previous, current, tolerance=0.01):
    """
    True once an OP Viewer has drawn: something covers the image (`current` is the mean
    alpha, 0 to 1) and the covered share hasn't changed since the previous look.
    """
    return previous is not None and current > 0 and abs(current - previous) <= tolerance

# How many captures td_view keeps on disk when asked to save them
VIEW_FILES_KEPT = 50


def view_size(width, height, size):
    """The capture resolution for a `size` preset: the longest side at most `size`, aspect kept."""
    width, height = max(1, int(width)), max(1, int(height))
    scale = min(1.0, float(size) / max(width, height))
    return max(1, int(round(width * scale))), max(1, int(round(height * scale)))


def viewer_aspect(width=None, height=None):
    """The aspect an OP Viewer capture uses: a panel's own, else 16:9 (graphs, tables, geometry)."""
    if width and height and width > 0 and height > 0:
        return float(width), float(height)
    return 16.0, 9.0


def blank_note(minimum, maximum, mean, alpha_max=1.0, step=1.0 / 255):
    """
    A note when an image shows nothing useful: fully transparent, all black, or one flat
    colour. `minimum`, `maximum` and `mean` are per-channel RGB values from 0 to 1.
    None when the image has any variation.
    """
    if alpha_max < step:
        return 'The image is fully transparent.'
    if all(hi - lo < step for lo, hi in zip(minimum, maximum)):
        if max(maximum) < step:
            return 'The image is all black.'
        return 'The image is one flat colour: rgb(%d, %d, %d).' % tuple(int(round(m * 255)) for m in mean)
    return None


def grid_rows(cells, digits=3):
    """A sample grid for a reply, top row first, values rounded. `cells` is rows of RGB triples."""
    return [[[round(float(v), digits) for v in cell] for cell in row] for row in cells]


def channel_stats(name, samples, digits=4):
    """Min, max, mean and last value of one CHOP channel's samples."""
    samples = [float(s) for s in samples]
    if not samples:
        return {'name': name}
    r = lambda v: compact_value(round(v, digits))
    return {'name': name, 'min': r(min(samples)), 'max': r(max(samples)),
            'mean': r(sum(samples) / len(samples)), 'last': r(samples[-1])}


def compare_grids(a, b):
    """How two sample grids differ: the mean and largest absolute difference over every cell and channel."""
    diffs = [abs(x - y) for ra, rb in zip(a, b) for ca, cb in zip(ra, rb) for x, y in zip(ca, cb)]
    if not diffs:
        return None
    return {'mean_abs': round(sum(diffs) / len(diffs), 4), 'max_abs': round(max(diffs), 4)}


def compare_channels(a, b):
    """Per-channel difference of two CHOPs' stats, matched by name: how far each mean and last value moved."""
    by_name = {c['name']: c for c in b}
    out = []
    for c in a:
        other = by_name.get(c['name'])
        if other is None or 'mean' not in c or 'mean' not in other:
            continue
        out.append({'name': c['name'],
                    'mean': compact_value(round(other['mean'] - c['mean'], 4)),
                    'last': compact_value(round(other['last'] - c['last'], 4))})
    return out


def view_file_name(op_name, counter, fmt):
    """A capture's file name: unique per capture, and readable."""
    safe = ''.join(ch if ch.isalnum() or ch in '_-' else '_' for ch in op_name)[:40] or 'view'
    return '%s_%04d.%s' % (safe, counter, fmt)


def view_folder(temp_dir, pid):
    """Where one TouchDesigner instance saves td_view captures."""
    return os.path.join(temp_dir, 'acro-td-mcp', 'views-%d' % pid)


def dead_view_folders(names, alive):
    """The view folders (of `names`) whose TouchDesigner has exited, given alive(pid)."""
    dead = []
    for name in names:
        if name.startswith('views-') and name[6:].isdigit() and not alive(int(name[6:])):
            dead.append(name)
    return dead


def stale_files(names_with_times, keep=VIEW_FILES_KEPT):
    """The names to delete so only the newest `keep` remain, given (name, modified time) pairs."""
    newest_first = sorted(names_with_times, key=lambda nt: nt[1], reverse=True)
    return [name for name, _ in newest_first[keep:]]


# -----------------------------------------------------------------------------
# Follow: keep the network editor on what a write made or changed
# -----------------------------------------------------------------------------

# TouchDesigner's own networks. Operators made there are never followed.
FOLLOW_SKIP = ('/local', '/sys', '/ui', '/perform')

# Width of the network editor's parameter panel, in pixels. Measured on TD 2025.32820
# at 100% UI scale: home() centres an operator this far left of the pane's centre.
PARAM_PANEL_PX = 400

# How long Follow waits after a write before touching the editor, as run(delayFrames=...).
# run() counts the frame that schedules it, so 3 is two frames later.
FOLLOW_DELAY_FRAMES = 3


def _under(path, prefix):
    return bool(prefix) and (path == prefix or path.startswith(prefix.rstrip('/') + '/'))


def td_system_path(path):
    """True for paths in TouchDesigner's own networks (/local, /sys, /ui, /perform)."""
    return any(_under(path, prefix) for prefix in FOLLOW_SKIP)


def follow_skipped(path, own_path):
    """True for operators Follow ignores: TouchDesigner's own networks, and AcroMCP itself."""
    return td_system_path(path) or _under(path, own_path)


# The methods TouchDesigner Python makes operators with (COMP.create, copy, copyOPs, loadTox; ui.copyOPs/paste)
CREATORS = frozenset(('create', 'copy', 'copyOPs', 'loadTox', 'paste', 'pasteOPs'))


def may_create(code):
    """
    Whether Python source could make operators: it names one of CREATORS anywhere,
    nested functions included. Code that can't is spared the two passes over every
    operator that finding new ones takes (about 2.4 ms on a 6,000-operator project).
    Code that doesn't compile can't make anything.
    """
    try:
        compiled = compile(code, CODE_FILENAME, 'exec')
    except (SyntaxError, ValueError):
        return False
    stack = [compiled]
    while stack:
        c = stack.pop()
        if CREATORS.intersection(c.co_names):
            return True
        stack.extend(k for k in c.co_consts if hasattr(k, 'co_names'))
    return False


def highest_id(objects):
    """The highest `id` among `objects` (0 for none): taken before a write, for made_since after it."""
    return max((o.id for o in objects), default=0)


def made_since(objects, base):
    """
    The objects with an id above `base`, oldest first: what a write made, given the
    highest id that existed before it.

    TouchDesigner numbers operators in creation order and never reuses an id, so this
    holds however many were made and destroyed in between. (Walking ids upward from the
    last one seen didn't: operators made and destroyed outside any write left gaps of
    over 1,500 ids, and a walk that gives up after a few hundred misses never got past them.)
    """
    return sorted((o for o in objects if o.id > base), key=lambda o: o.id)


def follow_group(items):
    """
    Which network to show, from (parent_path, bounds) pairs in creation order.

    The network holding most of the items wins; on a tie, the one used last.
    Returns (parent_path, (x0, y0, x1, y1)) covering that network's items, or None.
    """
    if not items:
        return None
    counts, last = {}, {}
    for i, (parent, _) in enumerate(items):
        counts[parent] = counts.get(parent, 0) + 1
        last[parent] = i
    best = max(counts, key=lambda p: (counts[p], last[p]))
    boxes = [b for p, b in items if p == best]
    return best, (
        min(b['x'] for b in boxes), min(b['y'] for b in boxes),
        max(b['x'] + b['width'] for b in boxes), max(b['y'] + b['height'] for b in boxes),
    )


def follow_view(box, centre, zoom, pane_px, panel_px=0, entering=False, margin=0.1, min_zoom=0.05,
                max_zoom=1.0):
    """
    Where to put a network editor so `box` (x0, y0, x1, y1, network units) is in view.

    `centre` and `zoom` are the pane's x, y and zoom: x, y is the network point at the
    pane's centre, and one unit is `zoom` pixels. `pane_px` is the pane's (width, height)
    in pixels, and `panel_px` how much of its right side the parameter panel covers.

    Returns the new (x, y, zoom), or None when the box is already in view and the pane
    stays in the same network (`entering` False): then a zoom someone chose is left alone.
    When it does move, it zooms out to fit and never in, and caps the zoom at `max_zoom`.
    A fresh COMP opens at about 10x, and a pane can stay on a COMP that was destroyed and
    made again at the same path, so without the cap Follow kept panning at 11x.
    """
    x0, y0, x1, y1 = box
    w_px = max(1.0, pane_px[0] - panel_px)
    h_px = max(1.0, pane_px[1])
    usable = 1.0 - 2 * margin
    if not entering:
        vis_cx = centre[0] - panel_px / 2.0 / zoom
        half_w = w_px * usable / 2.0 / zoom
        half_h = h_px * usable / 2.0 / zoom
        if (x0 >= vis_cx - half_w and x1 <= vis_cx + half_w
                and y0 >= centre[1] - half_h and y1 <= centre[1] + half_h):
            return None
    fit = min(w_px * usable / max(1.0, x1 - x0), h_px * usable / max(1.0, y1 - y0))
    new_zoom = max(min_zoom, min(zoom, fit, max_zoom))
    return ((x0 + x1) / 2.0 + panel_px / 2.0 / new_zoom, (y0 + y1) / 2.0, new_zoom)


def follow_frames(seconds, rate):
    """How many frames a glide of `seconds` takes at `rate` frames a second. 0 means jump."""
    try:
        return max(0, int(round(float(seconds) * float(rate))))
    except (TypeError, ValueError):
        return 0


def ease_out_cubic(t):
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def follow_step(start, end, t):
    """
    The view (x, y, zoom) a fraction `t` of the way through a glide from `start` to `end`.

    Eased out: fast at first, settling at the end. The zoom changes geometrically, so
    each frame scales the view by the same factor. When the zoom changes, the centre moves
    in step with the visible width (1 / zoom) instead of on its own: zoomed in, the scene
    would otherwise sweep past faster than you can follow, and zoomed out it would crawl.
    """
    e = ease_out_cubic(t)
    (x0, y0, z0), (x1, y1, z1) = start, end
    z = z0 * (z1 / z0) ** e
    if abs(z1 / z0 - 1.0) > 0.05:
        s = (1.0 / z - 1.0 / z0) / (1.0 / z1 - 1.0 / z0)
    else:
        s = e
    return (x0 + (x1 - x0) * s, y0 + (y1 - y0) * s, z)


def view_moved(expected, actual, units=0.5, zoom_ratio=0.001):
    """
    True when the pane isn't where a glide last put it: someone panned or zoomed it,
    or it changed network. `units` is network units, `zoom_ratio` a relative change.
    """
    (ex, ey, ez), (ax, ay, az) = expected, actual
    return (abs(ax - ex) > units or abs(ay - ey) > units
            or abs(az / ez - 1.0) > zoom_ratio)
