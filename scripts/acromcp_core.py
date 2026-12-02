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
import re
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
LANE = 24             # the height a wire passing through a column reserves there
LANE_GAP = 20         # between a lane and the operators above and below it
FRAME_PAD = 20        # between an annotation's edges and the operators it frames
FRAME_TITLE = 30      # an annotation's title bar: its Titleheight, inside its box
FRAME_LINE = 18       # a line of annotation body text at the default size (PROBES.md, Annotations)
FRAME_CHAR = 6.5      # the width of a body character, a little over what TD draws
FRAME_GREY = (0.45, 0.45, 0.45)  # the colour TD gives an annotation made in the editor
# Annotation colours by name: muted, so operators and text stay readable on them. The same
# colour marks the same kind of work; new annotations without one take the next unused.
FRAME_COLORS = {
    'blue': (0.22, 0.29, 0.40),
    'green': (0.23, 0.34, 0.22),
    'amber': (0.40, 0.32, 0.16),
    'purple': (0.31, 0.23, 0.38),
    'teal': (0.17, 0.34, 0.34),
    'red': (0.40, 0.20, 0.20),
    'grey': (0.32, 0.32, 0.32),
}


def next_frame_color(used):
    """The first colour in FRAME_COLORS not in `used` (rgb triples), or by count once all are."""
    used = [tuple(round(v, 2) for v in c) for c in used]
    names = list(FRAME_COLORS)
    for n in names:
        if tuple(round(v, 2) for v in FRAME_COLORS[n]) not in used:
            return FRAME_COLORS[n]
    return FRAME_COLORS[names[len(used) % len(names)]]


def dock_offsets(docks, host_w=0, side='right'):
    """
    Where docked operators go relative to their host's lower-left corner: a row under the
    host. 'right' starts at the host's left edge and runs right, as TouchDesigner places a
    GLSL TOP's DATs (PROBES.md, Layout); 'left' ends at the host's right edge instead, for
    when a wire would cross the row the other way. `docks` is [(id, width, height)];
    returns {id: (dx, dy)}.
    """
    row_w = sum(w for _, w, _ in docks) + DOCK_SPACE * (len(docks) - 1) if docks else 0
    x = 0 if side == 'right' else host_w - row_w
    out = {}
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


def wire_points(src, dst, k=0, nin=1, segs=16, sy=None, ey=None):
    """
    A wire as TouchDesigner draws it, near enough: from the middle of the source box's
    right edge to input k of nin on the target box's left edge (inputs spread evenly), a
    cubic with level ends. Boxes are (x0, y0, x1, y1), y up; sy and ey override where the
    ends are. Returns points along it.
    """
    sx = src[2]
    sy = (src[1] + src[3]) / 2 if sy is None else sy
    ex = dst[0]
    ey = dst[3] - (dst[3] - dst[1]) * (k + 1) / (nin + 1) if ey is None else ey
    d = max(abs(ex - sx) * 0.5, 40)
    p = [(sx, sy), (sx + d, sy), (ex - d, ey), (ex, ey)]
    pts = []
    for i in range(segs + 1):
        t = i / segs
        a, b, c, e = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        pts.append((a * p[0][0] + b * p[1][0] + c * p[2][0] + e * p[3][0],
                    a * p[0][1] + b * p[1][1] + c * p[2][1] + e * p[3][1]))
    return pts


def _segment_hits(p, q, x0, y0, x1, y1):
    """Does the segment p-q pass through the rectangle? (Liang-Barsky clipping.)"""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for pk, qk in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if pk == 0:
            if qk < 0:
                return False
        else:
            t = qk / pk
            if pk < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def wire_crosses(pts, box, extent=None):
    """
    Does a wire (points from wire_points) pass through a box (x0, y0, x1, y1)? Grazing an
    edge doesn't count: the box is taken 3 units in. `extent` is the wire's own bounding
    box, when the caller has it.
    """
    x0, y0, x1, y1 = box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3
    if x0 >= x1 or y0 >= y1:
        return False
    if extent is None:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        extent = (min(xs), min(ys), max(xs), max(ys))
    if x1 < extent[0] or x0 > extent[2] or y1 < extent[1] or y0 > extent[3]:
        return False
    return any(_segment_hits(pts[i], pts[i + 1], x0, y0, x1, y1) for i in range(len(pts) - 1))


def _edges_and_inputs(by_id, edges):
    """preds/succs as [(id, input index)], and each node's input count."""
    preds = {i: [] for i in by_id}
    succs = {i: [] for i in by_id}
    for e in edges:
        a, b = e[0], e[1]
        if a not in by_id or b not in by_id or a == b or any(p == a for p, _ in preds[b]):
            continue
        k = e[2] if len(e) > 2 and e[2] is not None else len(preds[b])
        preds[b].append((a, k))
        succs[a].append((b, k))
    for i in by_id:
        preds[i].sort(key=lambda pk: pk[1])
    nin = {i: max([by_id[i].get('nin') or 0, 1] + [k + 1 for _, k in preds[i]]) for i in by_id}
    return preds, succs, nin


def wire_hits(nodes, edges, pos):
    """
    Wires that run over an operator: [(from, to, over)], one for each operator box a wire
    crosses other than its own two ends, docked operators included. `nodes` and `edges` are
    as for layout(); `pos` is {id: (x, y)}, lower-left corners, for nodes and docks.
    """
    by_id = {n['id']: n for n in nodes}
    preds, _, nin = _edges_and_inputs(by_id, edges)
    boxes = {}
    for n in nodes:
        x, y = pos[n['id']]
        boxes[n['id']] = (x, y, x + n['w'], y + n['h'])
        for d in n.get('docked') or []:
            dx, dy = pos[d['id']]
            boxes[d['id']] = (dx, dy, dx + d['w'], dy + d['h'])
    hits = []
    for b in by_id:
        for a, k in preds[b]:
            pts = wire_points(boxes[a], boxes[b], k, nin[b])
            for other, box in boxes.items():
                if other not in (a, b) and wire_crosses(pts, box):
                    hits.append((a, b, other))
    return hits


