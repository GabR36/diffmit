"""Camada git do diffmit: histórico, arquivos de commits e diff do arquivo inteiro."""
import difflib
import os
import re
import subprocess
import tempfile
import time

# no Windows, impede que cada chamada ao git abra uma janela de console
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

WORKTREE = "WORKTREE"
MAX_FILE = 8 * 1024 * 1024
FULL_CONTEXT = "--unified=99999999"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg", ".avif"}
TOKEN = re.compile(r"\w+|\s+|[^\w\s]", re.UNICODE)
HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class GitError(Exception):
    pass


# --------------------------------------------------------------------------- git


class Repo:
    def __init__(self, path):
        p = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                           capture_output=True, **NO_WINDOW)
        if p.returncode != 0:
            raise GitError(f"'{path}' não é um repositório git")
        self.root = p.stdout.decode().strip()
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
        self.empty_tree = self.git("hash-object", "-t", "tree", "--stdin", input=b"").decode().strip()

    def run(self, *args, input=None, cwd=None):
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", "-c", "color.ui=false", *args],
            cwd=cwd or self.root, input=input, capture_output=True, env=self.env, **NO_WINDOW)

    def git(self, *args, input=None, ok=(0,), cwd=None):
        p = self.run(*args, input=input, cwd=cwd)
        if p.returncode not in ok:
            msg = p.stderr.decode("utf-8", "replace").strip()
            raise GitError(msg or f"git {args[0]} falhou ({p.returncode})")
        return p.stdout

    def head(self):
        return self.git("rev-parse", "-q", "--verify", "HEAD", ok=(0, 1, 128)).decode().strip()

    def resolve(self, rev):
        if rev == WORKTREE:
            return WORKTREE
        p = self.run("rev-parse", "-q", "--verify", "--end-of-options", rev + "^{commit}")
        if p.returncode != 0:
            raise GitError(f"commit não encontrado: {rev}")
        return p.stdout.decode().strip()

    def dirty(self):
        out = self.git("status", "--porcelain", "-z", "--untracked-files=normal", ok=(0, 128))
        return bool(out.strip(b"\0"))

    # ---- refs / log

    def refs(self):
        out = self.git("for-each-ref",
                       "--format=%(refname)%1f%(refname:short)%1f%(objectname)%1f%(*objectname)",
                       "refs/heads", "refs/remotes", "refs/tags").decode("utf-8", "replace")
        heads, remotes, tags = [], [], []
        for line in out.splitlines():
            full, short, obj, peeled = line.split("\x1f")
            if full.startswith("refs/remotes/") and full.endswith("/HEAD"):
                continue
            item = {"ref": full, "name": short, "sha": peeled or obj}
            if full.startswith("refs/heads/"):
                heads.append(item)
            elif full.startswith("refs/remotes/"):
                remotes.append(item)
            else:
                tags.append(item)
        current = self.git("symbolic-ref", "-q", "--short", "HEAD", ok=(0, 1, 128)).decode().strip()
        return {
            "root": self.root, "name": os.path.basename(self.root),
            "current": current, "head": self.head(), "dirty": self.dirty(),
            "heads": heads, "remotes": remotes, "tags": tags,
        }

    def log(self, ref, skip, limit, search):
        """Commits de `ref` ('*' = todas as branches). Com `search`, filtra por
        mensagem, autor, e-mail ou hash (sem diferenciar maiúsculas)."""
        fmt = "%H%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%s%x1f%D%x1f%b%x1e"
        args = ["log", "--date-order", f"--format={fmt}"]
        head = self.head()
        if ref == "*":
            args += ["--branches", "--remotes", "--tags"]
            if head:
                args.append("HEAD")
        else:
            if ref == "HEAD" and not head:
                return []
            args += ["--end-of-options", ref]

        if not search:
            out = self.git(args[0], f"--skip={skip}", f"--max-count={limit}", *args[1:])
            return [c for c in map(self._parse_log, out.decode("utf-8", "replace").split("\x1e")) if c]

        needle = search.lower()
        found, matched = [], 0
        proc = subprocess.Popen(["git", "-c", "core.quotepath=off", *args], cwd=self.root, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **NO_WINDOW)
        try:
            buf = b""
            while len(found) < limit:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    recs, buf = [buf], b""
                else:
                    buf += chunk
                    *recs, buf = buf.split(b"\x1e")
                for rec in recs:
                    c = self._parse_log(rec.decode("utf-8", "replace"))
                    if not c:
                        continue
                    hay = "\0".join((c["subject"], c["body"], c["author"], c["email"])).lower()
                    if needle in hay or c["sha"].startswith(needle):
                        if matched >= skip:
                            found.append(c)
                        matched += 1
                        if len(found) >= limit:
                            break
                if not chunk:
                    break
        finally:
            proc.kill()
            proc.wait()
        return found

    @staticmethod
    def _parse_log(rec):
        rec = rec.strip("\n")
        if not rec:
            return None
        h, p, an, ae, at, s, d, body = rec.split("\x1f", 7)
        return {"sha": h, "parents": p.split(), "author": an, "email": ae, "time": int(at),
                "subject": s, "body": body.strip(), "refs": [r.strip() for r in d.split(",") if r.strip()]}

    # ---- commit

    def parents(self, sha):
        if sha == WORKTREE:
            h = self.head()
            return [h] if h else []
        return self.git("rev-list", "--parents", "-n", "1", "--end-of-options", sha).decode().split()[1:]

    def base_of(self, sha, parent):
        ps = self.parents(sha)
        if not ps:
            return self.empty_tree
        return ps[max(0, min(parent, len(ps) - 1))]

    def commit_info(self, sha):
        if sha == WORKTREE:
            return {"sha": WORKTREE, "parents": self.parents(sha), "author": "", "email": "",
                    "time": int(time.time()), "committer": "", "ctime": None, "refs": [],
                    "subject": "Alterações não commitadas", "body": ""}
        out = self.git("show", "-s", "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%cn%x1f%ct%x1f%D%x1f%B",
                       "--end-of-options", sha).decode("utf-8", "replace")
        h, p, an, ae, at, cn, ct, d, msg = out.split("\x1f", 8)
        msg = msg.rstrip("\n")
        subject, _, body = msg.partition("\n")
        return {"sha": h, "parents": p.split(), "author": an, "email": ae, "time": int(at),
                "committer": cn, "ctime": int(ct), "subject": subject, "body": body.strip("\n"),
                "refs": [r.strip() for r in d.split(",") if r.strip()]}

    def files(self, sha, parent):
        base = self.base_of(sha, parent)
        target = [] if sha == WORKTREE else [sha]
        ns = self.git("diff", "--no-color", "--no-ext-diff", "--name-status", "-M", "-z",
                      base, *target, "--").decode("utf-8", "replace").split("\0")
        files, i = {}, 0
        while i < len(ns):
            st = ns[i]
            if not st:
                i += 1
                continue
            if st[0] in "RC":
                old, new = ns[i + 1], ns[i + 2]
                files[new] = {"status": st[0], "path": new, "old": old, "score": st[1:]}
                i += 3
            else:
                files[ns[i + 1]] = {"status": st[0], "path": ns[i + 1], "old": None}
                i += 2

        num = self.git("diff", "--no-color", "--no-ext-diff", "--numstat", "-M", "-z",
                       base, *target, "--").decode("utf-8", "replace").split("\0")
        i = 0
        while i < len(num):
            t = num[i]
            if not t:
                i += 1
                continue
            a, d, rest = t.split("\t", 2)
            if rest == "":
                key = num[i + 2]
                i += 3
            else:
                key = rest
                i += 1
            if key in files:
                files[key]["add"] = None if a == "-" else int(a)
                files[key]["del"] = None if d == "-" else int(d)

        if sha == WORKTREE:
            untracked = self.git("ls-files", "--others", "--exclude-standard", "-z").decode("utf-8", "replace")
            for path in filter(None, untracked.split("\0")):
                data = self.read_worktree(path)
                add = None
                if data is not None and b"\0" not in data[:8000]:
                    add = len(split_lines(data))
                files[path] = {"status": "?", "path": path, "old": None, "add": add, "del": 0}

        return base, sorted(files.values(), key=lambda f: f["path"].lower())

    # ---- conteúdo

    def blob(self, rev, path):
        if not path or rev == self.empty_tree:
            return None
        p = self.run("cat-file", "blob", f"{rev}:{path}")
        return p.stdout if p.returncode == 0 else None

    def read_worktree(self, path):
        full = os.path.realpath(os.path.join(self.root, path))
        if not full.startswith(os.path.realpath(self.root) + os.sep) or not os.path.isfile(full):
            return None
        with open(full, "rb") as fh:
            return fh.read(MAX_FILE + 1)

    def sides(self, sha, parent, path, old_path):
        base = self.base_of(sha, parent)
        old = self.blob(base, old_path or path)
        new = self.read_worktree(path) if sha == WORKTREE else self.blob(sha, path)
        return base, old, new

    def file_diff(self, sha, parent, path, old_path, ignore_ws):
        base, old, new = self.sides(sha, parent, path, old_path)
        res = {"base": base, "old_exists": old is not None, "new_exists": new is not None}
        if (old and len(old) > MAX_FILE) or (new and len(new) > MAX_FILE):
            res["too_large"] = True
            return res
        if (old and b"\0" in old[:8000]) or (new and b"\0" in new[:8000]):
            res["binary"] = True
            res["image"] = os.path.splitext(path)[1].lower() in IMAGE_EXT
            res["old_size"] = len(old) if old is not None else None
            res["new_size"] = len(new) if new is not None else None
            return res
        if os.path.splitext(path)[1].lower() == ".svg":
            res["image"] = True

        old_lines, new_lines = split_lines(old), split_lines(new)
        with tempfile.TemporaryDirectory(prefix="diffmit-") as td:
            with open(os.path.join(td, "a"), "wb") as fh:
                fh.write(old or b"")
            with open(os.path.join(td, "b"), "wb") as fh:
                fh.write(new or b"")
            args = ["diff", "--no-index", "--no-color", "--no-ext-diff", "--diff-algorithm=histogram",
                    FULL_CONTEXT]
            if ignore_ws:
                args.append("-w")
            out = self.git(*args, "--", "a", "b", ok=(0, 1), cwd=td)

        res["old"] = old_lines
        res["new"] = new_lines
        res["rows"] = build_rows(parse_ops(out, len(old_lines), len(new_lines)), old_lines, new_lines)
        return res


