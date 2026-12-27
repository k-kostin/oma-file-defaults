#!/usr/bin/env python3
"""Native Omarchy menu extension. No package installs or privileged operations."""
import argparse
import errno
import configparser
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import selectors
import time
import shutil
import stat
import subprocess
import sys
import hashlib
import hmac

ID = "kdk.file-defaults"
PREFIX = "setup.default.kdk-file-manager"
START = "// BEGIN kdk.file-defaults (managed)"
END = "// END kdk.file-defaults (managed)"
BSTART = "-- BEGIN kdk.file-defaults (managed)"
BEND = "-- END kdk.file-defaults (managed)"
MIME = "inode/directory"
BUS = "org.freedesktop.FileManager1"
PICKER = "org.freedesktop.impl.portal.FileChooser"
MANAGERS = {
    "folio": ("Folio", "folio", "folio.desktop", "folio",
              ["org.omarchy.folio.FileManager1.service", "org.freedesktop.FileManager1.service"]),
    # `flea --default` writes the canonical service itself, so both names are candidates.
    "flea": ("Flea", "flea", "com.thisisgm.flea.desktop", "flea",
             ["com.thisisgm.flea.FileManager1.service", BUS + ".service"]),
    "strata": ("Strata", "strata", "io.github.lgse.Strata.desktop", "strata", ["io.github.lgse.Strata.FileManager1.service"]),
    "nautilus": ("Nautilus", "nautilus", "org.gnome.Nautilus.desktop", "gtk", ["org.freedesktop.FileManager1.service", "org.gnome.Nautilus.FileManager1.service"]),
}
HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
STATE = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / ID
ROOTS = [DATA] + [Path(x) for x in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if x]
MENU = CONFIG / "omarchy/extensions/omarchy-menu.jsonc"
SHELL = CONFIG / "omarchy/shell.json"
BINDINGS = CONFIG / "hypr/bindings.lua"
PORTAL = CONFIG / "xdg-desktop-portal/hyprland-portals.conf"
MIMEFILE = CONFIG / "mimeapps.list"
DBUSDIR = DATA / "dbus-1/services"
SERVICE = DBUSDIR / (BUS + ".service")
SCRIPT = Path(__file__).resolve()

def fail(msg):
    raise RuntimeError(msg)

LIMIT = 2_000_000