def layout(nodes, edges, origin=(0, 0), gap_x=LAYOUT_GAP_X, gap_y=LAYOUT_GAP_Y, row_width=None):
    """
    Positions for a tidy network whose wires stay off operators.

    Wired operators form columns in wire order. A source sits just left of what it feeds, a
    wire that skips columns reserves a lane through each column it passes so nothing sits in
    its way, and each operator lines up with the input whose wire is longest (a short wire can
    bend in the gap between columns; a long one would cut across). Columns are ordered to cut
    crossing wires. Then each operator picks its place in its column, and each docked row the
    side of its host it runs to, by testing the wires' curves against every box. Separate wired
    groups stack downward; unwired operators fill rows under them.

    `nodes` is [{'id', 'w', 'h', 'x', 'y', 'nin', 'docked': [{'id', 'w', 'h', 'x'}]}]: x and y
    are the current lower-left corner (they only keep the reading order), nin the number of
    input connectors, and docked operators keep their left-to-right order when they have an x.
    `edges` is [(from, to)] or [(from, to, input index)]. Returns {id: (x, y)}, lower-left
    corners for every node and docked operator, with the layout's top-left corner at `origin`.
    """
    nodes = [dict(n) for n in nodes]
    for n in nodes:
        docks = n.get('docked') or []
        if docks and all('x' in d for d in docks):
            n['docked'] = sorted(docks, key=lambda d: d['x'])
    by_id = {n['id']: n for n in nodes}
    preds, succs, nin = _edges_and_inputs(by_id, edges)
    size = {i: _block(n) for i, n in by_id.items()}
    order = sorted(by_id, key=lambda i: _reading_order(by_id[i]))

    # Wired groups (connected components), top-most first
    groups, seen = [], set()
    rank = {i: k for k, i in enumerate(order)}
    for start in order:
        if start in seen or not (preds[start] or succs[start]):
            continue
        group, stack = [], [start]
        seen.add(start)
        while stack:
            c = stack.pop()
            group.append(c)
            for nb, _ in preds[c] + succs[c]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        groups.append(sorted(group, key=rank.get))

    slot = {}  # id -> (column left, column width, block top); tops go negative downward
    top = 0.0
    for group in groups:
        placed, height = _layout_group(group, by_id, preds, succs, nin, size, gap_x, gap_y)
        for i, (x, w, t) in placed.items():
            slot[i] = (x, w, top + t)
        top -= height + gap_y * 2

    loose = [i for i in order if not (preds[i] or succs[i])]
    if loose:
        width = row_width or max([x + w for x, w, _ in slot.values()] + [1200])
        x, row_h = 0.0, 0.0
        for i in loose:
            w, h = size[i]
            if x > 0 and x + w > width:
                top -= row_h + gap_y
                x, row_h = 0.0, 0.0
            slot[i] = (x, w, top)
            x += w + gap_x
            row_h = max(row_h, h)

    ox, oy = origin
    slot = {i: (ox + x, w, oy + t) for i, (x, w, t) in slot.items()}
    choice = _refine(by_id, preds, nin, size, slot)
    out = {}
    for i in slot:
        host, docks = _boxes(by_id[i], size[i], slot[i], *choice[i])
        out[i] = (int(round(host[0])), int(round(host[1])))
        for d, box in zip(by_id[i].get('docked') or [], docks):
            out[d['id']] = (int(round(box[0])), int(round(box[1])))
    return out


def _boxes(node, block, slot, align, side):
    """A node's own box and its docked boxes, placed in its column slot: (host, [docks])."""
    cx, cw, t = slot
    bx = cx if align == 'left' else cx + cw - block[0]
    hx = bx if side == 'right' else bx + block[0] - node['w']
    hy = t - node['h']
    docks = [(d['id'], d['w'], d['h']) for d in node.get('docked') or []]
    offsets = dock_offsets(docks, node['w'], side)
    host = (hx, hy, hx + node['w'], hy + node['h'])
    return host, [(hx + offsets[i][0], hy + offsets[i][1], hx + offsets[i][0] + w, hy + offsets[i][1] + h)
                  for i, w, h in docks]


def _out_offset(node, target=None):
    """
    How far below its top a node's output to `target` sits: the middle, or for a frame
    ('out_y' is {target: offset}) where the wire to that target leaves it.
    """
    out = node.get('out_y')
    if isinstance(out, dict):
        return out[target] if target in out else next(iter(out.values()), node['h'] / 2)
    return out if out is not None else node['h'] / 2


def _in_offset(node, k, nin):
    """How far below its top input k of nin sits: spread evenly, or where a frame's wire enters it."""
    ports = node.get('in_y') or ()
    return ports[k] if k < len(ports) else node['h'] * (k + 1) / (nin + 1)