# --------------------------------------------------------------------------- diff


def split_lines(data):
    if not data:
        return []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [l[:-1] if l.endswith("\r") else l for l in lines]


def parse_ops(out, n_old, n_new):
    """Converte a saída de `git diff -U<tudo>` em operações ('e'|'d'|'a', i, j)."""
    ops, i, j, in_hunk = [], 0, 0, False
    for line in out.split(b"\n"):
        m = HUNK.match(line)
        if m:
            oi = int(m.group(1)) - (0 if m.group(2) == b"0" else 1)
            nj = int(m.group(3)) - (0 if m.group(4) == b"0" else 1)
            while i < oi and j < nj:
                ops.append(("e", i, j))
                i += 1
                j += 1
            in_hunk = True
            continue
        if not in_hunk or not line:
            continue
        c = line[:1]
        if c == b" ":
            ops.append(("e", i, j))
            i += 1
            j += 1
        elif c == b"-":
            ops.append(("d", i, None))
            i += 1
        elif c == b"+":
            ops.append(("a", None, j))
            j += 1
    while i < n_old and j < n_new:
        ops.append(("e", i, j))
        i += 1
        j += 1
    while i < n_old:
        ops.append(("d", i, None))
        i += 1
    while j < n_new:
        ops.append(("a", None, j))
        j += 1
    return ops