def parent(path, create=False):
    if not path.is_absolute() or ".." in path.parts:
        fail("Invalid path")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:-1]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o700, dir_fd=fd)
                os.fsync(fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise

def read_at(fd, name):
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            fail("Unsupported file")
        data = stream.read(LIMIT+1)
        if len(data) > LIMIT:
            fail("File too large")
        return data.decode()

def settings():
    return (BINDINGS, MIMEFILE, PORTAL)

def follow(path):
    # Only the three user settings can be links. Neither D-Bus activation
    # nor the menu, backups, key or journal may redirect reads or writes.
    path = Path(path)
    if path not in settings():
        return path
    try:
        fd = parent(path)
    except FileNotFoundError:
        return path
    try:
        try:
            raw = os.readlink(path.name, dir_fd=fd)
        except OSError as error:
            if error.errno in (errno.EINVAL, errno.ENOENT):
                return path
            raise
    finally:
        os.close(fd)
    # Check components before collapsing '..' so even a detour via a
    # linked directory cannot change the path's meaning.
    target = path.parent / raw
    cursor = Path("/")
    for part in target.parts[1:]:
        cursor = cursor.parent if part == ".." else cursor/part
        if cursor.is_symlink():
            fail("Unsupported link target")
    target = cursor
    if (not target.is_relative_to(HOME) or target in (*settings(), MENU, SHELL) or
            any(target.is_relative_to(root) for root in (STATE, DBUSDIR, SCRIPT.parent))):
        fail("Unsupported link target")
    try:
        actual = path.resolve(strict=True)
    except FileNotFoundError:
        if path == BINDINGS: fail("Expected Omarchy Lua bindings; no bindings.lua")
        fail("Broken configuration link")
    if actual != target:
        fail("Unsupported link target")
    return target

def link_targets():
    targets = {}
    for path in settings():
        target = follow(path)
        if target != path:
            if target in map(Path, targets.values()):
                fail("Duplicate link target")
            targets[str(path)] = str(target)
    return targets

def check_links(targets):
    if link_targets() != targets:
        fail("Configuration link changed")

def read(path):
    try:
        path = follow(path)
        fd = parent(path)
    except FileNotFoundError:
        return None
    try:
        return read_at(fd, path.name)
    finally:
        os.close(fd)

def permissions(path):
    try:
        path = follow(path)
        fd = parent(path)
    except FileNotFoundError:
        return None
    try:
        try:
            handle = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            return None
        try:
            info = os.fstat(handle)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                fail("Unsafe target")
            if info.st_mode & 0o7000 or os.listxattr(handle):
                fail("Unsupported file attributes")
            return stat.S_IMODE(info.st_mode)
        finally:
            os.close(handle)
    finally:
        os.close(fd)

def modes(files):
    return {path:permissions(Path(path)) for path in files}

def write(path, content, expected=..., mode=None, *, targets=None):
    target = follow(path)
    if targets is not None and str(target) != targets.get(str(path), str(path)):
        fail("Configuration link changed")
    fd = parent(target, target == path)
    temp = None
    try:
        old = read_at(fd, target.name)
        if target != path and (old is None or content is None):
            fail("Broken configuration link")
        if expected is not ... and old != expected:
            fail("Concurrent edit")
        if old == content:
            return
        if old is not None:
            info = os.stat(target.name, dir_fd=fd, follow_symlinks=False)
            if info.st_uid != os.getuid() or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                fail("Unsafe target")
        if content is not None:
            data = content.encode()
            if len(data) > LIMIT:
                fail("Configuration too large")
            name = ".file-defaults-" + os.urandom(16).hex()
            handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            temp = name
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
                stream.flush()
                if mode is not None or old is not None:
                    os.fchmod(handle, mode if mode is not None else stat.S_IMODE(info.st_mode))
                os.fsync(handle)
        if follow(path) != target or read_at(fd, target.name) != old:
            fail("Concurrent edit")
        if content is None:
            os.unlink(target.name, dir_fd=fd)
        elif old is None:
            os.link(temp, target.name, src_dir_fd=fd, dst_dir_fd=fd)
            os.unlink(temp, dir_fd=fd)
            temp = None
        else:
            os.replace(temp, target.name, src_dir_fd=fd, dst_dir_fd=fd)
            temp = None
        os.fsync(fd)
    finally:
        if temp:
            os.unlink(temp, dir_fd=fd)
        os.close(fd)

def parse_jsonc(raw):
    # Same grammar as Omarchy MenuModel: whole-line comments and trailing commas.
    raw = re.sub(r"(?m)^\s*//[^\n]*", "", raw)
    raw = re.sub(r'"(?:\\.|[^"\\])*"|,\s*(?=[}\]])', lambda m: "" if m.group()[0] == "," else m.group(), raw)
    result = json.loads(raw)
    if not isinstance(result, dict): fail("Expected a JSON object")
    return result

def remove_block(raw, start, end):
    if start not in raw and end not in raw: return raw
    pattern = r"(?m)^" + re.escape(start) + r"\n[\s\S]*?^" + re.escape(end) + r"\n"
    if raw.count(start) != 1 or raw.count(end) != 1 or len(re.findall(pattern, raw)) != 1:
        fail("Malformed managed block; not changing it")
    if start == START:
        pattern = r"\n" + pattern.removeprefix("(?m)")
        return re.sub(pattern, "", raw, count=1, flags=re.MULTILINE)
    return re.sub(pattern, "", raw, count=1)

def enabled():
    try:
        config = json.loads(read(SHELL) or "{}")
        return ID not in config.get("disabledPlugins", []) and any(
            x == ID or (isinstance(x, dict) and x.get("id") == ID)
            for x in config.get("plugins", []))
    except (OSError, ValueError, RuntimeError):
        return False

PROBE_ERRORS = (ValueError, RuntimeError, OSError, configparser.Error, IndexError, KeyError)

def desktop_path(key):
    for root in ROOTS:
        path = root / "applications" / MANAGERS[key][2]
        if read(path) is not None:
            return path
    return None

def launcher(key):
    path = desktop_path(key)
    if not path:
        return None
    section = ini(read(path))["Desktop Entry"]
    if (section.get("Hidden", "false").lower() == "true" or
            section.get("Type") != "Application" or
            MIME not in section.get("MimeType", "").split(";")):
        return None
    exe = shlex.split(section.get("Exec", ""))[0]
    if Path(exe).name != MANAGERS[key][1] or ("/" in exe and not exe.startswith("/")):
        return None
    resolved = shutil.which(exe)
    return Path(resolved) if resolved and os.path.isabs(resolved) else None

def installed(key):
    try:
        return bool(launcher(key))
    except PROBE_ERRORS:
        return False

def detected(key):
    if shutil.which(MANAGERS[key][1]):
        return True
    try:
        return desktop_path(key) is not None
    except PROBE_ERRORS:
        return True

def available(key):
    try:
        return bool(installed(key) and activation(key))
    except PROBE_ERRORS:
        return False

def same_install(key, exe, app):
    # Compare resolved identities, but keep the installer's stable "current" in Exec.
    if not app or not exe.startswith("/") or not shutil.which(exe):
        return False
    actual = Path(exe).resolve()
    app = app.resolve()
    if key != "flea":
        binary = MANAGERS[key][1]
        candidates = [HOME/".local/bin"/binary, Path("/usr/bin")/binary,
                      Path("/usr/local/bin")/binary]
        on_path = shutil.which(binary)
        if on_path: candidates.append(Path(on_path))
        return actual == app and any(actual == p.resolve() for p in candidates)
    if actual.parts[-3:] != ("lib","flea","flea-filemanager1"):
        return False
    base = actual.parents[2]
    if app != base/"bin/flea":
        return False
    if base in (Path("/usr"), Path("/usr/local")):
        return Path(exe) == actual
    for root in ROOTS:
        if base.parent != root.resolve()/"flea/versions":
            continue
        if Path(exe) in (actual, root/"flea/current/lib/flea/flea-filemanager1"):
            return True
    return False

def doctor():
    lines = ["File Defaults 0.1.4"]
    for key, (label, exe, desktop, _, _) in MANAGERS.items():
        if not detected(key):
            lines.append(label + ": not detected")
            continue
        try:
            app = launcher(key)
            copies = {p.resolve() for p in (Path(d)/exe for d in os.get_exec_path() if d)
                      if p.is_absolute() and p.is_file() and os.access(p, os.X_OK)}
            if app: copies.add(app.resolve())
            duplicates = len(copies)>1 or sum((r/"applications"/desktop).is_file() for r in ROOTS)>1
            origin = "system" if app and app.resolve().is_relative_to("/usr") else "local"
            if app and key == "flea" and any(
                    app.resolve().is_relative_to(r.resolve()/"flea/versions") for r in ROOTS):
                origin = "standalone"
            source = origin if app else "missing or unsupported launcher/desktop"
            if duplicates: source += " (multiple installs or desktop entries)"
            service = "OK" if available(key) else "missing or mismatched"
            chooser = portal_backend(key).split(";")[0] if app else "unknown"
            lines.append(f"{label}: {source} | FileManager1: {service} | chooser: {chooser}")
        except PROBE_ERRORS:
            lines.append(label + ": invalid installation or configuration")
    try:
        links = link_targets()
        for path in settings():
            if str(path) in links:
                permissions(path)
                lines.append(path.name + ": linked file")
    except PROBE_ERRORS:
        lines.append("Check settings: broken, unsafe or unsupported link.")
    return "\n".join(lines)

def query():
    with subprocess.Popen(["xdg-mime","query","default",MIME], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 5
            result = bytearray()
            try:
                while len(result) < 512:
                    if not selector.select(max(0, deadline-time.monotonic())):
                        fail("MIME query timed out")
                    chunk = os.read(proc.stdout.fileno(), 512-len(result))
                    if not chunk: break
                    result.extend(chunk)
                if len(result) == 512 or proc.wait(timeout=1):
                    fail("Cannot verify MIME")
                return result.decode().strip()
            finally:
                if proc.poll() is None: proc.kill()

def command(*args):
    return shlex.join(["/usr/bin/python3", "-I", str(SCRIPT), *args])

def entries():
    ru = (read(CONFIG/"omarchy/language") or "").strip().startswith("ru")
    title = "Файловый менеджер" if ru else "File Manager"
    items = {PREFIX: {"icon": "", "label": title, "title": title,
                      "when": command("enabled")}}
    for key, (label, _, desktop, _, _) in MANAGERS.items():
        items[PREFIX+"."+key] = {
            "icon": "", "label": label,
            "when": command("available", key),
            "checked": command("current", key),
            "action": command("select", key)}
        items[PREFIX+".partial-"+key] = {
            "label": label+" ⚠", "when": command("partial", key),
            "action": command("diagnostics", key)}
    items[PREFIX+".empty"] = {
        "label": "Нет менеджеров" if ru else "No managers found",
        "when": command("empty"), "action": command("diagnostics")}
    items[PREFIX+".doctor"] = {
        "label": "Диагностика" if ru else "Diagnostics", "action": command("diagnostics")}
    items[PREFIX+".restore"] = {"icon": "", "label": "Вернуть прежние настройки" if ru else "Restore previous setup",
                                "when": command("can-restore"), "action": command("restore")}
    items[PREFIX+".adopt"] = {
        "label": "Принять текущие настройки" if ru else "Use current settings",
        "when": command("can-adopt"), "action": command("adopt")}
    items[PREFIX+".remove"] = {
        "label": "Убрать пункт меню" if ru else "Remove menu item",
        "action": command("unregister")}
    return items

def owned_menu(raw):
    base = remove_block(raw, START, END)
    if base == raw: return True
    block = raw[len(base.split("{",1)[0])+1:]
    body = block.split(END,1)[0].split(START,1)[-1].strip().rstrip(",")
    content = json.loads("{"+body+"}")
    current = entries()
    if PREFIX+".doctor" not in content:
        for key in MANAGERS:
            del current[PREFIX+".partial-"+key]
        del current[PREFIX+".empty"], current[PREFIX+".doctor"]
    if PREFIX+".remove" not in content and PREFIX+".adopt" not in content:
        # Exact pre-0.1.1 layout, with the original helper path.
        del current[PREFIX+".remove"], current[PREFIX+".adopt"]
    for item in (PREFIX, PREFIX+".restore", PREFIX+".adopt", PREFIX+".remove", PREFIX+".doctor", PREFIX+".empty"):
        if item not in current: continue
        for field in ("title","label"):
            if field in current[item] and item in content:
                current[item][field] = content[item].get(field)
    return current == content

def native_menu():
    stock = Path("/usr/share/omarchy/default/omarchy/omarchy-menu.jsonc")
    return any(k.startswith("setup.default.") and re.search(r"file[-_. ]?manager|\.files$", k, re.I)
               for k in parse_jsonc(read(stock)))

def register():
    if not enabled(): fail("Plugin disabled")
    original = read(MENU)
    raw = original or "{\n}\n"
    parse_jsonc(raw)
    base = remove_block(raw, START, END)
    if base != raw and not owned_menu(raw):
        fail("Edited menu block")
    remaining = parse_jsonc(base)
    if any(k.startswith(PREFIX) for k in remaining): fail("Conflicting custom menu entry; refusing to overwrite")
    if any(k.startswith("setup.default.") and re.search(r"file[-_. ]?manager|\.files$", k, re.I) for k in remaining):
        fail("Another File Manager Defaults extension exists")
    # Future native menu: stop rather than add duplicate item.
    omarchy = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))
    stock = omarchy / "default/omarchy/omarchy-menu.jsonc"
    if read(stock) is not None:
        source = parse_jsonc(read(stock))
        if any(k.startswith("setup.default.") and re.search(r"file[-_. ]?manager|\.files$", k, re.I) for k in source):
            if original is not None: write(MENU, base, original)
            return
    opening = next(m.start() for m in re.finditer(r"(?m)^[ \t]*\{", base))
    opening = base.index("{", opening) 
    content = json.dumps(entries(), indent=2, ensure_ascii=False)[2:-2]
    block = "\n" + START + "\n" + content + ("," if remaining else "") + "\n" + END + "\n"
    # Insert right after '{', keeping original bytes and all other entries/comments.
    new = base[:opening+1] + block + base[opening+1:]
    parse_jsonc(new)
    write(MENU, new, original)