def _refine(by_id, preds, nin, size, slot):
    """
    Pick each node's place in its column (left or right, when it's narrower than the column)
    and its docked row's side, keeping wires off boxes: a greedy pass over the nodes, each
    taking the choice that crosses the fewest boxes. Returns {id: (align, side)}.
    """
    choice = {i: ('left', 'right') for i in slot}
    options = {}
    for i in slot:
        if by_id[i].get('pin'):
            continue
        aligns = ['left', 'right'] if size[i][0] < slot[i][1] else ['left']
        sides = ['right', 'left'] if by_id[i].get('docked') and size[i][0] > by_id[i]['w'] else ['right']
        if len(aligns) * len(sides) > 1:
            options[i] = [(a, s) for a in aligns for s in sides]
    if not options:
        return choice
    edges = [(a, b, k) for b in slot for a, k in preds[b] if a in slot]
    boxes = {i: _boxes(by_id[i], size[i], slot[i], *choice[i]) for i in slot}

    def curve(e):
        a, b, k = e
        src, dst = boxes[a][0], boxes[b][0]
        sy = src[3] - _out_offset(by_id[a], b)
        pts = wire_points(src, dst, sy=sy, ey=dst[3] - _in_offset(by_id[b], k, nin[b]))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return pts, (min(xs), min(ys), max(xs), max(ys))

    curves = {e: curve(e) for e in edges}
    touching = {i: [e for e in edges if i in (e[0], e[1])] for i in options}

    def cost(i):
        """Boxes crossed by i's wires, plus i's boxes crossed by everyone else's."""
        n = 0
        mine = touching[i]
        for e in mine:
            pts, ext = curves[e]
            for j, (host, docks) in boxes.items():
                if j not in (e[0], e[1]) and wire_crosses(pts, host, ext):
                    n += 1
                n += sum(1 for box in docks if wire_crosses(pts, box, ext))
        host, docks = boxes[i]
        for e in edges:
            if i in (e[0], e[1]):
                continue
            pts, ext = curves[e]
            n += wire_crosses(pts, host, ext)
            n += sum(1 for box in docks if wire_crosses(pts, box, ext))
        return n

    for _ in range(2):
        changed = False
        for i, opts in options.items():
            best, best_cost = choice[i], None
            for opt in opts:
                boxes[i] = _boxes(by_id[i], size[i], slot[i], *opt)
                for e in touching[i]:
                    curves[e] = curve(e)
                c = cost(i)
                if best_cost is None or c < best_cost:
                    best, best_cost = opt, c
            changed = changed or best != choice[i]
            choice[i] = best
            boxes[i] = _boxes(by_id[i], size[i], slot[i], *best)
            for e in touching[i]:
                curves[e] = curve(e)
        if not changed:
            break
    return choice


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


