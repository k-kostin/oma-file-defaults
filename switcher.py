#!/usr/bin/env python3
"""Native Omarchy menu extension. No package installs or privileged operations."""
import argparse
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

def read(path):
    try:
        fd = parent(path)
    except FileNotFoundError:
        return None
    try:
        return read_at(fd, path.name)
    finally:
        os.close(fd)

def permissions(path):
    try:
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

def write(path, content, expected=..., mode=None):
    fd = parent(path, True)
    temp = None
    try:
        old = read_at(fd, path.name)
        if expected is not ... and old != expected:
            fail("Concurrent edit")
        if old == content:
            return
        if old is not None:
            info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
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
        if read_at(fd, path.name) != old:
            fail("Concurrent edit")
        if content is None:
            os.unlink(path.name, dir_fd=fd)
        elif old is None:
            os.link(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd)
            os.unlink(temp, dir_fd=fd)
            temp = None
        else:
            os.replace(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd)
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

def desktop_path(key):
    desktop = MANAGERS[key][2]
    for root in ROOTS:
        path = root / "applications" / desktop
        if read(path) is not None:
            conf = ini(read(path))
            if conf.get("Desktop Entry", "Hidden", fallback="false").lower() == "true": return None
            if MIME not in conf.get("Desktop Entry", "MimeType", fallback="").split(";"): return None
            return path
    return None

def installed(key):
    return bool(shutil.which(MANAGERS[key][1]) and desktop_path(key))

def available(key):
    try:
        return bool(installed(key) and activation(key))
    except (RuntimeError, ValueError, OSError, configparser.Error):
        return False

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
    if PREFIX+".remove" not in content and PREFIX+".adopt" not in content:
        # Exact pre-0.1.1 layout, with the original helper path.
        del current[PREFIX+".remove"], current[PREFIX+".adopt"]
    for item in (PREFIX, PREFIX+".restore", PREFIX+".adopt", PREFIX+".remove"):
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
    # Copy the manager's packaged validated service, rather than inventing flags.
    names = MANAGERS[key][4]
    paths = [root / "dbus-1/services" / name for root in ROOTS for name in names]
    if key == "strata":
        paths += [root / "strata" / names[0] for root in ROOTS]
    # The canonical name might point at another manager; verify Exec.
    for path in paths:
        raw = read(path)
        if raw is None:
            saved = get_state() or {}
            raw = saved.get("before", {}).get(str(path))
            if raw is None and path.parent == DBUSDIR:
                # A user-only service can be absent even after restoring an adopted baseline.
                raw = (load("activation.json") or {}).get(str(path))
        validated = checked_service(key, raw)
        if validated: return validated
    fail("No matching installed FileManager1 service found. Install the complete package first.")

def checked_service(key, raw):
    if not raw: return None
    executable = MANAGERS[key][1]
    try:
        conf = ini(raw)
        exec_str = conf.get("D-BUS Service","Exec")
        if conf.get("D-BUS Service","Name") != BUS: return None
        exe = shlex.split(exec_str)[0]
        check = Path(exe).name
        if check != executable and not (key == "flea" and check == "flea-filemanager1"): return None
        if not shutil.which(exe): return None
        allowed = {"folio":["--file-manager-service"], "strata":["--gapplication-service"],
                   "flea":[], "nautilus":["--gapplication-service"]}
        if shlex.split(exec_str)[1:] != allowed[key] or not re.fullmatch(r"/[a-zA-Z0-9_./+-]+(?: --[a-z-]+)?",exec_str):
            return None
        # Packaged under /usr/lib/flea, or the user installer's ~/.local/share/flea/versions/*/lib.
        if key == "flea" and Path(os.path.realpath(exe)).parts[-3:] != ("lib","flea","flea-filemanager1"):
            return None
        if key != "flea" and exe != shutil.which(executable): return None
        return "[D-BUS Service]\nName="+BUS+"\nExec="+exec_str+"\n"
    except (ValueError, KeyError, OSError, configparser.Error, IndexError):
        return None

def portal_backend(key):
    backend = MANAGERS[key][3]
    for root in ROOTS:
        p = root/"xdg-desktop-portal/portals"/(backend+".portal")
        if read(p) is not None:
            try:
                if PICKER in ini(read(p)).get("portal","Interfaces",fallback="").split(";"):
                    return "gtk" if backend=="gtk" else backend+";gtk"
            except (OSError, configparser.Error): pass
    if backend != "gtk": print(f"{backend} portal not installed; using GTK chooser.")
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
        write(path, original, current, pending["before_modes"][target])
    save(SAVED, pending["saved"])
    save(JOURNAL, None)