def ini(raw):
    c = configparser.ConfigParser(interpolation=None, strict=False)
    c.optionxform = str; c.read_string(raw); return c

def set_ini(raw, section, key, value):
    """Change one key in one section without reformatting unrelated config."""
    lines = raw.splitlines(keepends=True)
    indices = [i for i,l in enumerate(lines) if l.strip() == f"[{section}]"]
    if len(indices) > 1: fail(f"Duplicate [{section}] section")
    if not indices:
        if raw and not raw.endswith("\n"): raw += "\n"
        return raw + f"\n[{section}]\n{key}={value}\n"
    start = indices[0] + 1
    end = next((i for i in range(start,len(lines)) if re.match(r"^\s*\[.*\]\s*$", lines[i])), len(lines))
    hits = [i for i in range(start,end) if re.match(r"^\s*"+re.escape(key)+r"\s*=",lines[i])]
    if len(hits)>1: fail(f"Duplicate {key}")
    if hits: lines[hits[0]] = f"{key}={value}\n"
    else:
        if not lines[start-1].endswith("\n"): lines[start-1]+="\n"
        lines.insert(start, f"{key}={value}\n")
    return "".join(lines)

def activation(key):
    app = launcher(key)
    names = list(dict.fromkeys([*MANAGERS[key][4], SERVICE.name]))
    paths = [root/"dbus-1/services"/name for root in ROOTS for name in names]
    if key == "strata":
        paths += [root/"strata"/names[0] for root in ROOTS]
    saved = get_state() or {}
    cache = load("activation.json") or {}
    if not app: fail("Selected manager is not installed")
    for path in paths:
        # Even an existing canonical service may now belong to another manager.
        for raw in (read(path), saved.get("before", {}).get(str(path)), cache.get(str(path))):
            private = key == "flea" and path.name == names[0]
            result = checked_service(key, raw, app, private)
            if result: return result
    fail("No matching installed FileManager1 service found. Install the complete package first.")