def _layout_group(group, by_id, preds, succs, nin, size, gap_x, gap_y):
    """
    Columns for one wired group: returns ({id: (column left, column width, block top)}, height).
    A node with 'pin' stands for a wire to or from outside an annotation (layout_framed):
    'left' ones stay in the first column and 'right' ones go past the last.
    """
    P = {i: [p for p, _ in preds[i]] for i in group}
    S = {i: [s for s, _ in succs[i]] for i in group}
    layer = _layers(group, P, S)
    pin = {i: by_id[i].get('pin') for i in group}
    free = [i for i in group if not pin[i]]
    if any(p == 'left' for p in pin.values()) and any(layer[i] == 0 for i in free):
        # Wires from outside come in at the left edge: a column of their own, ahead of everything
        for i in free:
            layer[i] += 1
    last = max([layer[i] for i in free] or [0])
    for i in group:
        if pin[i] == 'left':
            layer[i] = 0
        elif pin[i] == 'right':
            layer[i] = last + 1

    # 1. A source, or a node with as many outputs as inputs, moves right next to what it
    # feeds, so a feedback chain doesn't start at the far left with long wires
    for i in sorted(free, key=lambda i: -layer[i]):
        outs = [layer[s] for s in S[i]]
        if outs and min(outs) > layer[i] + 1 and len(S[i]) >= len(P[i]):
            layer[i] = min(outs) - 1

    # 2. A wire that skips columns gets a lane in each column it passes: ('lane', a, b, n)
    vp = {i: [] for i in group}  # inputs of each node or lane: [(from, input index, span of the wire)]
    lanes = {}
    for b in group:
        for a, k in preds[b]:
            if a not in layer:
                continue
            span = layer[b] - layer[a]
            if span <= 1:
                vp[b].append((a, k, 1))
                continue
            prev = a
            for step in range(1, span):
                lid = ('lane', a, b, step)
                layer[lid] = layer[a] + step
                lanes[lid] = (a, b)
                vp[lid] = [(prev, 0, span)]
                prev = lid
            vp[b].append((prev, k, span))
    vs = {i: [] for i in vp}
    for i, ps in vp.items():
        for p, k, span in ps:
            vs[p].append((i, k, span))

    cols = [[] for _ in range(max(layer.values()) + 1)]
    for i in group:  # group is in reading order, the starting order in each column
        cols[layer[i]].append(i)
    for lid in lanes:
        cols[layer[lid]].append(lid)

    def rank():
        return {i: (k + 0.5) / len(col) for col in cols for k, i in enumerate(col)}

    def by_preds(r, i):
        return sum(r[p] for p, _, _ in vp[i]) / len(vp[i]) if vp[i] else r[i]

    def by_succs(r, i):
        # What feeds a later input sorts a little lower
        return sum(r[s] + 0.002 * k for s, k, _ in vs[i]) / len(vs[i]) if vs[i] else r[i]

    def crossings():
        pos = {i: k for col in cols for k, i in enumerate(col)}
        n = 0
        for c in range(1, len(cols)):
            es = [(pos[p], pos[i], k) for i in cols[c] for p, k, _ in vp[i] if layer[p] == c - 1]
            for x in range(len(es)):
                for y in range(x + 1, len(es)):
                    a, b = es[x], es[y]
                    if a[1] == b[1]:
                        n += (a[0] - b[0]) * (a[2] - b[2]) < 0
                    else:
                        n += (a[0] - b[0]) * (a[1] - b[1]) < 0
        return n

    # Barycentre sweeps, keeping the order with the fewest crossing wires
    best = (crossings(), [list(c) for c in cols])
    for _ in range(4):
        for k in range(1, len(cols)):
            r = rank()
            cols[k].sort(key=lambda i: (by_preds(r, i), by_succs(r, i)))
        n = crossings()
        if n < best[0]:
            best = (n, [list(c) for c in cols])
        for k in range(len(cols) - 2, -1, -1):
            r = rank()
            cols[k].sort(key=lambda i: (by_succs(r, i), by_preds(r, i)))
        n = crossings()
        if n <= best[0]:
            best = (n, [list(c) for c in cols])
    cols = best[1]
    column = {i: c for c, col in enumerate(cols) for i in col}

    def height(i):
        return LANE if i in lanes else size[i][1]

    def out_off(i, to=None):
        """Where i's output to `to` (a node, or the first lane on the way to one) sits below its top."""
        if i in lanes:
            return LANE / 2
        return _out_offset(by_id[i], lanes[to][1] if to in lanes else to)

    def out_port(p, i):
        """The output of p that i takes: frames have one per target, nodes just one."""
        return out_off(p, i) if p not in lanes and isinstance(by_id[p].get('out_y'), dict) else None

    def in_off(i, k):
        return LANE / 2 if i in lanes else _in_offset(by_id[i], k, nin[i])

    def gap(a, b):
        return LANE_GAP if (a in lanes or b in lanes) else gap_y

    # 3. Each node lines up with one input, longest wire first (then input 0); each output
    # is lined up with once at most
    align, taken = {}, set()

    def weight(i, p):
        """How many wires the link from p to i stands for (more than one between annotations)."""
        target = lanes[i][1] if i in lanes else i
        source = lanes[p][0] if p in lanes else p
        return (by_id[target].get('weights') or {}).get(source, 1)

    wanted = sorted(((i, p, k, span) for i in vp for p, k, span in vp[i]),
                    key=lambda c: (-c[3], -weight(c[0], c[1]), c[2], column[c[0]]))
    for i, p, k, span in wanted:
        if i not in align and (p, out_port(p, i)) not in taken:
            align[i] = (p, k)
            taken.add((p, out_port(p, i)))

    # 4. Left to right: level with the aligned input, pushed down to clear the one above
    t_of = {}
    for col in cols:
        prev = None
        for i in col:
            fed = [align[i]] if i in align else [(p, k) for p, k, _ in vp[i] if p in t_of][:1]
            if fed and fed[0][0] in t_of:
                p, k = fed[0]
                t = t_of[p] - out_off(p, i) + in_off(i, k)
            else:
                t = 0.0 if prev is None else t_of[prev] - height(prev) - gap(prev, i)
            if prev is not None:
                t = min(t, t_of[prev] - height(prev) - gap(prev, i))
            t_of[i] = t
            prev = i

    # 5. Right to left: a node whose aligned successor ended up lower follows it down,
    # if its column has room below it
    followers = {}
    for i, (p, k) in align.items():
        # A frame lined up with by several follows the one that carries the most wires
        # (then the first claim: the longest wire)
        if p not in followers or weight(i, p) > weight(followers[p][0], p):
            followers[p] = (i, k)
    for _ in range(3):
        moved = False
        for c in range(len(cols) - 1, -1, -1):
            col = cols[c]
            for idx in range(len(col) - 1, -1, -1):
                i = col[idx]
                if i not in followers:
                    continue
                s, k = followers[i]
                want = t_of[s] - in_off(s, k) + out_off(i, s)
                if want >= t_of[i] - 0.5:
                    continue
                if idx + 1 < len(col):
                    below = col[idx + 1]
                    want = max(want, t_of[below] + gap(i, below) + height(i))
                if want < t_of[i] - 0.5:
                    t_of[i] = want
                    moved = True
        if not moved:
            break

    x, placed = 0.0, {}
    for col in cols:
        colw = max([0 if i in lanes else size[i][0] for i in col] + [0])
        for i in col:
            if i not in lanes:
                placed[i] = (x, colw, t_of[i])
        x += colw + gap_x
    top = max(t_of.values())
    bottom = min(t_of[i] - height(i) for i in t_of)
    return {i: (x, w, t - top) for i, (x, w, t) in placed.items()}, top - bottom


# Annotations ---------------------------------------------------------------------------------

