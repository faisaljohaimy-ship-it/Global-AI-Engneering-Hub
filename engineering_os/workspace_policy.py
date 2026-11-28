"""Read-only preflight for MASTER write scopes on the local host."""

import ctypes
import fcntl
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import string
import struct
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass


class WorkspacePolicyError(ValueError):
    """The proposed scope could not be verified."""


class WorkspaceTaintedError(WorkspacePolicyError):
    """The child ran, then left Git metadata, a link or a special file in its writable root.

    `result` is the governor's run result. Nothing is removed: the operator inspects the tree
    before any host-side Git runs there, and the next launch of that agent is refused.
    """

    def __init__(self, message, result):
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class WorkspaceScope:
    root: pathlib.Path
    branch: str | None
    checkout: pathlib.Path


REPO = re.compile(r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/(?P<repo>[A-Za-z0-9._-]+?)(?:\.git)?/?")
# A remote on GitHub or the local Git proxy, in every spelling Git accepts for one repository
# (recheck-authz F3): any scheme case, user info, a www. or ssh. host in any case with a trailing dot,
# a port, or the scp form [user@]host:path. _repo_id normalises `path` and checks the port.
# Case folding is ASCII only (recheck-release item 2): with Unicode folding the i of github matched U+0131
# (dotless i) and U+0130 (dotted capital I), and the s of ssh. and localhost matched U+017F (long s), so a
# look-alike host normalised to the registered owner/name.
# The user info of a URL holds no / ? # @ \, whitespace or control character (recheck-release-2 N2):
# libcurl and Git end the authority at ? and #, so https://evil.example?@github.com/<owner>/<repo> matched
# while Git contacted evil.example. _repo_id also refuses such an authority outright (URL_AUTHORITY_DELIMITERS).
REMOTE = re.compile(
    r"(?:https?://local_proxy@(?:127\.0\.0\.1|localhost):[0-9]+/git/"
    r"|(?P<scheme>[a-z][a-z0-9+.-]*)://(?:[^/?#@\\\s\x00-\x1f\x7f]*@)?(?P<host>(?:www\.|ssh\.)?github\.com)\.?(?::(?P<port>[0-9]*))?/"
    r"|(?:[^/:\s]*@)?(?:www\.|ssh\.)?github\.com\.?:(?!//))(?P<path>\S+)",
    re.IGNORECASE | re.ASCII,
)
# What precedes a remote's path: scheme, user info, host and port of a URL, or [user@]host of the scp form.
AUTHORITY = re.compile(r"[^/]*://[^/]*|[^/:]*:(?!//)")
# Characters that end or split a URL authority differently for Git, libcurl and this module.
URL_AUTHORITY_DELIMITERS = re.compile(r"[?#\\\s\x00-\x1f\x7f]|@.*@", re.ASCII | re.DOTALL)
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
# Git hands "<user>@<host>" of an ssh-family URL or of the scp form to the ssh client as one argument
# (recheck-remote-2 UR-1). OpenSSH ends the user at the last @, but PuTTY plink, putty and TortoisePlink (Git's plink
# variants) read a leading "telnet:" as a Telnet URL and "<protocol>," as a protocol prefix, and Dropbear's dbclient
# reads "," as a list of hops and runs the earlier hops in a shell ProxyCommand. Such a user part is refused, and so is
# one with a shell metacharacter, a backslash, whitespace or a control character.
SSH_SCHEMES = frozenset({"ssh", "git+ssh", "ssh+git"})
# remote-fixes-3 item 3: @ (a scp user part holding @ leaves the host to the client's own split) and ^ (another hop
# separator of Dropbear's multi-hop syntax) are refused too.
SSH_USER_REFUSED = re.compile(r"^(?i:telnet):|[,;$`|&<>(){}'\"!*\\@^\x00-\x20\x7f]")
# str.splitlines() also ends a line at \x0b, \x0c, \x1c-\x1e, \x85, U+2028 and U+2029, and Git, libcurl and OpenSSH keep
# those characters in a user name and still contact github.com (recheck-remote-2 UR-3). A line-based reader of
# `git remote -v` then sees no registered remote. Git output is split at \n only here (_lines), and a user part of any
# form with a C0 or C1 control character or a Unicode line or paragraph separator is refused.
USER_LINE_BREAKS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
DEFAULT_PORTS = {"https": {"", "443"}, "http": {"", "80"}, "git": {"", "9418"},
                 **{scheme: {"", "22", "443"} for scheme in ("ssh", "git+ssh", "ssh+git")}}  # ssh.github.com:443
# A write scope fetches and pushes over https or ssh only (recheck-remote-2 UR-5). A cleartext http:// or git:// remote
# still names the registered repository (_repo_id, so the router recognises its checkouts), but Git follows an on-path
# redirect of http:// to another host (http.followRedirects=initial) and git:// is unauthenticated; GitHub serves Git
# over neither. The scp form (ssh) and the local Git proxy form (http to the loopback interface) have no scheme group.
WRITE_SCHEMES = frozenset({"https", *SSH_SCHEMES})
BRANCH = re.compile(r"(?:codex|claude)/[A-Za-z0-9][A-Za-z0-9._/-]{0,119}")
REPO_INTENTS = frozenset({"upgrade", "accelerate", "repair", "cinematic"})
AGENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")
ASSIGNMENT_KEYS = frozenset({"path", "intent", "expected_repository", "registered_path"})


def _repo_id(value):
    """`owner/name`, case-folded, of a GitHub or local-proxy remote or of a plain `owner/name`; None otherwise.

    The host, the user info, a default port, the scp or ssh:// form, a `.git` suffix and a trailing
    slash do not change the result. A GitHub remote that is not exactly one owner/name under a known
    scheme and its default port could still be a registered project, so it is refused, never None.
    A host that is not plain ASCII is refused too: it never names the registered project, and IDNA processing
    can map a full-width or other compatibility spelling to github.com (Python's idna codec does), so "not
    GitHub" cannot be assumed either (recheck-release item 2).
    Only ASCII letters are folded, so a non-ASCII owner or name cannot fold into a registered one.
    A URL authority with ? # \\ whitespace, a control character or a second @ is refused (recheck-release-2 N2):
    Git and libcurl end the authority at ? and #, so the host they contact is not the one after the @.
    A host or port with a % is refused (recheck-release-2 N3): libcurl and Git's own ssh:// and git:// parser
    decode it, so github%2ecom reaches github.com and "not GitHub" cannot be assumed.
    An authority (URL or scp) with [ or ] is refused, and so is a % anywhere in the authority of a URL whose scheme
    is not http or https (recheck-remote NEW-1): Git percent-decodes a whole ssh://, git+ssh://, ssh+git:// or git://
    URL before it splits host from path, and unwraps a leading [..] in the host part, so an ssh:// URL whose user
    info is evil.example%2f, and the scp form [evil.example]@github.com:<owner>/<repo>, reach evil.example although
    github.com follows the @.
    The scp form is not percent-decoded by Git, so a % in its user part keeps its meaning.
    The user part of an ssh-family URL or of the scp form may not start with telnet: or hold a comma, a shell
    metacharacter, whitespace or a control character (recheck-remote-2 UR-1, SSH_USER_REFUSED): PuTTY and Dropbear,
    which Git supports as ssh clients, read it as another destination or a command.
    A git:// URL with user info is refused (recheck-remote-2 UR-2): Git never strips it, and resolves (or hands to
    core.gitProxy) the whole "user@host".
    A user part with a C0 or C1 control character, U+2028 or U+2029 is refused (recheck-remote-2 UR-3, USER_LINE_BREAKS).
    """
    if not isinstance(value, str):
        return None
    authority = AUTHORITY.match(value)
    if authority and not authority[0].rpartition("@")[2].isascii():
        raise WorkspacePolicyError("A remote host that is not plain ASCII cannot be ruled out as a look-alike or "
                                   "an IDNA spelling of GitHub; refused.")
    if authority and "://" in authority[0] and URL_AUTHORITY_DELIMITERS.search(authority[0].partition("://")[2]):
        raise WorkspacePolicyError("A remote URL whose authority holds ?, #, a backslash, whitespace or a second @ "
                                   "is split differently by Git and libcurl, so its host is ambiguous; refused.")
    if authority and "%" in authority[0].split("://", 1)[-1].rpartition("@")[2]:
        raise WorkspacePolicyError("A percent-encoded remote host or port is decoded by Git and libcurl and can name "
                                   "GitHub, so it cannot be ruled out as a registered project; refused.")
    if authority and ("[" in authority[0] or "]" in authority[0]):
        raise WorkspacePolicyError("A remote authority with a square bracket is unwrapped by Git's own host parser, "
                                   "which drops what follows the bracket, so its host is ambiguous; refused.")
    if authority and "://" in authority[0]:
        scheme, _, url_authority = authority[0].partition("://")
        if "%" in url_authority and scheme.translate(ASCII_LOWER) not in ("http", "https"):
            raise WorkspacePolicyError("Git percent-decodes a whole ssh:// or git:// remote URL before it splits the "
                                       "host from the path, so a percent sign in its authority makes the host ambiguous; refused.")
        if "@" in url_authority and scheme.translate(ASCII_LOWER) == "git":
            raise WorkspacePolicyError("Git keeps the user info of a git:// remote in the host name it resolves, so the "
                                       "host is not the one after the @; refused.")
    if authority and "@" in authority[0]:
        scheme, _, rest = authority[0].partition("://") if "://" in authority[0] else ("", "", authority[0])
        user = rest.rpartition("@")[0]
        if USER_LINE_BREAKS.search(user):
            raise WorkspacePolicyError("A remote user with a control character or a Unicode line separator is split into "
                                       "several lines by line-based readers of Git's output; refused.")
        if (not scheme or scheme.translate(ASCII_LOWER) in SSH_SCHEMES) and SSH_USER_REFUSED.search(user):
            raise WorkspacePolicyError("An ssh remote user that PuTTY or Dropbear reads as another destination, a protocol "
                                       "or a command makes the host ambiguous; refused.")
    remote = REMOTE.fullmatch(value)
    if remote is None:
        match = REPO.fullmatch(value)
        return f"{match['owner']}/{match['repo']}".casefold() if match and match["repo"].strip(".") else None
    match = REPO.fullmatch(remote["path"].translate(ASCII_LOWER))
    port_ok = remote["host"] is None or (remote["port"] or "") in DEFAULT_PORTS.get(remote["scheme"].lower(), ())
    if not (port_ok and match and match["repo"].strip(".")):
        raise WorkspacePolicyError("A GitHub remote that is not exactly one owner/name repository on its default "
                                   "port cannot be ruled out as a registered project; refused.")
    return f"{match['owner']}/{match['repo']}"


def _plain_path(value):
    if not isinstance(value, (str, os.PathLike)):
        raise WorkspacePolicyError("A workspace path is required.")
    value = os.fspath(value)
    if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
        raise WorkspacePolicyError("A workspace must be a nonempty path without control characters.")
    path = pathlib.Path(value)
    if ".." in path.parts:
        raise WorkspacePolicyError("Workspace path traversal is refused.")
    return _canonical(path.absolute())


def _canonical(path):
    """Reject symbolic links in every component of a known absolute path."""
    if not path.is_absolute():
        raise WorkspacePolicyError("Workspace paths must be absolute after normalization.")
    if path != path.resolve(strict=True):
        raise WorkspacePolicyError("Symlinked workspace paths are refused.")
    return path


def _owned(path, *, file=False, private=False):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    expected = stat.S_ISREG if file else stat.S_ISDIR
    if (not expected(info.st_mode) or info.st_uid != os.geteuid()
            or (mode != 0o700 if private else mode & 0o022)):
        raise WorkspacePolicyError("Workspace and its Git identity must be owned and protected from other users.")
    if file and info.st_nlink != 1:
        raise WorkspacePolicyError("Hard-linked Git identity files are refused.")
    return info


def _read_pointer(path, *, prefix=""):
    _owned(path, file=True)
    with path.open("rb") as stream:
        data = stream.read(4097)
    if len(data) > 4096:
        raise WorkspacePolicyError("Git worktree identity pointer is too long.")
    value = data.decode("utf-8").rstrip("\n")
    if not value.startswith(prefix) or any(ord(char) < 32 for char in value):
        raise WorkspacePolicyError("Invalid Git worktree identity pointer.")
    value = value[len(prefix):]
    if not value:
        raise WorkspacePolicyError("Empty Git worktree identity pointer.")
    return _canonical(pathlib.Path(os.path.abspath(path.parent / value)))


def _git_checkout_marker(directory):
    marker = directory / ".git"
    return marker.is_symlink() or marker.is_file() or (marker.is_dir() and any(marker.iterdir()))


def _bare_repository(directory):
    return (directory / "HEAD").is_file() and (directory / "objects").is_dir() and (directory / "refs").is_dir()


def _new_workspace(path, *, initial=True):
    _owned(path, private=True)
    if any(_git_checkout_marker(directory) or _bare_repository(directory) for directory in (path, *path.parents)):
        raise WorkspacePolicyError("A new build workspace must be outside existing Git repositories.")
    if initial and any(path.iterdir()):
        raise WorkspacePolicyError("A new build workspace must be empty.")
    return WorkspaceScope(path, None, path)


# Every checkout Git call runs offline: a partial-clone lazy fetch would start the transport (and the
# upload-pack, ssh or remote-helper program) that the checkout's own config names. GIT_ALLOW_PROTOCOL set to
# an empty list overrides any protocol.<name>.allow in that config; GIT_NO_LAZY_FETCH is honoured by Git
# releases that carry it (2.43.0-1ubuntu7.4 here does; the --no-lazy-fetch option it lacks is not used).
GIT_FLAGS = ("--no-pager", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
             "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never")
GIT_OFFLINE_ENV = {"GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
# Canonical config names (section and key lower case) that name a program, a hook, a fetch source or a
# protocol policy. extensions.worktreeConfig and extensions.objectFormat are the only repository
# extensions a write scope accepts; extensions.partialClone and remote.<x>.promisor or
# .partialCloneFilter make object lookups fetch. The remote name may be empty or absent: Git also reads
# [remote ""] (remote..promisor, remote..uploadpack) and [remote] (remote.promisor) (recheck-remote NEW-3).
# http.* (proxy, TLS verification and CA, extra headers), remote.<x>.proxy, credential.* and core.askPass are refused
# too (recheck-remote-2 C1): with them a plain push from the worktree goes through a proxy that reads it, or runs a
# program at GitHub's authentication challenge. build_engine._git refused them on top of this list already.
DENIED_CONFIG = re.compile(
    r"(include|includeif|url|filter|protocol|credential|http)\..*|core\.(hookspath|sshcommand|gitproxy|askpass)"
    r"|remote\.(?:.*\.)?(promisor|partialclonefilter|uploadpack|receivepack|vcs|proxy)"
    r"|extensions\.(?!(worktreeconfig|objectformat)$).*",
    re.DOTALL,
)
# remote-fixes-3 item 1: a plain `git push` from the agent's branch follows remote.<x>.push refspecs (":refs/heads/main"
# deleted the registered default branch, "+HEAD:refs/heads/main" overwrote it), remote.<x>.mirror (every local ref,
# deletions included, force-pushed) and push.default matching/upstream/tracking/nothing (local main, or the branch's
# upstream, instead of the branch of the same name). Any remote name, a URL or none (remote..push) is refused.
PUSH_CONFIG = re.compile(r"remote\.(?:.*\.)?(push|mirror)", re.DOTALL)
PUSH_DEFAULTS = frozenset({"simple", "current"})
# remote-fixes-3 item 2: settings that run a program during the agent's own Git commands in the worktree (commit,
# rebase, diff, merge, status, log --show-signature, interpret-trailers, config-based hooks). core.hooksPath,
# core.sshCommand, core.gitProxy, core.askPass and credential.* are in DENIED_CONFIG; core.fsmonitor is refused unless
# it is a Git false (FALSE_VALUES), because a path or command value is run as a hook and true starts a daemon.
PROGRAM_CONFIG = re.compile(
    r"core\.(editor|pager|alternaterefscommand)|sequence\.editor|interactive\.difffilter"
    r"|gpg\.(?:.*\.)?program|gpg\.ssh\.defaultkeycommand|diff\.external|diff\..*\.(textconv|command)"
    r"|merge\..*\.driver|(diff|merge)tool\..*\.(cmd|path)|uploadpack\.packobjectshook"
    r"|trailer\..*\.(command|cmd)|hook\..*|alias\..*|sendemail\..*|browser\..*|web\.browser",
    re.DOTALL,
)
FALSE_VALUES = frozenset({"false", "no", "off", "0", ""})
BOOLEAN_VALUES = FALSE_VALUES | {"true", "yes", "on", "1"}


def _runs_program(key, value):
    """True when this entry names a program Git runs: a PROGRAM_CONFIG name, a non-false core.fsmonitor, a pager.<cmd>
    that is not a boolean, or a submodule.<name>.update of the !command form."""
    if PROGRAM_CONFIG.fullmatch(key):
        return True
    folded = None if value is None else value.translate(ASCII_LOWER)
    if key == "core.fsmonitor":
        return folded not in FALSE_VALUES
    if key.startswith("pager."):
        return folded is not None and folded not in BOOLEAN_VALUES
    return key.startswith("submodule.") and key.endswith(".update") and (value or "").lstrip().startswith("!")


def _refused_config(key, value):
    """The refusal message for one `git config --list` entry of a write worktree, or None. `value` is None for a
    key written without `=`, which Git reads as true. Keys are canonical (section and name in lower case)."""
    if DENIED_CONFIG.fullmatch(key):
        return ("Git includes, URL rewrites, filters and hooks, remote programs, partial-clone and protocol settings, "
                "and HTTP, proxy and credential settings are refused for write scopes.")
    if PUSH_CONFIG.fullmatch(key) or (key == "push.default" and value not in PUSH_DEFAULTS):
        return ("Push refspecs, mirror remotes and a push.default other than simple or current can push to or delete "
                "another branch of the registered repository; refused for write scopes.")
    if _runs_program(key, value):
        return ("Editors, pagers, signing, diff, merge and trailer programs, config hooks, aliases and an fsmonitor run "
                "during the agent's own Git commands; refused for write scopes.")
    return None


def _config_entries(output):
    """(key, value) pairs of `git config --list --null`; value is None for a key without a value."""
    for entry in output.split("\0"):
        if entry:
            key, newline, value = entry.partition("\n")
            yield key, value if newline else None


def _git(path, *args, absent=False):
    executable = shutil.which("git", path=os.defpath)
    if executable is None:
        raise WorkspacePolicyError("Local Git is unavailable for workspace verification.")
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0", **GIT_OFFLINE_ENV}
    result = subprocess.run(
        [executable, GIT_FLAGS[0], "-C", str(path), *GIT_FLAGS[1:], *args],
        capture_output=True, text=True, encoding="utf-8", timeout=10, check=False, env=env,
    )
    if absent and result.returncode == 1 and not result.stdout:
        return ""
    if result.returncode:
        raise WorkspacePolicyError("Git could not verify the proposed workspace.")
    return result.stdout


def _lines(output):
    """Lines of Git's output, split at \\n only: str.splitlines() also splits names and URLs (USER_LINE_BREAKS)."""
    return output.removesuffix("\n").split("\n") if output else []


def _write_transport(url):
    """True when a remote that matches REMOTE uses a transport a write scope may fetch and push over (WRITE_SCHEMES)."""
    remote = REMOTE.fullmatch(url)
    return remote is not None and (remote["scheme"] is None or remote["scheme"].translate(ASCII_LOWER) in WRITE_SCHEMES)


def _registry_scope(path, registered_path):
    if registered_path is None:
        return path
    if not isinstance(registered_path, str) or not registered_path or "\\" in registered_path:
        raise WorkspacePolicyError("The registered project path must be relative and explicit.")
    parts = registered_path.split("/")
    if any(part in {"", ".", "..", ".git"} or any(ord(char) < 32 for char in part) for part in parts):
        raise WorkspacePolicyError("The registered project path is unsafe.")
    root = path
    for part in parts:
        root = _plain_path(root / part)
        _owned(root)
        if _git_checkout_marker(root) or _bare_repository(root):
            raise WorkspacePolicyError("The registered scope is itself a nested repository.")
    return root


def _linked_git_identity(path):
    marker = path / ".git"
    if not marker.is_file():
        raise WorkspacePolicyError("Use the exact root of a dedicated linked Git worktree.")
    metadata = _read_pointer(marker, prefix="gitdir: ")
    common = _read_pointer(metadata / "commondir")
    _owned(metadata)
    _owned(common)
    if metadata.parent != common / "worktrees" or _read_pointer(metadata / "gitdir") != marker:
        raise WorkspacePolicyError("Git's linked worktree registration does not match this checkout.")
    for config in (common / "config", metadata / "config.worktree"):
        if config.exists() or config.is_symlink():
            _owned(config, file=True)
            entries = _git(pathlib.Path("/"), "config", "--file", str(config), "--no-includes", "--null", "--list")
            for key, value in _config_entries(entries):
                message = _refused_config(key, value)
                if message:
                    raise WorkspacePolicyError(message)
    actual = _lines(_git(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir",
                         "--git-common-dir"))
    if actual != [str(path), str(metadata), str(common)]:
        raise WorkspacePolicyError("Git reported a different checkout or worktree identity.")
    return common


# A plain `git push` goes to branch.<b>.pushRemote, else remote.pushDefault, else branch.<b>.remote, else
# origin, and each may name another remote or be a URL (recheck-remote NOTE-1). Canonical config names.
PUSH_TARGET = re.compile(r"remote\.pushdefault|branch\.(?:.*\.)?(pushremote|remote)", re.DOTALL)


def _push_targets_are_origin(path, common, expected):
    """Refuse a worktree whose push may leave the registered repository through a remote other than origin."""
    for entry in _git(path, "config", "--list", "--null").split("\0"):
        key, _, value = entry.partition("\n")
        target = PUSH_TARGET.fullmatch(key)
        if target and value != "origin" and not (target[1] == "remote" and value == "."):
            raise WorkspacePolicyError("remote.pushDefault and every branch's pushRemote and remote must name origin "
                                       "in a write worktree.")
    # Git also reads a remote named in a push from a legacy file in the common directory; `git remote` omits them.
    for legacy in (common / "remotes", common / "branches"):
        if legacy.is_symlink() or (legacy.exists() and (not legacy.is_dir() or any(legacy.iterdir()))):
            raise WorkspacePolicyError("A write worktree may not hold legacy remote definitions "
                                       "(.git/remotes, .git/branches).")
    for name in _lines(_git(path, "remote")):
        if name == "origin":
            continue
        for args in (("--all",), ("--push", "--all")):
            urls = _lines(_git(path, "remote", "get-url", *args, name))
            if not urls or any(not REMOTE.fullmatch(url) or _repo_id(url) != expected or not _write_transport(url)
                               for url in urls):
                raise WorkspacePolicyError("Every other remote of a write worktree must be the registered repository "
                                           "over https or ssh.")


def _linked_workspace(path, expected_repository, registered_path, require_clean):
    expected = _repo_id(expected_repository)
    if expected is None:
        raise WorkspacePolicyError("The expected repository must be registered before requesting writes.")
    _owned(path)
    common = _linked_git_identity(path)
    branch = _git(path, "symbolic-ref", "--quiet", "HEAD").removeprefix("refs/heads/").strip()
    if not BRANCH.fullmatch(branch) or any(part in {"", ".", ".."} for part in branch.split("/")):
        raise WorkspacePolicyError("Use an isolated codex/ or claude/ branch for the linked worktree.")
    # The origin is checked before any command that reads objects (rev-parse --verify, status).
    for args in [("remote", "get-url", "--all", "origin"), ("remote", "get-url", "--push", "--all", "origin")]:
        urls = _lines(_git(path, *args))
        if len(urls) != 1 or not REMOTE.fullmatch(urls[0]) or _repo_id(urls[0]) != expected:
            raise WorkspacePolicyError("The worktree must have a single matching registered fetch and push origin.")
        if not _write_transport(urls[0]):
            raise WorkspacePolicyError("A write worktree fetches and pushes over https or ssh only: Git follows a redirect "
                                       "of a cleartext http:// origin to another host, and git:// is unauthenticated.")
    default = _git(path, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", absent=True).strip()
    if not default.startswith("refs/remotes/origin/") or default == "refs/remotes/origin/HEAD":
        raise WorkspacePolicyError("The locally recorded origin default branch must be verified before writes.")
    _git(path, "rev-parse", "--verify", f"{default}^{{commit}}")
    if default == f"refs/remotes/origin/{branch}":
        raise WorkspacePolicyError("The repository default branch is not a write workspace.")
    # Push destinations are config only: the offline reads above never contact them.
    _push_targets_are_origin(path, common, expected)
    worktrees = _git(path, "worktree", "list", "--porcelain", "-z").split("\0\0")
    participants = [row.split("\0") for row in worktrees if row]
    matches = [row for row in participants if f"branch refs/heads/{branch}" in row]
    if len(matches) != 1 or matches[0][0] != f"worktree {path}" or common.is_relative_to(path):
        raise WorkspacePolicyError("The branch is not exclusively checked out in this isolated worktree.")
    if require_clean and _git(path, "status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=all"):
        raise WorkspacePolicyError("Use a clean dedicated worktree before requesting write permission.")
    root = _registry_scope(path, registered_path)
    _owned(root, private=True)
    return WorkspaceScope(root, branch, path)


def validate_workspace(path, *, intent, expected_repository=None, registered_path=None, require_clean=True):
    """Inspect one proposed MASTER write scope without creating or changing files.

    A successful result binds the path in a trusted grant. Only the executing
    sandbox or host can enforce that grant against changes.
    """
    try:
        if type(require_clean) is not bool:
            raise WorkspacePolicyError("Workspace cleanliness verification must be a boolean.")
        requested = _plain_path(path)
        if intent == "build":
            return _new_workspace(requested)
        if intent in REPO_INTENTS:
            return _linked_workspace(requested, expected_repository, registered_path, require_clean)
        raise WorkspacePolicyError("This command does not have a workspace write scope.")
    except WorkspacePolicyError:
        raise
    except (OSError, UnicodeError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        raise WorkspacePolicyError("Workspace or Git identity could not be verified.") from error


# Git treats a directory as a repository when it holds HEAD and either objects/ and refs/ or a
# commondir file (setup.c is_git_directory); any of these next to HEAD is refused.
GIT_DIRECTORY_SIGNS = frozenset({"objects", "refs", "commondir"})


def _writable_tree(scope):
    """Do not mount aliases to other files or a second Git repository as writable."""
    root = scope.root
    identity = _owned(root, private=True)
    dirs = [root]
    inspected = 0

    def refuse(message, path):
        raise WorkspacePolicyError(f"{message} ({ascii(str(path.relative_to(root)))[1:-1] or '.'})")

    while dirs:
        directory = dirs.pop()
        names = set()
        with os.scandir(directory) as entries:
            for entry in entries:
                inspected += 1
                if inspected > 100_000:
                    raise WorkspacePolicyError("Workspace exceeds the bounded writable file inventory.")
                path = pathlib.Path(entry.path)
                info = entry.stat(follow_symlinks=False)
                names.add(entry.name.casefold())
                if (scope.branch is not None and path == scope.checkout / ".git"
                        and stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                    continue  # The strict governor overlays the linked metadata pointer read-only.
                if entry.name.casefold() == ".git" or info.st_uid != os.geteuid() or info.st_dev != identity.st_dev:
                    refuse("Nested Git metadata, foreign files and nested filesystems are refused.", path)
                if stat.S_ISDIR(info.st_mode):
                    dirs.append(path)
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    refuse("Writable workspaces cannot contain symlinks, hard links or special files.", path)
        if "head" in names and names & GIT_DIRECTORY_SIGNS:
            refuse("A directory shaped like a Git repository is refused in a writable workspace.", directory)
    return identity.st_dev, identity.st_ino


def _relaunch_scope(settings):
    """The full identity check of a workspace that already holds its agent's own work."""
    if settings["intent"] != "build":
        return validate_workspace(**{**settings, "require_clean": False})
    try:
        return _new_workspace(_plain_path(settings["path"]), initial=False)
    except WorkspacePolicyError:
        raise
    except (OSError, UnicodeError, ValueError) as error:
        raise WorkspacePolicyError("Workspace or Git identity could not be verified.") from error


def _peer_scope(settings):
    """Canonical private roots of an assignment that is not launched now: no Git and no content walk."""
    try:
        path = _plain_path(settings["path"])
        if settings["intent"] == "build":
            return WorkspaceScope(path, None, path), _owned(path, private=True)
        if settings["intent"] not in REPO_INTENTS:
            raise WorkspacePolicyError("This command does not have a workspace write scope.")
        _owned(path)
        marker = path / ".git"
        if marker.is_symlink() or not marker.is_file():
            raise WorkspacePolicyError("Use the exact root of a dedicated linked Git worktree.")
        root = _registry_scope(path, settings.get("registered_path"))
        return WorkspaceScope(root, None, path), _owned(root, private=True)
    except WorkspacePolicyError:
        raise
    except (OSError, UnicodeError, ValueError) as error:
        raise WorkspacePolicyError("Workspace or Git identity could not be verified.") from error


LAUNCH_SCHEMA = "gaie-workspace-launches/v1"
LAUNCH_LIMIT = 256 * 1024
# Inode numbers are reused: a directory deleted and re-created at the same path got the same (device, inode)
# on ext4 (recheck-isolation-2 item 2). A launch record also binds what re-creation changes, the inode
# generation (FS_IOC_GETVERSION) and the birth time (statx), and a relaunch is refused where neither is reported.
FS_IOC_GETVERSION = 0x80000000 | struct.calcsize("l") << 16 | ord("v") << 8 | 1  # _IOR('v', 1, long)
STATX_BTIME = 0x800
AT_EMPTY_PATH = 0x1000


def _birth_ns(descriptor, info):
    """Birth time in nanoseconds of the open file `descriptor` (statx, else st_birthtime), or None."""
    try:
        statx = ctypes.CDLL(None, use_errno=True).statx
    except (AttributeError, OSError):
        statx = None
    if statx is not None:
        statx.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
        buffer = ctypes.create_string_buffer(256)  # struct statx: stx_mask at 0, stx_btime at 80
        if statx(descriptor, b"", AT_EMPTY_PATH, STATX_BTIME, buffer) == 0 and \
                struct.unpack_from("=I", buffer)[0] & STATX_BTIME:
            seconds, nanoseconds = struct.unpack_from("=qI", buffer, 80)
            return seconds * 1_000_000_000 + nanoseconds
    birth = getattr(info, "st_birthtime", None)
    return None if birth is None else round(birth * 1_000_000_000)


def _recreation_identity(root, identity):
    """{"generation", "birth_ns"} of the workspace root whose (device, inode) is `identity`, read from one
    descriptor opened without following a link; either value is None where the filesystem does not report it."""
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as error:
        raise WorkspacePolicyError("Workspace or Git identity could not be verified.") from error
    try:
        info = os.fstat(descriptor)
        if (info.st_dev, info.st_ino) != tuple(identity):
            raise WorkspacePolicyError("The assigned workspace changed identity.")
        try:
            buffer = fcntl.ioctl(descriptor, FS_IOC_GETVERSION, bytes(struct.calcsize("l")))
            generation = struct.unpack_from("=I", buffer)[0]  # the kernel writes an int
        except OSError:
            generation = None
        return {"generation": generation, "birth_ns": _birth_ns(descriptor, info)}
    finally:
        os.close(descriptor)


def _assignment_digest(agent, settings):
    """SHA-256 of one agent's canonical assignment (the workspace path after validation)."""
    canonical = {key: os.fspath(value) if isinstance(value, os.PathLike) else value for key, value in settings.items()}
    text = json.dumps({"agent": agent, "assignment": canonical}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _launches(state, *, record=None, identities=False):
    """The operator's private launch records {agent: {device, inode, assignment_sha256}}; with `record`
    (agent, entry, recreation identity), store that entry, and under "identities" the root's
    {generation, birth_ns}, under an exclusive lock first. identities=True returns (records, identities).
    The file is created 0600 in an existing caller-owned directory that other users cannot write; a
    missing file holds no records."""
    try:
        state = pathlib.Path(os.fspath(state))
        parent = _plain_path(state.parent)
        try:
            _owned(parent)
        except WorkspacePolicyError:
            raise WorkspacePolicyError("The launch record must lie in an operator-owned directory closed to "
                                       "other users.") from None
        flags = os.O_NOFOLLOW | os.O_CLOEXEC | (os.O_RDWR | os.O_CREAT if record else os.O_RDONLY)
        try:
            fd = os.open(parent / state.name, flags, 0o600)
        except FileNotFoundError:
            return ({}, {}) if identities else {}
        with os.fdopen(fd, "r+b" if record else "rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX if record else fcntl.LOCK_SH)
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) & 0o077):
                raise WorkspacePolicyError("The launch record must be a private regular file of the operator.")
            data = handle.read(LAUNCH_LIMIT + 1)
            if len(data) > LAUNCH_LIMIT:
                raise WorkspacePolicyError("The launch record exceeds its size limit.")
            document = json.loads(data) if data else {"schema": LAUNCH_SCHEMA, "launches": {}}
            if (not isinstance(document, dict) or document.get("schema") != LAUNCH_SCHEMA
                    or not isinstance(document.get("launches"), dict)
                    or not isinstance(document.setdefault("identities", {}), dict)):
                raise WorkspacePolicyError("The launch record is not a workspace launch record.")
            if record:
                agent, entry, identity = record
                document["launches"][agent] = entry
                document["identities"][agent] = identity
                handle.seek(0)
                handle.truncate()
                handle.write(json.dumps(document, sort_keys=True, indent=1).encode("utf-8") + b"\n")
                handle.flush()
                os.fsync(handle.fileno())
            return (document["launches"], document["identities"]) if identities else document["launches"]
    except WorkspacePolicyError:
        raise
    except (OSError, UnicodeError, ValueError) as error:
        raise WorkspacePolicyError("The private launch record could not be read or written.") from error


class WorkspaceSupervisor:
    """Give an authenticated local dispatcher one isolated write root per assigned agent.

    Construct with trusted bindings. The dispatcher, rather than a worker payload,
    supplies the caller's agent ID. Use a single active assignment registry per
    dispatcher. The checker neither authenticates host sessions nor coordinates
    assignments made by other processes.

    By default every assignment is validated as fresh (empty build directory, clean
    worktree). With `selected`, only that agent is validated in full and can run:
    fresh, or with relaunch=True as a workspace that already holds its own work. The
    other assignments are checked only for canonical, private and independent roots,
    so one agent's writes never lock out another.

    `state` is the operator's private launch record file. Each fresh run records the
    agent's workspace identity (device, inode), the root's inode generation and birth
    time (which change when a directory is deleted and re-created at the same path,
    where the inode number can be reused) and the assignment digest there. A relaunch
    is accepted only for that recorded identity and digest, so --relaunch cannot turn
    a never-launched or re-created private directory into a writable scope; it is
    refused on a filesystem that reports neither the generation nor the birth time.
    """

    def __init__(self, assignments, *, selected=None, relaunch=False, state=None):
        if not isinstance(assignments, Mapping) or not 1 <= len(assignments) <= 20:
            raise WorkspacePolicyError("Supply one to twenty explicit agent workspace assignments.")
        if type(relaunch) is not bool or (relaunch and selected is None):
            raise WorkspacePolicyError("A relaunch names exactly one selected agent.")
        if relaunch and state is None:
            raise WorkspacePolicyError("A relaunch needs the private record of an earlier fresh launch.")
        self._state, self._fresh = state, not relaunch
        if selected is not None and (not isinstance(selected, str) or selected not in assignments):
            raise WorkspacePolicyError("The agent has no assigned write workspace.")
        self._assignments = {}
        seen = []
        for agent, settings in assignments.items():
            if not isinstance(agent, str) or not AGENT_ID.fullmatch(agent):
                raise WorkspacePolicyError("An assigned agent needs a valid local ID.")
            if (not isinstance(settings, Mapping) or not {"path", "intent"} <= settings.keys()
                    or not settings.keys() <= ASSIGNMENT_KEYS):
                raise WorkspacePolicyError("Assignments require path and intent and can include the registered target.")
            settings = dict(settings)
            if selected is None or agent == selected:
                scope = _relaunch_scope(settings) if relaunch else validate_workspace(**settings)
                identity = _writable_tree(scope)
            else:
                scope, info = _peer_scope(settings)
                identity = info.st_dev, info.st_ino
            for other, other_identity in seen:
                if (identity == other_identity or scope.checkout == other.checkout or scope.root.is_relative_to(other.root)
                        or other.root.is_relative_to(scope.root)):
                    raise WorkspacePolicyError("An agent workspace must be independent of all other assignments.")
            seen.append((scope, identity))
            if selected is None or agent == selected:
                settings["path"] = scope.checkout
                self._assignments[agent] = (scope, identity, settings)
        if relaunch:
            scope, identity, settings = self._assignments[selected]
            current = _recreation_identity(scope.root, identity)
            if current["generation"] is None and current["birth_ns"] is None:
                raise WorkspacePolicyError("This filesystem reports neither an inode generation nor a birth time "
                                           "for the workspace, so a directory re-created at the same path cannot "
                                           "be told from the launched one; a relaunch is refused here.")
            expected = {"device": identity[0], "inode": identity[1],
                        "assignment_sha256": _assignment_digest(selected, settings)}
            records, identities = _launches(state, identities=True)
            if records.get(selected) != expected or identities.get(selected) != current:
                raise WorkspacePolicyError("A relaunch needs a recorded fresh launch of this exact workspace and "
                                           "assignment; launch it fresh first.")

    def run(self, agent, cmd, *, timeout):
        from . import governor

        if not isinstance(agent, str) or agent not in self._assignments:
            raise WorkspacePolicyError("The agent has no assigned write workspace.")
        assignment, identity, settings = self._assignments[agent]
        candidate = _plain_path(assignment.checkout)
        if settings["intent"] == "build":
            current = _new_workspace(candidate, initial=False)
        else:
            current = validate_workspace(**{**settings, "require_clean": False})
        if current != assignment or _writable_tree(current) != identity:
            raise WorkspacePolicyError("The assigned workspace changed identity.")
        if self._fresh and self._state is not None:  # what a later relaunch of this agent is bound to
            _launches(self._state, record=(agent, {"device": identity[0], "inode": identity[1],
                                                   "assignment_sha256": _assignment_digest(agent, settings)},
                                           _recreation_identity(current.root, identity)))
        result = governor.sandbox_run(
            cmd, cwd=current.root, timeout=timeout, network=False, env_allow=(),
            allowed_paths=(current.root,), require_fs_isolation=True,
        )
        if result.get("fs_isolated") is not True or result.get("network_isolated") is not True:
            raise WorkspacePolicyError("The workspace launch did not establish the required isolation.")
        # Only an existing .git pointer is overlaid read-only: re-inspect what the child left, because
        # host-side Git there would run a planted core.fsmonitor, hook or filter outside the sandbox.
        try:
            after = _writable_tree(current)
        except (WorkspacePolicyError, OSError) as error:
            raise WorkspaceTaintedError(f"The run is failed: its workspace now holds content that is unsafe for "
                                        f"host-side Git; inspect it before running Git there. {error}", result) from error
        if after != identity:
            raise WorkspaceTaintedError("The run is failed: the assigned workspace changed identity.", result)
        return result