def checked_service(key, raw, app=None, private=False):
    if not raw: return None
    try:
        section = ini(raw)["D-BUS Service"]
        name = section["Name"]
        if name != BUS and not (key == "flea" and private and name == "com.thisisgm.flea.FileManager1"):
            return None
        args = shlex.split(section["Exec"])
        allowed = {"folio":["--file-manager-service"], "strata":["--gapplication-service"],
                   "flea":[], "nautilus":["--gapplication-service"]}
        if not args or args[1:] != allowed[key]: return None
        exe = args[0]
        if not re.fullmatch(r"/[a-zA-Z0-9_./+@,:= -]+", exe) or ".." in Path(exe).parts:
            return None
        if not same_install(key, exe, app or launcher(key)): return None
        command_line = " ".join([f'"{exe}"' if " " in exe else exe, *allowed[key]])
        return f"[D-BUS Service]\nName={BUS}\nExec={command_line}\n"
    except PROBE_ERRORS:
        return None

def portal_backend(key):
    backend = MANAGERS[key][3]
    if backend == "gtk": return "gtk"
    bus = "org.freedesktop.impl.portal.desktop." + backend
    def first(relative):
        for root in ROOTS:
            raw = read(root/relative)
            if raw is not None: return ini(raw)
        return {}
    try:
        descriptor = first(f"xdg-desktop-portal/portals/{backend}.portal")["portal"]
        if descriptor["DBusName"] != bus or PICKER not in descriptor["Interfaces"].split(";"):
            return "gtk"
        service = first(f"dbus-1/services/{bus}.service")["D-BUS Service"]
        args = shlex.split(service["Exec"])
        app = launcher(key)
        if service["Name"] != bus or not app or not shutil.which(args[0]): return "gtk"
        if key == "flea":
            helper = Path(args[0])
            if helper.name != "flea-portal" or len(args) != 1: return "gtk"
            if not same_install(key, str(helper.with_name("flea-filemanager1")), app): return "gtk"
            if helper.resolve().parent != app.resolve().parents[1]/"lib/flea": return "gtk"
        elif not same_install(key, args[0], app) or args[1:] != (["chooser"] if key == "folio" else ["--portal"]):
            return "gtk"
        return backend+";gtk"
    except PROBE_ERRORS:
        return "gtk"

