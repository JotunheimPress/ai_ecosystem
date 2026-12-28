"""Invoking the `stack` script — the only thing here that touches the system.

Three rules this module exists to enforce:

1. **No shell.** Every call is a list argv to subprocess, never a string. Nothing a
   browser sends is ever interpolated into a command line.
2. **Allowlist, not validation.** Callers ask for a verb by key; the key maps to a fixed
   argv. A verb that isn't in VERBS cannot be run — which is why phase 0 was read-only
   *by construction*, and why this table is where review attention belongs now that
   mutating verbs live in it.
3. **Targets come from the registry, not the request.** An app name is only accepted if
   `stack status` currently lists it. The browser can't name a process to act on. The one
   exception is a git URL for `frontend_add_url`, which only a browser on the local network
   may send (`REQUEST_LAN`, below).

Status is read from `stack status --json` (stdout only). A stack without it falls back to
scraping the text, the way this module worked before.

The checkout (the repo, whatever its folder is called) is STACK_CHECKOUT if set (run-podman.sh
sets it, since the image's copy of this code is not in the checkout), else the checkout this file
is in, else ``<ecosystem>/ai-stack``. The ecosystem root is AI_ECOSYSTEM if set, else the
checkout's parent.
"""
from __future__ import annotations

import contextvars
import errno
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

# stack-ui/appcode/services/stackctl.py -> parents[2] is stack-ui, parents[3] the checkout.
BASE = Path(__file__).resolve().parents[2]


def _checkout() -> Path:
    if os.environ.get("STACK_CHECKOUT"):
        return Path(os.environ["STACK_CHECKOUT"])
    if (BASE.parent / "stack").is_file():
        return BASE.parent
    return Path(os.environ.get("AI_ECOSYSTEM") or BASE.parent.parent) / "ai-stack"


CHECKOUT = _checkout()
ECO = Path(os.environ.get("AI_ECOSYSTEM") or CHECKOUT.parent)
STACK = CHECKOUT / "stack"
# The token store for private frontend repos (services/credentials.py): the file `stack` reads
# as git's credential helper. STACK_CREDENTIALS points elsewhere (tests).
CREDENTIALS = Path(os.environ.get("STACK_CREDENTIALS") or CHECKOUT / "stack-ui" / "credentials.json")

# This app's own name in the registry. It is never a legal target: `down stackui` or
# `restart stackui` issued through the UI would kill the server mid-request, leaving the
# page hanging on a reply that can never come. Stop it from a terminal.
SELF_APP = "stackui"

# `down` accepts group names as well as apps.
DOWN_GROUPS = {"all", "backends", "frontends"}


@dataclass(frozen=True)
class Verb:
    argv: list[str]                 # fixed prefix; the validated target is appended
    mutating: bool
    target: str | None = None       # None | "app" | "down" | "fortuna_model" | "catalog" | "frontend" | "url"
    stream: bool = False            # long-running: stream output instead of buffering
    timeout: int = 30


