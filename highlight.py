"""Realce de sintaxe do diffmit (via Pygments, opcional).

`line_spans(path, lines)` devolve, para cada linha, uma lista de (início, tamanho, cor, itálico)
com posições em unidades UTF-16 (as que o Qt usa), ou None se não houver realce disponível.
"""
try:
    from pygments import token as T
    from pygments.lexers import get_lexer_for_filename, guess_lexer
    from pygments.util import ClassNotFound
    AVAILABLE = True
except ImportError:  # Pygments não instalado: sem realce
    AVAILABLE = False

MAX_LINES = 40000
MAX_CHARS = 4 * 1024 * 1024

if AVAILABLE:
    # cores no estilo VS Code "Dark+"
    STYLE = {
        T.Comment: ("#6a9955", True),
        T.Comment.Preproc: ("#c586c0", False),
        T.Comment.PreprocFile: ("#ce9178", False),
        T.Keyword: ("#569cd6", False),
        T.Keyword.Namespace: ("#c586c0", False),
        T.Keyword.Type: ("#4ec9b0", False),
        T.Keyword.Constant: ("#569cd6", False),
        T.Name.Builtin: ("#4ec9b0", False),
        T.Name.Builtin.Pseudo: ("#569cd6", False),
        T.Name.Function: ("#dcdcaa", False),
        T.Name.Function.Magic: ("#dcdcaa", False),
        T.Name.Class: ("#4ec9b0", False),
        T.Name.Namespace: ("#4ec9b0", False),
        T.Name.Decorator: ("#dcdcaa", False),
        T.Name.Exception: ("#4ec9b0", False),
        T.Name.Constant: ("#4fc1ff", False),
        T.Name.Variable: ("#9cdcfe", False),
        T.Name.Attribute: ("#9cdcfe", False),
        T.Name.Tag: ("#569cd6", False),
        T.Name.Label: ("#c8c8c8", False),
        T.Name.Entity: ("#569cd6", False),
        T.String: ("#ce9178", False),
        T.String.Doc: ("#6a9955", True),
        T.String.Escape: ("#d7ba7d", False),
        T.String.Interpol: ("#569cd6", False),
        T.String.Regex: ("#d16969", False),
        T.String.Affix: ("#569cd6", False),
        T.Number: ("#b5cea8", False),
        T.Operator.Word: ("#569cd6", False),
        T.Generic.Heading: ("#569cd6", False),
        T.Generic.Subheading: ("#569cd6", False),
        T.Generic.Deleted: ("#f14c4c", False),
        T.Generic.Inserted: ("#73c991", False),
        T.Generic.Emph: ("#d4d4d4", True),
        T.Generic.Strong: ("#d4d4d4", False),
    }


def _style_for(ttype, cache):
    if ttype in cache:
        return cache[ttype]
    t, res = ttype, None
    while t is not None:
        if t in STYLE:
            res = STYLE[t]
            break
        t = t.parent
    cache[ttype] = res
    return res


def _lexer(path, sample):
    opts = {"stripnl": False, "stripall": False, "ensurenl": True, "tabsize": 0}
    try:
        return get_lexer_for_filename(path, sample, **opts)
    except ClassNotFound:
        pass
    if sample.startswith("#!") or sample.startswith("<?xml") or sample.lstrip().startswith("<!DOCTYPE"):
        try:
            return guess_lexer(sample, **opts)
        except ClassNotFound:
            pass
    return None


def line_spans(path, lines):
    if not AVAILABLE or not lines or len(lines) > MAX_LINES:
        return None
    text = "\n".join(lines) + "\n"
    if len(text) > MAX_CHARS:
        return None
    lexer = _lexer(path, text[:4096])
    if lexer is None:
        return None
    spans = [[] for _ in lines]
    cache = {}
    row, col = 0, 0       # col em unidades UTF-16
    try:
        for ttype, value in lexer.get_tokens(text):
            style = _style_for(ttype, cache)
            parts = value.split("\n")
            for k, part in enumerate(parts):
                if k:
                    row, col = row + 1, 0
                if not part:
                    continue
                n = len(part.encode("utf-16-le")) // 2
                if style and row < len(spans):
                    spans[row].append((col, n, style[0], style[1]))
                col += n
    except Exception:  # noqa: BLE001 — um lexer com defeito não deve derrubar o diff
        return None
    return spans