def conflicting_services():
    try: fd = parent(SERVICE)
    except FileNotFoundError: return []
    try:
        names = os.listdir(fd)
    finally:
        os.close(fd)
    if len(names) > 512: fail("Too many services")
    result = []
    for path in (DBUSDIR/name for name in names if name.endswith(".service")):
        if path == SERVICE: continue
        # Reject symlinks or unreadable services rather than silently deleting them.
        try:
            raw = read(path)
            if ini(raw).get("D-BUS Service","Name",fallback="") == BUS:
                if path.name not in {n for m in MANAGERS.values() for n in m[4]}:
                    fail("Unrecognized conflicting service")
                result.append(path)
        except configparser.Error: fail("Invalid service")
    return result

def plan(key, consent=False, snapshot=None):
    if not installed(key): fail("Selected manager is not installed")
    def source(path):
        value = read(path)
        if snapshot is not None: snapshot[str(path)] = value
        return value
    raw = source(BINDINGS)
    if raw is None: fail("Expected Omarchy Lua bindings; no bindings.lua")
    base = remove_block(raw, BSTART, BEND)
    # Don't silently override customised file-manager hotkeys.
    if not consent and any(re.search(r'SUPER\s*\+\s*(?:ALT\s*\+\s*)?SHIFT\s*\+\s*F["\']', l,re.I)
           for l in base.splitlines() if not l.lstrip().startswith("--")):
        fail("Custom file-manager shortcut already exists. Resolve it before switching.")
    if not consent and any(re.search(r'SUPER\s*\+\s*SHIFT\s*\+\s*ALT\s*\+\s*F["\']', l,re.I)
           for l in base.splitlines() if not l.lstrip().startswith("--")):
        fail("Custom cwd shortcut already exists")
    binding = BSTART + '''
o.rebind("SUPER + SHIFT + F", "File manager", [[xdg-open "$HOME"]])
o.rebind("SUPER + ALT + SHIFT + F", "File manager (cwd)", [[xdg-open "$(omarchy-cmd-terminal-cwd)"]])
''' + BEND + "\n"
    base = base if base.endswith("\n") else base+"\n"
    port = source(PORTAL)
    if port is None:
        port = read(Path("/usr/share/xdg-desktop-portal/hyprland-portals.conf"))
        if not port: fail("Missing portal defaults")
    p = {
        str(MIMEFILE):set_ini(source(MIMEFILE) or "", "Default Applications", MIME, MANAGERS[key][2]+";"),
        str(SERVICE):"# Managed by kdk.file-defaults\n"+activation(key),
        str(PORTAL):set_ini(port,"preferred",PICKER,portal_backend(key)),
        str(BINDINGS):base+binding,
    }
    current = source(SERVICE)
    if current is not None and not any(checked_service(k,current) for k in MANAGERS):
        fail("Unexpected canonical service")
    for path in conflicting_services():
        raw = source(path)
        if not any(path.name in m[4] and checked_service(k,raw) for k,m in MANAGERS.items()):
            fail("Unexpected conflicting service")
        p[str(path)]=None
    return p

JOURNAL = "transaction.json"
SAVED = "switch.json"

def validate(files):
    allowed = {MIMEFILE, BINDINGS, PORTAL, SERVICE}
    allowed.update(DBUSDIR/name for manager in MANAGERS.values() for name in manager[4])
    if not isinstance(files, dict) or set(map(Path, files)) - allowed:
        fail("Invalid journal targets")
    if any(v is not None and not isinstance(v, str) for v in files.values()):
        fail("Invalid journal contents")