VERBS: dict[str, Verb] = {
    # read-only
    "status":  Verb(["status"], False),
    "status_json": Verb(["status", "--json"], False),
    "doctor":  Verb(["doctor"], False, timeout=60),
    # Installed frontends (repo = identity, brand = facing name), from their frontend.json.
    "frontends": Verb(["frontends", "--json"], False),
    # The official frontends (frontends.json) and which are installed, official or not.
    "frontend_catalog": Verb(["frontend", "available", "--json"], False),
    # Is a newer release out for each installed frontend (git ls-remote, nothing fetched)?
    # Cached in services.frontend_updates.
    "frontend_check": Verb(["frontend", "check", "--json"], False, timeout=60),
    "logs":    Verb(["logs"], False, target="app", stream=True),
    # mutating — phase 1. What runs now (up / down) and start-at-boot (boot_on / boot_off) are
    # separate settings; `stop_backends` is `stack off`: down backends without the
    # database: what the Stop backends button runs. `stack on` is `up`, so not listed.
    "up":      Verb(["up"], True, stream=True),
    "down":    Verb(["down"], True, target="down", stream=True),
    "stop_backends": Verb(["off"], True, stream=True),
    "restart": Verb(["restart"], True, target="app", stream=True),
    # `stack <app>` — the bare-app-name form that starts one thing
    "start":   Verb([], True, target="app", stream=True),
    # Re-pins the ComfyUI custom nodes (clone/fetch/checkout, idempotent). The target is
    # baked into the argv rather than accepted from the request: `install` also has
    # `service` and `path` targets, and those write under $HOME — which, in this
    # container, is a throwaway directory. Exposing the whole verb would offer two
    # buttons that quietly do nothing useful.
    "install_comfyui": Verb(["install", "comfyui"], True, stream=True, timeout=600),
    # Where text is served (the backend router). Fixed argvs, no target: the browser picks a
    # verb, never a host and never a provider's name — one fixed verb per provider
    # (TEXT_SERVICE_PLAN.md S-10), from the list status --json reports. `halo` reads HALO_HOST
    # from ai-stack/halo.env; a provider route asks Oracle first with a paid-for test request.
    "route_text_local": Verb(["route", "local"], True, stream=True),
    "route_text_halo":  Verb(["route", "halo"], True, stream=True),
    "route_text_openrouter": Verb(["route", "openrouter"], True, stream=True, timeout=120),
    # Free the text model's GPU memory for other work, and load it again (`stack gpu-release` /
    # `gpu-restore`: KoboldCPP's admin mode, on this machine's copy). Fixed argvs, no target.
    "gpu_release_text": Verb(["gpu-release", "koboldcpp"], True, stream=True),
    "gpu_restore_text": Verb(["gpu-restore", "koboldcpp"], True, stream=True),
    # Start at boot: enable / disable the systemd unit, nothing started or stopped now.
    "boot_on":  Verb(["boot", "on"], True, stream=True),
    "boot_off": Verb(["boot", "off"], True, stream=True),
    # Fortuna's model files: the recipe's pinned, sha256-checked download, and a re-hash of a
    # file already here. The target is a NAME from fortuna/models.table (never a file or URL);
    # the recipe maps it to the file, the pinned commit and the hash.
    "fortuna_fetch":  Verb(["fortuna-model", "fetch"], True, target="fortuna_model", stream=True),
    "fortuna_verify": Verb(["fortuna-model", "verify"], True, target="fortuna_model", stream=True),
    # Frontends. Install takes a NAME from the official list that isn't installed yet — never
    # a URL: what can be cloned is decided in review (frontends.json), not by the request.
    # Update and remove take an installed frontend. `stack` does the real checks (clashes,
    # the clone matching the list, refusing to delete a folder holding data); these only
    # keep the browser to names `stack` itself reported.
    "frontend_add":    Verb(["frontend", "add"], True, target="catalog", stream=True),
    # A custom frontend from its git URL (`stack frontend add URL --yes`): the one target that
    # comes from the request rather than from `stack`. It runs code nobody reviewed, so only
    # a browser on the local network may ask (REQUEST_LAN; not the internet, not another
    # site through DNS rebinding), the URL must be a
    # plain git URL, and `stack` checks it all again. The confirm happened in the browser.
    "frontend_add_url": Verb(["frontend", "add", "--yes"], True, target="url", stream=True),
    "frontend_update": Verb(["frontend", "update"], True, target="frontend", stream=True),
    # --yes: the page has already confirmed, in the danger style, that its data goes too.
    "frontend_remove": Verb(["frontend", "remove", "--yes"], True, target="frontend", stream=True),
}

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

# --- requests from the local network --------------------------------------------
# The dashboard answers without a login. A few things are for the home network only, never a
# request that reached it from the internet or through another site: installing a frontend
# from a URL runs code nobody reviewed. service.py's middleware sets this for every request;
# BFF calls run in a copy of the request's context, and jobs.start hands that copy to its
# worker thread.
REQUEST_LAN: contextvars.ContextVar[bool] = contextvars.ContextVar("stackui_request_lan",
                                                                   default=False)