def frame_header(title, body, width, title_h=FRAME_TITLE):
    """
    The height an annotation needs above what it frames: its title bar, and its body text
    wrapped to `width` (the body draws under the title, behind the operators).
    """
    per_line = max(int((width - 2 * FRAME_PAD) / FRAME_CHAR), 8)
    lines = sum(max(1, -(-len(line) // per_line)) for line in (body or '').strip().splitlines())
    return title_h + (lines * FRAME_LINE + 10 if lines else 0)


def frame_width(title, content_w):
    """Wide enough for what it frames, and for its title."""
    return max(content_w + 2 * FRAME_PAD, len(title or '') * 8 + 60)


def fit_frame(boxes, title='', body='', title_h=FRAME_TITLE):
    """
    An annotation's box around operator boxes [(x0, y0, x1, y1)], with room for its title
    and body above them: (x, y, w, h), lower-left corner and size.
    """
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    w = frame_width(title, x1 - x0)
    header = frame_header(title, body, w, title_h)
    return (int(x0 - FRAME_PAD), int(y0 - FRAME_PAD), int(w), int(y1 - y0 + header + 2 * FRAME_PAD))


def annotation_name(title):
    """The operator name td_build gives an annotation: annot_ and its title, so a re-run finds it."""
    slug = re.sub(r'[^a-z0-9]+', '_', str(title).lower()).strip('_')[:32].rstrip('_')
    return 'annot_' + (slug or 'note')


PACK_RATIO = 2.0    # frames wrap onto more rows rather than make a network wider than this times its height
PACK_TALL = 0.75    # ... or narrower than this
PACK_GAP = 40       # between frames, across and down
PACK_SPLITS = 12    # up to this many blocks, every way of splitting them into rows is tried
PACK_BACK = 0.25    # what a wire from one row back to the start of a later one costs, against empty space


def _clusters(ids, edges):
    """Wired groups among `ids`, by the wires between them: [[ids]], and the ids with no wire at all."""
    up = {i: i for i in ids}

    def find(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    wired = set()
    for e in edges:
        a, b = e[0], e[1]
        if a in up:
            wired.add(a)
        if b in up:
            wired.add(b)
        if a in up and b in up:
            up[find(a)] = find(b)
    groups = {}
    for i in ids:
        if i in wired:
            groups.setdefault(find(i), []).append(i)
    return list(groups.values()), [i for i in ids if i not in wired]


def _pack_order(blocks, links, key):
    """
    Blocks in the order their wires run, each chain kept together where it can be; blocks
    nothing links to or from go last.
    """
    preds = {b: {a for (a, c) in links if c == b} for b in blocks}
    linked = {a for a, _ in links} | {c for _, c in links}
    order, placed = [], set()
    while len(order) < len(blocks):
        left = [b for b in blocks if b not in placed]
        ready = [b for b in left if b in linked and preds[b] <= placed]
        if not ready:  # a loop: start it where the fewest links wait, then where it reads first
            loop = [b for b in left if b in linked]
            ready = [min(loop, key=lambda b: (len(preds[b] - placed), key(b)))] if loop else left
        last = order[-1] if order else None
        nxt = min(ready, key=lambda b: (0 if last in preds[b] else 1, key(b)))
        order.append(nxt)
        placed.add(nxt)
    return order


def _shape_cost(width, height, area, ratio=PACK_RATIO):
    """How far a layout is from compact and screen-shaped: its box over what it holds, plus
    a penalty past PACK_RATIO wide or PACK_TALL narrow."""
    c = width * height / max(area, 1)
    shape = width / max(height, 1)
    if shape > ratio:
        c += 3 * (shape - ratio)
    if shape < PACK_TALL:
        c += 3 * (PACK_TALL - shape)
    return c


def _pack_rows(order, size, links, gap=PACK_GAP, ratio=PACK_RATIO, wrap=False, grow=0):
    """
    The best split of `order` into rows: [[blocks]]. See _pack. With `wrap`, a block that
    takes a wire running back is `grow` wider, for the Select that would stand in for it.
    """
    n = len(order)
    area = sum(size[b][0] * size[b][1] for b in order) or 1
    index = {b: k for k, b in enumerate(order)}

    def cost(rows):
        row_of = {b: r for r, row in enumerate(rows) for b in row}
        c, wider = 0, set()
        for (a, b), count in links.items():
            if row_of[b] != row_of[a] or index[b] < index[a]:  # across rows, or back along one
                if not wrap and row_of[b] != row_of[a]:
                    return float('inf')
                if wrap:
                    c += PACK_BACK * count
                    wider.add(b)
        width, height = 0, 0
        for r, row in enumerate(rows):
            width = max(width, sum(size[b][0] + (grow if b in wider else 0) for b in row) + gap * (len(row) - 1))
            height += max(size[b][1] for b in row) + (gap if r else 0)
        return c + _shape_cost(width, height, area, ratio) + 0.01 * len(rows)

    def split(cuts):
        rows, start = [], 0
        for k in sorted(cuts) + [n]:
            rows.append(order[start:k])
            start = k
        return rows

    if n <= PACK_SPLITS:
        options = (split([k + 1 for k in range(n - 1) if mask >> k & 1]) for mask in range(1 << max(n - 1, 0)))
    else:  # fill rows to each width a prefix of the order takes
        options = []
        for limit in sorted({sum(size[b][0] + gap for b in order[:k]) for k in range(1, n + 1)}):
            rows, x = [[]], 0
            for b in order:
                if rows[-1] and x + size[b][0] > limit:
                    rows.append([])
                    x = 0
                rows[-1].append(b)
                x += size[b][0] + gap
            options.append(rows)
    return min(options, key=cost)


def _pack(level, edges, frame_ids, gap_x, gap_y, row_width=None, gap=PACK_GAP, mode='groups', refs=()):
    """
    Frames, and wired groups of the operators outside them, placed like text: left to right
    in the order their wires run, in rows from the top. The rows are chosen to leave the least
    empty space while keeping the whole no wider than PACK_RATIO times its height.

    A wire from one row to a later one runs back across both, so rows only break where no
    wire crosses, except in mode 'wrap', where each such wire (and each running back along a
    row) just counts against the split. Mode 'groups' keeps whatever is wired together in one
    block laid out as layout() does, so frames side by side in the wires can stack; 'frames'
    and 'wrap' place each frame on its own. Frames placed on their own line up at the top of
    their row and stretch to its height. Operators with no wires go in rows underneath.

    Returns ({id: (x, y)}, lower-left corners with the top-left corner at (0, 0), docks
    included; {frame id: (w, h)}, stretched; {level id: (row, place in the order)};
    (width, height)). `refs` are (from, to) pairs that only set the order, such as a Select
    naming its source.
    """
    by_id = {n['id']: n for n in level}
    frames = set(frame_ids)
    wrap = mode == 'wrap'
    if mode != 'groups':  # each frame on its own, and wired groups of the operators outside frames
        groups, unwired = _clusters([n['id'] for n in level if n['id'] not in frames], edges)
        alone = list(frame_ids)
    else:  # whatever is wired together stays together, laid out as layout() does
        groups, unwired = _clusters([n['id'] for n in level], edges)
        groups = [g for g in groups if not (len(g) == 1 and g[0] in frames)]
        alone = [f for f in frame_ids if not any(f in g for g in groups)]
        unwired = [i for i in unwired if i not in frames]
    size, rel, block_of, key = {}, {}, {}, {}
    for f in alone:
        size[f] = (by_id[f]['w'], by_id[f]['h'])
        rel[f] = {}
        block_of[f] = f
        key[f] = _reading_order(by_id[f])
    for g in groups:
        bid = ('group', g[0])
        mine = set(g)
        pos = layout([by_id[i] for i in g], [e for e in edges if e[0] in mine and e[1] in mine], (0, 0), gap_x, gap_y)
        boxes = []
        for i in g:
            x, y = pos[i]
            boxes.append((x, y, x + by_id[i]['w'], y + by_id[i]['h']))
            for d in by_id[i].get('docked') or []:
                dx, dy = pos[d['id']]
                boxes.append((dx, dy, dx + d['w'], dy + d['h']))
        x0, x1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
        y0, y1 = min(b[1] for b in boxes), max(b[3] for b in boxes)
        size[bid] = (x1 - x0, y1 - y0)
        rel[bid] = {i: (x - x0, y - y1) for i, (x, y) in pos.items()}
        for i in g:
            block_of[i] = bid
        key[bid] = min(_reading_order(by_id[i]) for i in g)
    links = {}
    for e in edges:
        a, b = block_of.get(e[0]), block_of.get(e[1])
        if a is not None and b is not None and a != b:
            links[(a, b)] = links.get((a, b), 0) + 1
    blocks = list(size)
    follow = set(links)
    for a, b in refs:
        a, b = block_of.get(a), block_of.get(b)
        if a is not None and b is not None and a != b:
            follow.add((a, b))
    order = _pack_order(blocks, follow, key.get)
    # A Select takes a column in the frame it goes in: about an operator and the gap after it
    rows = _pack_rows(order, size, links, gap, wrap=wrap, grow=130 + gap_x) if order else []
    index = {b: k for k, b in enumerate(order)}
    where = {i: (r, index[b]) for r, row in enumerate(rows) for b in row for i in ([b] if b in by_id else rel[b])}

    out, grown, top, width = {}, {}, 0, 0
    for row in rows:
        row_h = max(size[b][1] for b in row)
        x = 0
        for b in row:
            w, h = size[b]
            if b in rel and b not in by_id:  # a group of operators outside frames, from the row's top
                for i, (dx, dy) in rel[b].items():
                    out[i] = (x + dx, top + dy)
            else:
                out[b] = (x, top - row_h)
                grown[b] = (w, row_h)
            x += w + gap
        width = max(width, x - gap)
        top -= row_h + gap
    if unwired:
        limit = row_width or max(width, 1200)
        x, row_h = 0, 0
        for i in unwired:
            w, h = _block(by_id[i])
            if x > 0 and x + w > limit:
                top -= row_h + gap_y
                x, row_h = 0, 0
            host, docks = _boxes(by_id[i], (w, h), (x, w, top), 'left', 'right')
            out[i] = (host[0], host[1])
            for d, box in zip(by_id[i].get('docked') or [], docks):
                out[d['id']] = (box[0], box[1])
            x += w + gap_x
            width = max(width, x - gap_x)
            row_h = max(row_h, h)
        top -= row_h + gap
    return ({i: (int(round(x)), int(round(y))) for i, (x, y) in out.items()}, grown, where,
            (width, -(top + gap)))


def layout_framed(nodes, edges, frames, origin=(0, 0), gap_x=LAYOUT_GAP_X, gap_y=LAYOUT_GAP_Y, row_width=None,
                  pack=False, info=None, refs=()):
    """
    layout() with annotations. Each frame's members are laid out together inside it, under
    its title and body text; the frame then takes part in the layout around it as one block.
    Frames can hold frames. A wire between a frame's members and the outside keeps a lane
    through the frame, so it doesn't cross the members on its way.

    With `pack`, the frames at the top are placed in rows like text (see _pack): True takes
    whichever of modes 'groups' and 'frames' scores better (layout_cost); a mode name uses
    that one, and 'wrap' lets wires run from one row to the next. `info`, a dict, then gets
    'run_back': the edges that run from one row to another or back along a row. `refs` are
    (from, to) pairs of nodes that only set the order frames read in, such as a Select
    naming its source.

    `frames` is [{'id', 'members': [node or frame ids], 'title', 'body', 'title_h', 'x', 'y',
    'w', 'h'}], x to h its current box (for the reading order, and the size of a frame with
    no members, which stays as it is). Returns ({id: (x, y)} for nodes, docks and frames,
    {frame id: (x, y, w, h)}).
    """
    if pack is True:
        tries = []
        for mode in ('groups', 'frames'):
            found = {}
            got = layout_framed(nodes, edges, frames, origin, gap_x, gap_y, row_width, mode, found, refs)
            tries.append((layout_cost(nodes, edges, frames, *got), len(tries), got, found))
        _, _, got, found = min(tries)
        if info is not None:
            info.update(found)
        return got
    by_id = {n['id']: n for n in nodes}
    fr = {f['id']: f for f in frames}
    parent = {}
    for f in frames:
        for m in f['members']:
            if m in parent or m == f['id'] or (m not in by_id and m not in fr):
                continue
            up = f['id']  # a frame can't end up inside itself
            while up is not None and up != m:
                up = parent.get(up)
            if up is None:
                parent[m] = f['id']

    def under(x, c):
        """The direct child of container c (None: the whole network) that holds x, or None."""
        while x is not None:
            p = parent.get(x)
            if p == c:
                return x
            x = p
        return None

    def depth(f):
        d, up = 0, parent.get(f)
        while up is not None:
            d, up = d + 1, parent.get(up)
        return d

    kids = {c: [] for c in [None] + list(fr)}
    for x in list(by_id) + list(fr):
        kids[parent.get(x)].append(x)

    # size: frame -> (w, h); rel: container -> {id: lower-left corner from its top-left};
    # ports: frame -> {'in': {outside source: offset below its top}, 'out': {outside target: offset}}
    size, rel, ports = {}, {}, {}
    for c in sorted(fr, key=depth, reverse=True) + [None]:
        if c is not None and not kids[c]:
            size[c] = (fr[c]['w'], fr[c]['h'])
            rel[c] = {}
            ports[c] = {'in': {}, 'out': {}}
            continue
        level = []
        for x in kids[c]:
            if x in by_id:
                level.append(by_id[x])
            else:
                f = fr[x]
                level.append({'id': x, 'w': size[x][0], 'h': size[x][1], 'x': f.get('x', 0), 'y': f.get('y', 0),
                              'in_y': list(ports[x]['in'].values()), 'out_y': {}})
                for b, off in ports[x]['out'].items():
                    # Keyed by what the wire goes to at this level: a node, a frame, or the way out of c
                    target = under(b, c)
                    level[-1]['out_y'].setdefault(target if target is not None else ('to', b), off)

        def port(B, a, k):
            """The input a wire from a takes on B: its own index on a node, its port on a frame."""
            if B in by_id:
                return k
            return list(ports[B]['in']).index(a) if a in ports[B]['in'] else None

        phantoms, level_edges = {}, []
        for e in edges:
            a, b = e[0], e[1]
            k = e[2] if len(e) > 2 else None
            A, B = under(a, c), under(b, c)
            if A is not None and B is not None:
                if A != B:
                    level_edges.append((A, B, port(B, a, k)))
            elif c is not None and B is not None and a in by_id:
                pid = ('from', a)
                phantoms.setdefault(pid, {'id': pid, 'w': 0, 'h': LANE, 'x': 0, 'y': 0, 'pin': 'left'})
                level_edges.append((pid, B, port(B, a, k)))
            elif c is not None and A is not None and b in by_id:
                pid = ('to', b)
                phantoms.setdefault(pid, {'id': pid, 'w': 0, 'h': LANE, 'x': 0, 'y': 0, 'pin': 'right'})
                level_edges.append((A, pid, 0))
        # A frame lines up first with whatever sends it the most wires
        weights = {}
        for e in edges:
            A, B = under(e[0], c), under(e[1], c)
            if A is not None and B is not None and A != B:
                weights.setdefault(B, {})
                weights[B][A] = weights[B].get(A, 0) + 1
        level = [dict(n, weights=weights[n['id']]) if n['id'] in weights else n for n in level]
        tops = [x for x in kids[c] if x in fr]
        if c is None and pack and tops:
            level_refs = [(under(a, None), under(b, None)) for a, b in refs]
            level_refs = [(a, b) for a, b in level_refs if a is not None and b is not None]
            pos, grown, where, _ = _pack(level, level_edges, tops, gap_x, gap_y, row_width, mode=pack,
                                         refs=level_refs)
            size.update(grown)
            if info is not None:
                # Wires from one row to another, or back along a row against the order
                spot = lambda x: where.get(under(x, None))
                info['run_back'] = [e for e in edges if spot(e[0]) and spot(e[1]) and (
                    spot(e[0])[0] != spot(e[1])[0] or spot(e[1])[1] < spot(e[0])[1])]
        else:
            pos = layout(level + list(phantoms.values()), level_edges, (0, 0), gap_x, gap_y,
                         row_width if c is None else None)
        boxes = {}
        for n in level:
            x, y = pos[n['id']]
            w, h = size[n['id']] if n['id'] in fr else (n['w'], n['h'])
            boxes[n['id']] = (x, y, x + w, y + h)
            for d in n.get('docked') or []:
                dx, dy = pos[d['id']]
                boxes[d['id']] = (dx, dy, dx + d['w'], dy + d['h'])
        if c is None:
            rel[c] = {i: (b[0], b[1]) for i, b in boxes.items()}
            continue
        f = fr[c]
        x0, y0 = min(b[0] for b in boxes.values()), min(b[1] for b in boxes.values())
        x1, y1 = max(b[2] for b in boxes.values()), max(b[3] for b in boxes.values())
        w = frame_width(f.get('title'), x1 - x0)
        header = frame_header(f.get('title'), f.get('body'), w, f.get('title_h') or FRAME_TITLE)
        size[c] = (int(w), int(y1 - y0 + header + 2 * FRAME_PAD))
        # Relative to the frame's top-left corner, content starting under the header
        rel[c] = {i: (b[0] - x0 + FRAME_PAD, b[1] - y1 - header - FRAME_PAD) for i, b in boxes.items()}
        # Where wires to and from outside cross the frame's edges, top to bottom
        top = y1 + header + FRAME_PAD
        crossing = sorted(((top - pos[pid][1] - LANE / 2, pid) for pid in phantoms), key=lambda t: t[0])
        ports[c] = {'in': {pid[1]: off for off, pid in crossing if pid[0] == 'from'},
                    'out': {pid[1]: off for off, pid in crossing if pid[0] == 'to'}}

    out, frame_boxes = {}, {}

    def place(c, left, top):
        for i, (dx, dy) in rel[c].items():
            out[i] = (int(round(left + dx)), int(round(top + dy)))
            if i in fr:
                w, h = size[i]
                frame_boxes[i] = (out[i][0], out[i][1], w, h)
                place(i, out[i][0], out[i][1] + h)

    place(None, origin[0], origin[1])
    return out, frame_boxes


def layout_cost(nodes, edges, frames, pos, framed):
    """
    How good a layout_framed() result is, lower better: its box over the area of what it
    holds, a penalty past PACK_RATIO wide or PACK_TALL narrow, and PACK_BACK for each wire
    that runs over an operator or over a frame's title and body.
    """
    by_id = {n['id']: n for n in nodes}
    preds, _, nin = _edges_and_inputs(by_id, edges)
    boxes, area = {}, 0
    for n in nodes:
        x, y = pos[n['id']]
        boxes[n['id']] = (x, y, x + n['w'], y + n['h'])
        area += n['w'] * n['h']
        for d in n.get('docked') or []:
            dx, dy = pos[d['id']]
            boxes[d['id']] = (dx, dy, dx + d['w'], dy + d['h'])
            area += d['w'] * d['h']
    fr = {f['id']: f for f in frames}
    heads = []
    for f, (x, y, w, h) in framed.items():
        head = frame_header(fr[f].get('title'), fr[f].get('body'), w, fr[f].get('title_h') or FRAME_TITLE)
        heads.append((x, y + h - head, x + w, y + h))
    every = list(boxes.values()) + [(x, y, x + w, y + h) for x, y, w, h in framed.values()]
    if not every:
        return 0
    width = max(b[2] for b in every) - min(b[0] for b in every)
    height = max(b[3] for b in every) - min(b[1] for b in every)
    hits = 0
    for b in by_id:
        for a, k in preds[b]:
            pts = wire_points(boxes[a], boxes[b], k, nin[b])
            hits += sum(1 for o, box in boxes.items() if o not in (a, b) and wire_crosses(pts, box))
            hits += sum(1 for box in heads if wire_crosses(pts, box))
    return _shape_cost(width, height, area) + PACK_BACK * hits


def plan_selects(nodes, edges, frames, refs=(), can_select=None, size=(130, 90)):
    """
    For td_arrange's selects: the wires a Select should stand in for, so frames can wrap into
    rows with no wire running back. A Select goes in the frame of what the wire feeds, one per
    source and frame. Only worth it when the result scores better (layout_cost, each Select
    counting PACK_BACK) than the layout without any. `can_select(source id)` says whether a
    source's family has a Select. Returns {'wires': [(from, to, input)], 'selects': count,
    'size': (w, h) of the layout with them}, with no wires when it isn't worth it.
    """
    nothing = {'wires': [], 'selects': 0, 'size': None}
    if not frames:
        return nothing
    plain = layout_framed(nodes, edges, frames, pack=True, refs=refs)
    info = {}
    layout_framed(nodes, edges, frames, pack='wrap', info=info, refs=refs)
    wires = [e for e in info.get('run_back', []) if can_select is None or can_select(e[0])]
    if not wires:
        return nothing
    owner = {}
    for f in frames:
        for m in f['members']:
            owner.setdefault(m, f['id'])
    nodes2, frames2 = [dict(n) for n in nodes], [dict(f, members=list(f['members'])) for f in frames]
    by_frame = {f['id']: f for f in frames2}
    gone = set((e[0], e[1], e[2] if len(e) > 2 else None) for e in wires)
    edges2 = [e for e in edges if (e[0], e[1], e[2] if len(e) > 2 else None) not in gone]
    refs2, stand = list(refs), {}
    for e in wires:
        a, b = e[0], e[1]
        key = (a, owner.get(b))
        if key not in stand:
            stand[key] = ('select', a, owner.get(b))
            near = next((n for n in nodes if n['id'] == b), {'x': 0, 'y': 0})
            nodes2.append({'id': stand[key], 'x': near['x'] - 1, 'y': near['y'], 'w': size[0], 'h': size[1],
                           'nin': 1, 'docked': []})
            if owner.get(b) in by_frame:
                by_frame[owner[b]]['members'].append(stand[key])
            refs2.append((a, stand[key]))
        edges2.append((stand[key], b, e[2] if len(e) > 2 else None))
    wrapped = layout_framed(nodes2, edges2, frames2, pack=True, refs=refs2)
    if layout_cost(nodes2, edges2, frames2, *wrapped) + PACK_BACK * len(stand) >= layout_cost(nodes, edges, frames, *plain):
        return nothing
    every = [(x, y, x + w, y + h) for x, y, w, h in wrapped[1].values()]
    for n in nodes2:
        x, y = wrapped[0][n['id']]
        every.append((x, y, x + n['w'], y + n['h']))
    return {'wires': wires, 'selects': len(stand),
            'size': (max(b[2] for b in every) - min(b[0] for b in every), max(b[3] for b in every) - min(b[1] for b in every))}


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


def glide_fraction(elapsed, seconds):
    """
    How far through a glide of `seconds` it is after `elapsed` seconds, from 0 to 1.

    By the clock, not by counting frames: a heavy scene that drops TouchDesigner to 15 fps
    would otherwise stretch a half-second glide to two seconds.
    """
    try:
        seconds = float(seconds)
        return 1.0 if seconds <= 0 else max(0.0, min(1.0, float(elapsed) / seconds))
    except (TypeError, ValueError):
        return 1.0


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