def seal(record):
    secret = read(STATE/"key")
    if secret is None:
        fail("Missing journal key")
    return hmac.new(bytes.fromhex(secret), record.encode(), hashlib.sha256).hexdigest()

def save(name, value):
    path = STATE/name
    if value is None:
        write(path, None)
        return
    record = json.dumps(value, ensure_ascii=False)
    write(path, seal(record)+"\n"+record)

def load(name):
    raw = read(STATE/name)
    if raw is None:
        return None
    signature, record = raw.split("\n", 1)
    if not hmac.compare_digest(signature, seal(record)):
        fail("Damaged journal")
    value = json.loads(record)
    if name == "activation.json":
        validate(value)
        return value
    for pair in ([value] if name == SAVED else [value, value["saved"]]):
        if pair is None: continue
        validate(pair["before"])
        validate(pair["expected"])
        for name in ("before_modes", "expected_modes"):
            values = pair[name]
            if values.keys() != pair["before"].keys() or any(
                v is not None and (type(v) is not int or not 0 <= v <= 0o777)
                for v in values.values()):
                fail("Invalid journal permissions")
        if pair["before"].keys() != pair["expected"].keys():
            fail("Incomplete journal")
    return value

def get_state():
    return load(SAVED)

def recover():
    pending = load(JOURNAL)
    if not pending: return
    targets = pending.get("links", {})
    check_links(targets)
    for target, original in pending["before"].items():
        path = Path(target)
        observed = (read(path), permissions(path))
        if observed not in ((original, pending["before_modes"][target]),
                           (pending["expected"][target], pending["expected_modes"][target])):
            fail("External modification during recovery")
    for target, original in reversed(list(pending["before"].items())):
        path = Path(target)
        current = read(path)
        if current == original: continue
        if current != pending["expected"][target]:
            fail("External modification during recovery")
        write(path, original, current, pending["before_modes"][target], targets=targets)
    check_links(targets)
    save(SAVED, pending["saved"])
    save(JOURNAL, None)

def transaction(new, old, saved, result, manager=None, old_modes=None, *, targets):
    check_links(targets)
    validate(new)
    if not read(STATE/"key"):
        write(STATE/"key", os.urandom(32).hex(), None)
    if load(JOURNAL): fail("Recover interrupted transaction first")
    if old_modes is None: old_modes = modes(old)
    if old_modes != modes(old): fail("Permissions changed")
    new_modes = {path:(None if value is None else old_modes[path] if old_modes[path] is not None else 0o600)
                 for path,value in new.items()}
    if not manager: new_modes = saved["before_modes"]
    if result:
        result["links"] = targets
        result["before_modes"] = {**old_modes, **(saved or {}).get("before_modes",{})}
        result["expected_modes"] = {**(saved or {}).get("expected_modes",{}), **new_modes}
    save(JOURNAL, {"links":targets, "before":old, "expected":new, "saved":saved,
                   "before_modes":old_modes, "expected_modes":new_modes})
    try:
        for path, content in new.items():
            write(Path(path), content, old[path], new_modes[path], targets=targets)
        if manager and query() != MANAGERS[manager][2]:
            fail("Folder preference overridden")
        if any(read(Path(path)) != content for path, content in new.items()):
            fail("Concurrent edit")
        if modes(new) != new_modes: fail("Permissions changed")
        check_links(targets)
        save(SAVED, result)
        save(JOURNAL, None)
    except BaseException:
        recover()
        raise