def transaction(new, old, saved, result, manager=None, old_modes=None):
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
        result["before_modes"] = {**old_modes, **(saved or {}).get("before_modes",{})}
        result["expected_modes"] = {**(saved or {}).get("expected_modes",{}), **new_modes}
    save(JOURNAL, {"before":old, "expected":new, "saved":saved,
                   "before_modes":old_modes, "expected_modes":new_modes})
    try:
        for path, content in new.items():
            write(Path(path), content, old[path], new_modes[path])
        if manager and query() != MANAGERS[manager][2]:
            fail("Folder preference overridden")
        if any(read(Path(path)) != content for path, content in new.items()):
            fail("Concurrent edit")
        if modes(new) != new_modes: fail("Permissions changed")
        save(SAVED, result)
        save(JOURNAL, None)
    except BaseException:
        recover()
        raise

def confirm(message):
    return subprocess.run(["zenity","--question","--title=File Defaults","--no-markup",
                           "--text="+message], stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

def notify(message):
    subprocess.run(["notify-send","File Defaults",message], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=5)

def drift(saved):
    return bool(saved and (modes(saved["expected"]) != saved["expected_modes"] or
                           any(read(Path(k)) != v for k,v in saved["expected"].items())))

def localized(en, ru):
    return ru if (read(CONFIG/"omarchy/language") or "").strip().startswith("ru") else en

def adopt():
    saved = get_state()
    if not enabled() or not drift(saved): fail("Selection changed")
    files = {k: read(Path(k)) for k in saved["expected"]}
    bits = modes(files)
    if not confirm(localized(
            "Use current settings as the new restore point? The old backup will be archived. No desktop settings will change.",
            "Принять текущие настройки за новую точку восстановления? Старая копия останется в архиве. Настройки рабочего стола не изменятся.")):
        return False
    if (get_state() != saved or load(JOURNAL) or not enabled() or modes(files) != bits or
            any(read(Path(k)) != v for k,v in files.items())):
        fail("Concurrent edit")
    # Keep previously displaced user-only activation definitions available.
    services = load("activation.json") or {}
    for k,v in saved["before"].items():
        if Path(k).parent == DBUSDIR and v:
            services[k] = v
    write(STATE/("backup-"+os.urandom(12).hex()+".json"), read(STATE/SAVED), None)
    if services: save("activation.json", services)
    save(SAVED, dict(before=files, expected=files, before_modes=bits,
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
    if reason in ("Unexpected canonical service","Unexpected conflicting service","Unrecognized conflicting service"):
        return localized("Conflicting FileManager1 service. Check D-Bus settings.", "Конфликт FileManager1. Проверьте настройки D-Bus.")
    return localized(*messages.get(reason, ("Operation blocked. See last-error for details.", "Операция заблокирована. Подробности в last-error.")))

def change(key=None):
    if key and (not enabled() or native_menu()): fail("Plugin disabled or native menu present")
    saved = get_state()
    if not key and not saved: fail("Nothing to restore")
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
    if not confirm(message): return False
    if key and (not enabled() or native_menu() or plan(key, True) != new): fail("Selection changed")
    transaction(new,old,saved,result,key,old_modes)
    notify(localized("Saved. Sign in again to activate all changes.", "Сохранено. Для применения всех изменений войдите в систему заново."))
    return True

def unregister():
    raw = read(MENU)
    if raw and START in raw:
        if not owned_menu(raw): fail("Edited menu block")
        if not confirm(localized(
                "Remove File Manager from Defaults? Current settings will stay in use. Cancel and restore first to undo changes.",
                "Убрать пункт меню? Текущие настройки сохранятся. Для отката сначала отмените и восстановите прежние настройки.")):
            return False
        write(STATE/"declined","1")
        write(MENU,remove_block(raw,START,END),raw)
    return True

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("verb",choices=["register","offer","unregister","enabled","available","current","can-restore","can-adopt","adopt","select","restore","recover"])
    parser.add_argument("manager",nargs="?",choices=MANAGERS)
    args = parser.parse_args()
    action, key = args.verb, args.manager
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
        upgrade = PREFIX in existing and PREFIX+".remove" not in existing
        if action == "offer" and (not enabled() or native_menu() or
                                  (PREFIX in existing and not upgrade) or read(STATE/"declined")):
            return 0
        prompt = localized("Add File Manager to Defaults? Only the menu configuration will change.",
                           "Добавить файловый менеджер в настройки по умолчанию? Изменится только меню.")
        if upgrade:
            prompt = localized("Update the File Manager menu to add recovery and removal actions?",
                               "Обновить меню файлового менеджера для восстановления и удаления?")
        if not confirm(prompt):
            if action == "offer": write(STATE/"declined","1",None)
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
                reason = str(error) if type(error) is RuntimeError else type(error).__name__
                write(STATE/"last-error",reason[:256])
            except (OSError,RuntimeError,ValueError): pass
            print("File Defaults: operation blocked. Check conflicts or pending recovery.",file=sys.stderr)
            try: notify(error_message(error))
            except (OSError,subprocess.SubprocessError): pass
        sys.exit(1)