# Tailscale and other overlays hand out 100.64.0.0/10 (shared address space), which
# ipaddress doesn't count as private.
_OVERLAY = ipaddress.ip_network("100.64.0.0/10")
# Names only a local network resolves: no website can point one of these at us.
_LAN_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localhost")
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def _lan_ip(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return (ip.is_loopback or ip.is_private or ip.is_link_local
            or (ip.version == 4 and ip in _OVERLAY))


def _lan_name(host: str) -> bool:
    """An address literal on the LAN, or a name only the LAN can resolve."""
    if _lan_ip(host):
        return True
    if host == "localhost" or _LABEL.match(host):          # single label: amd-halo
        return True
    return host.endswith(_LAN_SUFFIXES) and all(_LABEL.match(p) for p in host.split("."))


def is_lan_request(scope: dict) -> bool:
    """A client on the local network that asked for this machine by a local-network name.

    The client address must be loopback, private, link-local or Tailscale's 100.64/10, so a
    port forwarded from the internet doesn't qualify. That alone isn't enough: a web page
    open on any machine on the LAN can point its own domain at the dashboard's address (DNS
    rebinding), and its requests then count as same-origin. Its Host header still names that
    domain, so the Host must be an IP address or a LAN-only name: a single label
    (``amd-halo``), ``localhost``, or ``.local``, ``.lan``, ``.home.arpa``, ``.internal``.
    The dashboard runs with host networking and no proxy, so the client address is the real
    peer (uvicorn trusts X-Forwarded-For only from 127.0.0.1)."""
    client = scope.get("client")
    if not client or not _lan_ip(str(client[0])):
        return False
    host = next((v.decode("latin-1") for k, v in scope.get("headers") or [] if k == b"host"), "")
    host = host.strip().lower().rstrip(".")
    if host.startswith("["):
        name = host[1:].split("]", 1)[0]
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return bool(name) and _lan_name(name.rstrip("."))


# The git URLs `stack frontend add` takes (its frontend_catalog `custom` mode is the real
# check; this one keeps anything else from reaching it): https, ssh, git@host:path, file://.
_PATH_PART = r"[A-Za-z0-9._~-]+(/[A-Za-z0-9._~-]+)*/?"
GIT_URL = re.compile(
    r"^(https://[A-Za-z0-9.-]+(:\d+)?/"
    r"|ssh://([A-Za-z0-9._-]+@)?[A-Za-z0-9.-]+(:\d+)?/"
    r"|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:"
    r"|file:///)" + _PATH_PART + "$")
LAN_ONLY = ("Installing from a URL works only from the local network, with the dashboard "
            "opened by its address or local name (http://<host>:7863, <host>.local), or in a "
            "terminal on the stack's machine: stack frontend add <url>")


def save_credential(url: str, token: str) -> str:
    """Save a token for a private frontend repo, after its install from ``url`` failed. Like
    ``frontend_add_url``, only from the local network: it decides what this machine can
    clone. Only an https git URL (a token can't help ssh), and the token is saved under the
    URL's host and owner, never a prefix the browser names. Written straight to the store
    `stack` reads (no command line, so the token is never in argv). Returns the prefix."""
    from services import credentials

    if not REQUEST_LAN.get():
        raise StackError("Saving a token works only from the local network, like installing "
                         "from a URL; in a terminal: stack credential add <url>")
    url = (url or "").strip()
    if len(url) > 300 or not GIT_URL.match(url) or not url.startswith("https://"):
        raise StackError("a token is for an https git URL (https://host/owner/repo)")
    prefix = credentials.prefix_for(url)
    if prefix is None:
        raise StackError(f"not a git URL: {url!r}")
    try:
        return credentials.save(CREDENTIALS, url, token or "")
    except credentials.CredentialError as exc:
        raise StackError(str(exc)) from None
    except OSError as exc:
        raise StackError(f"couldn't save the token: {exc.strerror or exc}") from None


def remove_credential(prefix: str) -> None:
    """Forget a saved token, from the Credentials screen. Local network only, like saving one;
    the prefix must be one the store holds (the browser picks from the list, it can't name
    anything else)."""
    from services import credentials

    if not REQUEST_LAN.get():
        raise StackError("Removing a token works only from the local network; in a terminal: "
                         "stack credential remove <prefix>")
    if prefix not in credentials.load(CREDENTIALS):
        raise StackError(f"no token saved for {prefix!r}")
    try:
        credentials.remove(CREDENTIALS, prefix)
    except (credentials.CredentialError, OSError) as exc:
        raise StackError(f"couldn't remove it: {exc}") from None


# jp-auth's own rules (bifrost auth/store): a name is 1-64 characters without control characters, a
# password 10-256. Checked here too, so a mistake says so before anything runs.
ACCOUNT_NAME_MAX, PASSWORD_MIN, PASSWORD_MAX = 64, 10, 256
PASSWORD_TIMEOUT = 20       # seconds


def set_password(name: str, password: str) -> str:
    """A new password for a jp-auth account (the frontends' sign-in), from the Accounts screen, for when
    someone is locked out. Runs `stack password NAME` with the password as one line on stdin (never in
    argv); jp-auth ends the account's sessions and lifts any sign-in wait. Local network only, like
    saving a token: whoever can do this can take over any account. The password is never sent back or
    logged. Returns what jp-auth said."""
    import unicodedata

    if not REQUEST_LAN.get():
        raise StackError("Setting a password works only from the local network: open the dashboard by "
                         "the stack machine's address or local name, or in a terminal there: "
                         "stack password <name>")
    name = unicodedata.normalize("NFKC", str(name or "")).strip()
    if (not 1 <= len(name) <= ACCOUNT_NAME_MAX or name.startswith("-")
            or any(unicodedata.category(ch).startswith("C") for ch in name)):
        raise StackError(f"an account name is 1–{ACCOUNT_NAME_MAX} characters")
    password = str(password or "")
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise StackError(f"a password is {PASSWORD_MIN}–{PASSWORD_MAX} characters")
    if "\n" in password or "\r" in password:
        raise StackError("a password is one line")
    if not available():
        raise StackError(f"stack not found at {STACK}")
    try:
        data = (password + "\n").encode("utf-8")
    except UnicodeError:
        raise StackError("a password is ordinary text") from None
    # Its own process group, killed whole on timeout: `podman exec` under `stack` holds the pipes, and
    # killing `stack` alone would leave communicate() waiting on it. Well under pytincture's 30 s
    # for a BFF call, so the page hears this answer rather than a 504 while the reset goes on.
    try:
        p = subprocess.Popen([str(STACK), "password", name], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=_env(), start_new_session=True)
    except OSError as exc:
        raise StackError(f"couldn't run stack: {exc.strerror or exc}") from None
    try:
        out_b, err_b = p.communicate(data, timeout=PASSWORD_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        raise StackError("jp-auth didn't answer in time: the password may or may not have changed. "
                         "Try signing in, or set it again") from None
    out = strip_ansi((out_b + err_b).decode("utf-8", "replace")).strip()
    if p.returncode != 0:
        raise StackError(out.removeprefix("jp-auth: ") or f"stack password failed ({p.returncode})")
    return out


def strip_ansi(s: str) -> str:
    return _ANSI.sub("", s)


class StackError(RuntimeError):
    pass


def available() -> bool:
    return STACK.is_file() and os.access(STACK, os.X_OK)


# Passed through to `stack` when present. Everything else in the environment is dropped:
# a small explicit list is easier to reason about than "inherit and hope".
#   CONTAINER_HOST            — the host podman engine. Without it, podman in the
#                               container talks to an engine that isn't there, so every
#                               up/down/restart silently does nothing.
#   DBUS_SESSION_BUS_ADDRESS  — the host user systemd, via the systemctl shim. Without it
#                               `stack` can't see the unit and start-at-boot vanishes
#                               from status entirely (it reads as "unknown", not "off").
# STACK_GPU: the host's GPU, set by run-podman.sh. The start scripts can't detect it from
# in here, and without it they launch the backends with no GPU (lib/host.sh).
# STACK_CATALOG: another official-frontend list, for tests only (unset in the image).
# GITHUB_TOKEN: the old single token for private frontend repos on GitHub, still honoured when
# the credential store has nothing for a repo (stack would also find it in tokens.env).
# STACK_CREDENTIALS: another credential store, for tests only (unset in the image).
# JOTUNHEIM_USER_ROOT: the user data root, resolved on the host by run-podman.sh (in here HOME
# is /tmp/home). Without it `stack` refuses to start frontends, saying to reinstall the dashboard.
_PASSTHROUGH = ("AI_ECOSYSTEM", "CONTAINER_HOST", "DBUS_SESSION_BUS_ADDRESS", "STACK_GPU",
                "COMFYUI_PORT", "STACK_CATALOG", "GITHUB_TOKEN", "STACK_CREDENTIALS",
                "JOTUNHEIM_USER_ROOT")


def _env() -> dict:
    """Minimal environment: enough for podman and systemctl to find the user session."""
    e = {
        "HOME": os.environ.get("HOME", ""),
        "PATH": os.environ.get("PATH", ""),
        "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", ""),
        "USER": os.environ.get("USER", ""),
    }
    for k in _PASSTHROUGH:
        if k in os.environ:
            e[k] = os.environ[k]
    return e


def engine() -> dict:
    """Whether the podman engine `stack` drives can be reached, for the page's warning.

    Only a ``unix://`` CONTAINER_HOST is checked: that is the host's socket, which
    run-podman.sh mounts in. The dev server runs podman directly (no CONTAINER_HOST) and is
    never warned about. A connect, no request: cheap enough for every poll. The socket file can
    go while podman.socket still says it is listening (seen 2026-12-12: deleted on the host for
    two days); then every podman call fails, so nothing can be started, stopped or checked
    from here, while the page itself and every HTTP probe still look fine.

    {ok: True, checked: bool} or {ok: False, socket, problem, error}. The problem comes from
    the connect's errno, because the fix differs: "missing" (ENOENT) and "refused"
    (ECONNREFUSED) are fixed by restarting podman.socket; anything else ("unusable": a
    permission error, a timeout on a full backlog, not a socket) is not, so the page shows the
    error itself instead.
    """
    host = os.environ.get("CONTAINER_HOST", "")
    if not host.startswith("unix://"):
        return {"ok": True, "checked": False}
    path = host[len("unix://"):]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(1.0)
    try:
        s.connect(path)
    except OSError as exc:
        problem = {errno.ENOENT: "missing", errno.ECONNREFUSED: "refused"}.get(exc.errno, "unusable")
        return {"ok": False, "socket": path, "problem": problem,
                "error": exc.strerror or str(exc) or exc.__class__.__name__}
    finally:
        s.close()
    return {"ok": True, "checked": True}


# --- the registry ------------------------------------------------------------
_APPS: tuple[float, list[str]] = (0.0, [])
_APPS_TTL = 60.0


def invalidate_apps() -> None:
    """Drop the cached registry — call after anything that could change what's running."""
    global _APPS, _FRONTENDS
    _APPS = (0.0, [])
    _FRONTENDS = (0.0, {})


def known_apps(force: bool = False) -> list[str]:
    """App names `stack status` currently lists. The allowlist for every target."""
    global _APPS
    if not force and time.monotonic() - _APPS[0] < _APPS_TTL and _APPS[1]:
        return _APPS[1]
    names = [a["name"] for a in status()["apps"]]
    if names:
        _APPS = (time.monotonic(), names)
    return names


def resolve(verb_key: str, target: str | None) -> list[str]:
    """Validate a (verb, target) pair into a concrete argv. Raises on anything unknown."""
    v = VERBS.get(verb_key)
    if v is None:
        raise StackError(f"verb not allowed: {verb_key!r}")
    if v.target is None:
        if target:
            raise StackError(f"`{verb_key}` takes no target")
        return [*v.argv]

    if not target:
        raise StackError(f"`{verb_key}` needs a target")
    if v.target == "fortuna_model":
        from services import inventory     # reads the table only; no import cycle at load

        if target not in {m["name"] for m in inventory.fortuna_table()["models"]}:
            raise StackError(f"unknown Fortuna model: {target!r}")
        return [*v.argv, target]
    if v.target == "catalog":
        listed = {f.get("repo"): f for f in catalog().get("frontends") or [] if isinstance(f, dict)}
        if target not in listed:
            raise StackError(f"not an official frontend: {target!r}")
        if listed[target].get("installed"):
            raise StackError(f"{target} is already installed")
        return [*v.argv, target]
    if v.target == "url":
        if not REQUEST_LAN.get():
            raise StackError(LAN_ONLY)
        if len(target) > 300 or not GIT_URL.match(target):
            raise StackError(f"not a git URL: {target!r} (https://host/owner/repo, "
                             "ssh://…, git@host:owner/repo)")
        return [*v.argv, target]
    if v.target == "frontend":
        installed = {f.get("repo") for f in frontends(force=True).get("frontends") or []
                     if isinstance(f, dict)}
        if target not in installed:
            raise StackError(f"not an installed frontend: {target!r}")
        return [*v.argv, target]
    apps = known_apps()
    if not apps:
        # Better to refuse than to fall back to trusting the request: an empty registry
        # means we can't tell a real app from anything else the browser sent.
        raise StackError("registry unavailable — cannot validate the target")

    if v.target == "down":
        if target not in DOWN_GROUPS and target not in apps:
            raise StackError(f"unknown target: {target!r}")
    elif target not in apps:
        raise StackError(f"unknown app: {target!r}")

    if v.mutating and target == SELF_APP:
        raise StackError(f"refusing to {verb_key} {SELF_APP} from its own UI — "
                         f"use a terminal: stack down {SELF_APP}")
    return [*v.argv, target]


# --- running -----------------------------------------------------------------
def run(verb_key: str, target: str | None = None) -> dict:
    """Run to completion and buffer the output. For the quick read-only verbs."""
    v = VERBS[verb_key] if verb_key in VERBS else None
    argv = resolve(verb_key, target)
    if not available():
        raise StackError(f"stack not found or not executable at {STACK}")
    started = time.monotonic()
    try:
        p = subprocess.run([str(STACK), *argv], capture_output=True, text=True,
                           timeout=(v.timeout if v else 30), env=_env())
    except subprocess.TimeoutExpired:
        raise StackError(f"`stack {' '.join(argv)}` timed out")
    return {
        "verb": verb_key, "target": target, "exit_code": p.returncode,
        "output": strip_ansi(p.stdout + p.stderr).rstrip(),
        "stdout": p.stdout,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


def stream(verb_key: str, target: str | None = None) -> Iterator[tuple[str, object]]:
    """Yield ("line", str) as output arrives, then ("exit", int).

    Used for the slow verbs — `stack up` waits on health checks and can take a couple of
    minutes on a cold model load, which is far too long to hold a request open blind.
    The caller MUST close this generator (or exhaust it); closing terminates the child.
    """
    argv = resolve(verb_key, target)
    if not available():
        raise StackError(f"stack not found or not executable at {STACK}")
    p = subprocess.Popen(
        [str(STACK), *argv], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, env=_env(),
        # Own process group: `stack logs` execs `podman logs -f`, and killing only the
        # parent would leave that child attached to the pipe forever.
        start_new_session=True,
    )
    try:
        for line in p.stdout:                      # type: ignore[union-attr]
            yield "line", strip_ansi(line.rstrip("\n"))
        p.wait()
        yield "exit", p.returncode
    finally:
        if p.poll() is None:
            try:
                os.killpg(os.getpgid(p.pid), 15)
            except (ProcessLookupError, PermissionError):
                p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        if p.stdout:
            p.stdout.close()


# --- status ------------------------------------------------------------------
_GROUPS = {"backend": "backends", "frontend": "frontends", "control": "control"}


def status() -> dict:
    """`stack status` in one shape, whichever way the stack can report it.

    {boot: "ON"|"OFF"|None (start at boot; None = no unit), apps: [...], parsed, route: {...}|None, warnings: [...],
     release: {version, commit, modified}|None (the Pantheon AI Ecosystem release; None from an older
     stack or the text fallback), raw, duration_ms, source: "json"|"text"}. Each app: name, label, icon, up, port, desc,
    group (backends/frontends/control), self, and from JSON also capability, local (this
    machine's copy of a backend), https_port, https_setup and files (a frontend's folder in
    the user data root, "" until it has one).
    """
    try:
        res = run("status_json")
        data = json.loads(res["stdout"]) if res["exit_code"] == 0 else None
    except (StackError, ValueError):
        data = None
    if isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("apps"), list):
        return _from_json(data, res["duration_ms"])
    res = run("status")
    return {**parse_status(res["output"]), "route": None, "providers": [], "warnings": [], "release": None,
            "raw": res["output"],
            "duration_ms": res["duration_ms"], "source": "text"}


def _from_json(data: dict, duration_ms: int) -> dict:
    apps = []
    for a in data["apps"]:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            continue
        local = a.get("local") if isinstance(a.get("local"), dict) else None
        apps.append({
            "name": a["name"],
            "label": str(a.get("label") or a["name"]),
            "icon": str(a.get("icon") or ""),
            "up": bool(a.get("up")),
            "port": int(a.get("port") or 0),
            "desc": str(a.get("description") or ""),
            "group": _GROUPS.get(a.get("group"), "other"),
            "self": a["name"] == SELF_APP,
            "capability": a.get("capability") if isinstance(a.get("capability"), str) else None,
            "local": local,
            "https_port": a["https_port"] if isinstance(a.get("https_port"), int) else None,
            "https_setup": str(a.get("https_setup") or ""),
            # <user data root>/<repo>, once the app has saved something there; else "".
            "files": a["files"] if isinstance(a.get("files"), str) else "",
        })
    sw = data.get("boot", data.get("switch"))       # "switch": the field's name before boot
    route = data.get("route") if isinstance(data.get("route"), dict) else None
    # The hosted providers the router card can offer (S-10): name, label, has_key, model.
    providers = [p for p in data.get("providers") or []
                 if isinstance(p, dict) and isinstance(p.get("name"), str)]
    rel = data.get("release") if isinstance(data.get("release"), dict) else {}
    release = None
    if isinstance(rel.get("version"), str) and rel["version"]:
        release = {"version": rel["version"],
                   "commit": rel["commit"] if isinstance(rel.get("commit"), str) else None,
                   "modified": bool(rel.get("modified"))}
    return {"boot": sw.upper() if sw in ("on", "off") else None, "apps": apps,
            "parsed": bool(apps), "route": route, "providers": providers, "release": release,
            "warnings": [w for w in data.get("warnings") or [] if isinstance(w, str)],
            "raw": "", "duration_ms": duration_ms, "source": "json"}


# --- parsing (fallback) -------------------------------------------------------
# `stack status` prints for humans, so this is text-scraping. Used only when the stack has
# no `status --json`. Everything degrades to showing the raw text if a line doesn't match.

_ROW = re.compile(r"^\s+(?P<name>\S+)\s+\[(?P<state>up|down)\s*\]\s+:(?P<port>\d+)\s+(?P<desc>.*?)\s*$")

# Facing names come out of the `stack` script's LABEL array, not a copy kept here — the
# same reason nodes.py reads CUSTOM_NODES from it. Display only: `name` stays the registry
# key, so every target check and every button still acts on what the CLI accepts.
_LABEL_BLOCK = re.compile(r"^declare -A LABEL=\((.*?)^\)", re.S | re.M)
_LABEL_ROW = re.compile(r'^\s*\[([A-Za-z0-9_.-]+)\]="([^"]*)"', re.M)


def labels() -> dict:
    """{registry key: product name} for the built-in apps whose name differs from their key.

    Frontends aren't in that block — their brand lives in their own frontend.json; see
    frontends().
    """
    try:
        block = _LABEL_BLOCK.search(STACK.read_text())
    except OSError:
        return {}
    return dict(_LABEL_ROW.findall(block.group(1))) if block else {}


# Installed frontends, as `stack frontends --json` reports them. Asked of `stack` rather
# than read from the manifests here, so the dashboard can't disagree with the CLI about
# which repos count or which manifest won a clash. Cached like known_apps: it only changes
# when a repo is cloned or its frontend.json edited.
_FRONTENDS: tuple[float, dict] = (0.0, {})


def frontends(force: bool = False) -> dict:
    """{"frontends": [{repo, brand, description, port, icon, dir}], "warnings": [...]}."""
    global _FRONTENDS
    if not force and time.monotonic() - _FRONTENDS[0] < _APPS_TTL and _FRONTENDS[1]:
        return _FRONTENDS[1]
    try:
        data = json.loads(run("frontends")["output"])
    except (StackError, ValueError):
        return {"frontends": [], "warnings": []}
    if not isinstance(data, dict):
        return {"frontends": [], "warnings": []}
    _FRONTENDS = (time.monotonic(), data)
    return data


def catalog() -> dict:
    """The official frontends: {"frontends": [{repo, url, brand, description, icon, port,
    https_port, container, needs, min_stack, installed, dir, official, problems}],
    "warnings": [...]}. Not cached: it is read when the Frontends screen opens, after a job,
    and to check an install request, never polled."""
    try:
        data = json.loads(run("frontend_catalog")["stdout"])
    except (StackError, ValueError):
        return {"frontends": [], "warnings": ["couldn't read the official frontend list"]}
    if not isinstance(data, dict) or not isinstance(data.get("frontends"), list):
        return {"frontends": [], "warnings": ["the official frontend list is malformed"]}
    return data


# "Start at boot:" since 2026-11-19; "AI backend switch:" before, when one switch did both.
_SWITCH = re.compile(r"^(?:Start at boot|AI backend switch):\s*(?P<state>ON|OFF)\b")
_GROUP = re.compile(r"^(?P<group>Backends|Frontends|Control)\b")


def parse_status(output: str) -> dict:
    switch, group, apps = None, None, []
    label = labels()
    icon = {}
    for f in frontends().get("frontends") or []:
        if isinstance(f, dict) and f.get("repo"):
            label[f["repo"]] = f.get("brand") or f["repo"]
            icon[f["repo"]] = f.get("icon") or ""
    for line in output.splitlines():
        if m := _SWITCH.match(line):
            switch = m.group("state")
            continue
        if m := _GROUP.match(line):
            group = m.group("group").lower()
            continue
        if m := _ROW.match(line):
            apps.append({
                "name": m.group("name"),
                "label": label.get(m.group("name"), m.group("name")),
                "icon": icon.get(m.group("name"), ""),
                "up": m.group("state").strip() == "up",
                "port": int(m.group("port")),
                "desc": m.group("desc"),
                "group": group or "other",
                # The UI greys out controls it must not offer rather than failing later.
                "self": m.group("name") == SELF_APP,
            })
    return {"boot": switch, "apps": apps, "parsed": bool(apps)}


_DOCTOR_OK = re.compile(r"^\s+✓\s+(.*)$")
_DOCTOR_WARN = re.compile(r"^\s+!\s+(.*)$")


def parse_doctor(output: str) -> dict:
    ok = [m.group(1) for line in output.splitlines() if (m := _DOCTOR_OK.match(line))]
    warn = [m.group(1) for line in output.splitlines() if (m := _DOCTOR_WARN.match(line))]
    return {"ok": ok, "warnings": warn, "healthy": not warn}


def disk() -> dict:
    """Free space where the models live — the number that decides what you can download."""
    total, used, free = shutil.disk_usage(ECO)
    return {"path": str(ECO), "total": total, "used": used, "free": free}
