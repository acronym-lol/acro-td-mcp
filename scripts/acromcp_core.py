"""
Pure logic for AcroMCP: no TouchDesigner names, standard library only.

AcroMCP.py keeps the TD glue and imports this module, so everything here can be
unit tested with a plain Python (test/py/). Inside TD the module is a Text DAT
named `acromcp_core` in /AcroMCP, synced to this file, and imported by name.

Operators are duck-typed: anything with nodeX, nodeY, nodeWidth, nodeHeight
(and `docked`, `name`, `path` where used) works, so tests pass simple fakes.
"""

import hmac
import ipaddress
import json
import os
import socket
import tempfile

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