def confirm(message):
    result = subprocess.run(["zenity","--question","--title=File Defaults","--no-markup",
                           "--text="+message], stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    if result not in (0, 1): fail("Confirmation unavailable")
    return result == 0

def notify(message):
    subprocess.run(["notify-send","File Defaults",message], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=5)

def drift(saved):
    return bool(saved and (link_targets() != saved.get("links", {}) or modes(saved["expected"]) != saved["expected_modes"] or
                           any(read(Path(k)) != v for k,v in saved["expected"].items())))

def localized(en, ru):
    return ru if (read(CONFIG/"omarchy/language") or "").strip().startswith("ru") else en

def adopt():
    saved = get_state()
    if not enabled() or not drift(saved): fail("Selection changed")
    targets = link_targets()
    files = {k: read(Path(k)) for k in saved["expected"]}
    bits = modes(files)
    if not confirm(localized(
            "Use current settings as the new restore point? The old backup will be archived. No desktop settings will change.",
            "Принять текущие настройки за новую точку восстановления? Старая копия останется в архиве. Настройки рабочего стола не изменятся.")):
        return False
    if (get_state() != saved or load(JOURNAL) or not enabled() or modes(files) != bits or
            any(read(Path(k)) != v for k,v in files.items())):
        fail("Concurrent edit")
    check_links(targets)
    # Keep previously displaced user-only activation definitions available.
    services = load("activation.json") or {}
    for k,v in saved["before"].items():
        if Path(k).parent == DBUSDIR and v:
            services[k] = v
    write(STATE/("backup-"+os.urandom(12).hex()+".json"), read(STATE/SAVED), None)
    if services: save("activation.json", services)
    save(SAVED, dict(links=targets, before=files, expected=files, before_modes=bits,
                     expected_modes=bits))
    notify(localized("New restore point saved.", "Новая точка восстановления сохранена."))
    return True

def error_message(error):
    # Only fixed strings are passed to notification helpers.
    messages = {
        "Configuration changed": ("Settings changed elsewhere. Choose Use current settings to set a new restore point.",
                                  "Настройки изменились. Выберите «Принять текущие настройки» для новой точки восстановления."),
        "Selected manager is not installed": ("File manager unavailable. Check its installation.", "Проверьте установку файлового менеджера."),
        "No matching installed FileManager1 service found. Install the complete package first.":
            ("FileManager1 service missing or invalid. Repair the file manager installation.", "Проверьте установку службы FileManager1."),
        "Recovery required": ("Interrupted change. Run the recovery command in the README.", "Изменение прервано. См. команду recover в README."),
        "Concurrent edit": ("Settings changed during confirmation. Review them and retry.", "Настройки изменились во время подтверждения. Проверьте их и повторите."),
        "Edited menu block": ("Menu entries were edited. Check the menu configuration.", "Пункты меню изменены. Проверьте настройки меню."),
    }
    reason = str(error) if type(error) is RuntimeError else ""
    if reason in ("Unsupported link target","Broken configuration link","Duplicate link target",
                  "Configuration link changed","Expected Omarchy Lua bindings; no bindings.lua"):
        return localized("Check settings files and link targets before retrying.",
                         "Проверьте файлы настроек и цели ссылок.")
    if reason in ("Unexpected canonical service","Unexpected conflicting service","Unrecognized conflicting service"):
        return localized("Conflicting FileManager1 service. Check D-Bus settings.", "Конфликт FileManager1. Проверьте настройки D-Bus.")
    return localized(*messages.get(reason, ("Operation blocked. See last-error for details.", "Операция заблокирована. Подробности в last-error.")))

def change(key=None):
    if key and (not enabled() or native_menu()): fail("Plugin disabled or native menu present")
    saved = get_state()
    if not key and not saved: fail("Nothing to restore")
    targets = link_targets()
    if drift(saved): fail("Configuration changed")
    old = {}
    new = plan(key, True, old) if key else saved["before"]
    validate(new)
    if not key: old = {path:read(Path(path)) for path in new}
    old_modes = modes(old)
    if key and plan(key, True) != new: fail("Concurrent edit")
    if saved and any(old.get(path, read(Path(path))) != value for path,value in saved["expected"].items()):
        fail("Concurrent edit")
    result = None
    if key:
        result = {"before":{**old, **(saved or {}).get("before",{})},
                  "expected":{**(saved or {}).get("expected",{}), **new}}
    label = MANAGERS[key][0] if key else "Restore original configuration"
    files = "FileManager1: replace conflicting user services" if any(
        value is None and old[path] is not None for path,value in new.items()) else ""
    if key:
        chooser = portal_backend(key).split(";")[0]
        files += "\nFileChooser: " + ("GTK" if chooser == "gtk" else label + " + GTK")
    else:
        files = "Restore the original files and permissions."

    if key and new == old: return True
    message = (label + "\n\nReplace both file shortcuts (including custom bindings), folder MIME, "
               "FileManager1 activation and the FileChooser preference?\n\n" + files +
               "\n\nExisting apps and portals may keep their settings until your next login.")
    if (read(CONFIG/"omarchy/language") or "").strip().startswith("ru"):
        message = ((label if key else "Вернуть прежние настройки") +
                   "\n\nЗаменить обе горячие клавиши, включая пользовательские, обработчик папок, "
                   "службу FileManager1 и выбор файлов?\n\n" + files.replace("replace conflicting user services", "заменить конфликтующие пользовательские службы").replace("Restore the original files and permissions.", "Восстановить исходные файлы и права.") +
                   "\n\nДля применения всех изменений потребуется повторный вход.")
    if targets:
        message += localized("\nLinked settings will update the original dotfiles.",
                             "\nИзменятся исходные файлы, на которые ведут ссылки.")
    if not confirm(message): return False
    check_links(targets)
    if key and (not enabled() or native_menu() or plan(key, True) != new): fail("Selection changed")
    transaction(new,old,saved,result,key,old_modes,targets=targets)
    notify(localized("Saved. Sign in again to activate all changes.", "Сохранено. Для применения всех изменений войдите в систему заново."))
    return True

def installation_id():
    # The plugin directory survives git updates, but is replaced on reinstall.
    # Birth time distinguishes reused inodes. Never write into the checkout.
    folder = SCRIPT.parent
    birth = subprocess.check_output(
        ["/usr/bin/stat", "--format=%w", "--", "."], cwd=folder,
        env={"LC_ALL": "C", "TZ": "UTC"}, timeout=3).strip()
    if birth == b"-":
        # Filesystems without btime can reuse the same directory inode.
        # A fresh clone creates a new local Git config even for the same SHA.
        config = folder/".git"/"config"
        if config.is_file():
            birth = str(config.stat().st_ctime_ns).encode()
        else:
            birth = str(SCRIPT.stat().st_ctime_ns).encode()
    return hashlib.sha256(str(folder.stat().st_ino).encode()+b":"+birth).hexdigest()

def unregister():
    raw = read(MENU)
    if raw and START in raw:
        if not owned_menu(raw): fail("Edited menu block")
        if not confirm(localized(
                "Remove File Manager from Defaults? Current settings will stay in use. Cancel and restore first to undo changes.",
                "Убрать пункт меню? Текущие настройки сохранятся. Для отката сначала отмените и восстановите прежние настройки.")):
            return False
        write(STATE/"declined",installation_id())
        write(MENU,remove_block(raw,START,END),raw)
    return True

def diagnostics(key=None):
    text = doctor().replace("\n", "\n\n").replace(" | FileManager1:", "\nFileManager1:")
    if key:
        if not installed(key):
            text = localized("Check the executable and folder desktop entry.",
                             "Проверьте программу и её desktop-файл для папок.") + "\n\n" + text
        elif not available(key):
            text = localized("Install a matching FileManager1 service for this copy.",
                             "Установите службу FileManager1 для этой копии программы.") + "\n\n" + text
    subprocess.run(["zenity","--info","--no-markup","--width=550","--title=File Defaults","--text="+text],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("verb",choices=["doctor","diagnostics","partial","empty","register","offer","unregister","enabled","available","current","can-restore","can-adopt","adopt","select","restore","recover"])
    parser.add_argument("manager",nargs="?",choices=MANAGERS)
    args = parser.parse_args()
    action, key = args.verb, args.manager
    if action == "doctor":
        print(doctor())
        return 0
    if action == "diagnostics":
        diagnostics(key)
        return 0
    if action == "empty": return int(any(detected(k) for k in MANAGERS))
    if action == "partial": return int(not (key and detected(key) and not available(key)))
    if action == "enabled": return int(not enabled() or native_menu())
    if action == "available": return int(not (enabled() and not native_menu() and key and available(key)))
    if action == "current": return int(not (key and query() == MANAGERS[key][2]))
    if action in ("can-restore","can-adopt"):
        saved = get_state()
        return int(not (enabled() and saved and not load(JOURNAL) and
                        drift(saved) == (action == "can-adopt")))
    if action in ("register","offer"):
        original = read(MENU)
        existing = parse_jsonc(original or "{}")
        upgrade = PREFIX in existing and PREFIX+".doctor" not in existing
        if action == "offer":
            if PREFIX in existing and not upgrade: return 0
            previous = read(STATE/"declined")
            identity = installation_id()
            if previous == identity: return 0
            # Shell can inject the manifest before shell.json is persisted.
            for _ in range(20):
                if enabled(): break
                time.sleep(0.1)
            if not enabled() or native_menu(): return 0
        prompt = localized("Add File Manager to Defaults? Only the menu configuration will change.",
                           "Добавить файловый менеджер в настройки по умолчанию? Изменится только меню.")
        if upgrade:
            prompt = localized("Update the File Manager menu to show diagnostics and incomplete installations?",
                               "Обновить меню файлового менеджера для диагностики установленных программ?")
        if not confirm(prompt):
            if action == "offer" and installation_id() == identity and read(MENU) == original:
                write(STATE/"declined",identity,previous)
            return 0
    fd = parent(STATE/"lock", True)
    try:
        lock = os.open("lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600,dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(lock,"rb") as stream:
        if not stat.S_ISREG(os.fstat(lock).st_mode): fail("Unsafe lock")
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if action == "recover":
            if not confirm("Undo the interrupted File Defaults transaction?"): return 0
            recover()
        elif load(JOURNAL): fail("Recovery required")
        elif action in ("register","offer"):
            if action == "offer" and installation_id() != identity: fail("Concurrent edit")
            if read(MENU) != original: fail("Concurrent edit")
            register()
            write(STATE/"declined", None)
        elif action == "unregister":
            if not unregister(): return 0
        elif action == "adopt":
            if not adopt(): return 0
        elif action == "restore" or (action == "select" and key):
            if not change(key if action == "select" else None): return 0
        else: fail("Invalid selection")
        write(STATE/"last-error", None)
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.SubprocessError,configparser.Error) as error:
        if len(sys.argv)>1 and sys.argv[1] in ("offer","register","select","restore","recover","unregister","adopt"):
            try:
                reason = str(error) or type(error).__name__
                write(STATE/"last-error",reason[:256])
            except (OSError,RuntimeError,ValueError): pass
            print("File Defaults: operation blocked. Check conflicts or pending recovery.",file=sys.stderr)
            try: notify(error_message(error))
            except (OSError,subprocess.SubprocessError): pass
        sys.exit(1)