def build_rows(ops, old_lines, new_lines):
    """Alinha remoções e adições lado a lado. Linha: [tipo, i_antigo, j_novo, (realces...)]."""
    rows, k = [], 0
    while k < len(ops):
        if ops[k][0] == "e":
            rows.append(["e", ops[k][1], ops[k][2]])
            k += 1
            continue
        dels, adds = [], []
        while k < len(ops) and ops[k][0] != "e":
            (dels if ops[k][0] == "d" else adds).append(ops[k])
            k += 1
        for t in range(max(len(dels), len(adds))):
            d = dels[t][1] if t < len(dels) else None
            a = adds[t][2] if t < len(adds) else None
            if d is not None and a is not None:
                ra, rb = intraline(old_lines[d], new_lines[a])
                rows.append(["m", d, a, ra, rb])
            elif d is not None:
                rows.append(["d", d, None])
            else:
                rows.append(["a", None, a])
    return rows


def _offsets(tokens):
    out = [0]
    for t in tokens:
        out.append(out[-1] + len(t))
    return out


def _utf16_ranges(s, ranges):
    """Converte índices de code points para unidades UTF-16 (usadas pelo Qt)."""
    if not ranges or all(ord(c) < 0x10000 for c in s):
        return ranges
    pref = [0]
    for c in s:
        pref.append(pref[-1] + (2 if ord(c) > 0xFFFF else 1))
    return [[pref[a], pref[b]] for a, b in ranges]


def intraline(a, b):
    if len(a) + len(b) > 6000:
        return [], []
    ta, tb = TOKEN.findall(a), TOKEN.findall(b)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.ratio() < 0.3:
        return [], []
    oa, ob = _offsets(ta), _offsets(tb)
    ra, rb = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if i2 > i1:
            ra.append([oa[i1], oa[i2]])
        if j2 > j1:
            rb.append([ob[j1], ob[j2]])
    return _utf16_ranges(a, ra), _utf16_ranges(b, rb)
