"""The fair-price formula, open to the people who know the market.

Dure's standard baseline (dure/price_engine.py) is a state-space estimate. An economist working with the market can
(1) change its weights (how fast the market moves, how much a buyer's stated price counts, how strongly supply and
demand lean the price) and (2) write the final formula themselves, from variables Dure holds as data.

The formula is ordinary arithmetic on named variables, e.g.

    kalman^(1 - w_buyers) * buyers^w_buyers * (1 + clip(-beta * pressure, -cap, cap))

It is parsed into a small tree and checked against a whitelist: numbers, the variables below, parameters the
economist names, + - * / ^, comparisons inside "a if cond else b", and a few functions. Nothing else is accepted (no
attribute access, no indexing, no strings, no lambdas), and it is never handed to Python's eval. The same tree is
turned into LaTeX for the page.

A formula never sets the price. The auction does. The formula sets the baseline that guides farmers' expectations,
the opening price and the reserve. A result outside $0.20-25/kg, or one that cannot be worked out (a variable with
no data this week), falls back to Dure's standard estimate and says so.
"""
from __future__ import annotations

import ast
import math
import re

MAX_LEN = 400
MAX_NODES = 160
MAX_DEPTH = 24
LOW, HIGH = 0.2, 25.0

STANDARD = "kalman^(1 - w_buyers) * buyers^w_buyers * (1 + clip(-beta * pressure, -cap, cap))"

# name -> (LaTeX symbol, what it is, unit). Per grade g unless it says otherwise.
VARS: dict[str, tuple[str, str, str]] = {
    "kalman":    (r"L_g",              "Market level for this grade: the Kalman filter's estimate from past auctions, through the grade ladder", "$/kg"),
    "buyers":    (r"B_g",              "This week's buyers: median top price they stated for this grade, shaded by how far results usually land below it", "$/kg"),
    "buyers_top": (r"B^{top}_g",       "This week's buyers' median stated top price, not shaded", "$/kg"),
    "w_buyers":  (r"\omega_g",         "Weight of this week's buyers against the market level (by precision, 0 when nobody answered)", "0-1"),
    "supply":    (r"S_g",              "Coffee offered this week in this grade", "kg"),
    "demand":    (r"D_g",              "Coffee asked for this week in this grade, plus its share of any-grade requests", "kg"),
    "pressure":  (r"\pi_g",            "log2(supply / demand); 0 when either is missing. Positive means more coffee than buyers want", ""),
    "beta":      (r"\beta",            "Elasticity: how much one doubling of supply against demand moves the price (learned or set)", ""),
    "cap":       (r"m",                "Largest supply-and-demand adjustment allowed", "share"),
    "ladder":    (r"\lambda_g",        "Grade weight against grade B (B = 1)", ""),
    "reference": (r"R",                "Latest reference price you typed in (grade B)", "$/kg"),
    "last":      (r"P^{last}_g",       "Last auction result for this grade", "$/kg"),
    "avg4":      (r"\bar{P}^{4w}_g",   "Average auction result for this grade over the last 4 weeks with a result", "$/kg"),
    "sigma":     (r"\sigma_g",         "Uncertainty of the market level (standard deviation of log price)", ""),
    "farmers":   (r"N^{f}_g",          "Farmers offering this grade this week", "count"),
    "nbuyers":   (r"N^{b}_g",          "Buyers asking for this grade (or any grade) this week", "count"),
    "rain":      (r"\rho",             "1 when rain is forecast for the coming days, else 0", "0/1"),
    "standard":  (r"\hat{P}_g",        "Dure's standard estimate (the formula above with the current weights)", "$/kg"),
}

FUNCS: dict[str, tuple[int, int, str]] = {   # name -> (min args, max args, LaTeX name)
    "log": (1, 1, r"\ln"), "ln": (1, 1, r"\ln"), "log2": (1, 1, r"\log_2"), "exp": (1, 1, r"\exp"),
    "sqrt": (1, 1, ""), "abs": (1, 1, ""), "min": (2, 6, r"\min"), "max": (2, 6, r"\max"),
    "clip": (3, 3, r"\operatorname{clip}"), "ifnull": (2, 2, r"\operatorname{ifnull}"),
}
GREEK = {"alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "kappa", "lambda", "mu", "nu", "xi",
         "rho", "sigma", "tau", "phi", "chi", "psi", "omega"}
PARAM_NAME = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
RESERVED = set(VARS) | set(FUNCS) | {"if", "else", "and", "or", "not", "e", "pi"}

_BIN = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^"}
_CMP = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}


class FormulaError(ValueError):
    pass


def check_params(params: dict) -> dict:
    out = {}
    if not isinstance(params, dict) or len(params) > 8:
        raise FormulaError("at most 8 parameters")
    for k, v in params.items():
        if not isinstance(k, str) or not PARAM_NAME.match(k) or k in RESERVED:
            raise FormulaError(f"'{k}' cannot be a parameter name: use lower-case letters, digits and _, "
                               f"and not a variable or function name")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 1e6:
            raise FormulaError(f"parameter {k} needs a number")
        out[k] = float(v)
    return out


def parse(expr: str, params: dict | None = None) -> ast.AST:
    """Parse and check a formula. Raises FormulaError with a plain message."""
    if not isinstance(expr, str) or not expr.strip():
        raise FormulaError("the formula is empty")
    if len(expr) > MAX_LEN:
        raise FormulaError(f"the formula is longer than {MAX_LEN} characters")
    if not re.fullmatch(r"[A-Za-z0-9_+\-*/^().,<>=! \t\n]+", expr):
        raise FormulaError("use letters, numbers, + - * / ^ ( ) , and comparisons only")
    if expr.count("(") > 40:
        raise FormulaError("too many brackets")
    src = expr.replace("^", "**")
    src = re.sub(r"\bif\b|\belse\b", lambda mm: f" {mm.group(0)} ", src)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"cannot read the formula near character {max(1, (e.offset or 1))}") from None
    names = set(VARS) | set(params or {}) | {"e", "pi"}
    count = 0

    def walk(n, depth):
        nonlocal count
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise FormulaError("the formula is too long or too deeply nested")
        if isinstance(n, ast.Expression):
            return walk(n.body, depth + 1)
        if isinstance(n, ast.Constant):
            if isinstance(n.value, bool) or not isinstance(n.value, (int, float)):
                raise FormulaError("only numbers can be written directly")
            return
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise FormulaError(f"'{n.id}' is not a Dure variable or one of your parameters")
            return
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            walk(n.left, depth + 1)
            walk(n.right, depth + 1)
            return
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return walk(n.operand, depth + 1)
        if isinstance(n, ast.Call):
            if not isinstance(n.func, ast.Name) or n.func.id not in FUNCS or n.keywords:
                raise FormulaError(f"functions you can use: {', '.join(FUNCS)}")
            lo, hi, _ = FUNCS[n.func.id]
            if not lo <= len(n.args) <= hi:
                raise FormulaError(f"{n.func.id} takes {lo if lo == hi else f'{lo} to {hi}'} values")
            for a in n.args:
                if isinstance(a, ast.Starred):
                    raise FormulaError("cannot read the formula")
                walk(a, depth + 1)
            return
        if isinstance(n, ast.IfExp):
            walk(n.test, depth + 1)
            walk(n.body, depth + 1)
            walk(n.orelse, depth + 1)
            return
        if isinstance(n, ast.Compare):
            if not all(type(o) in _CMP for o in n.ops):
                raise FormulaError("comparisons: < <= > >= == !=")
            walk(n.left, depth + 1)
            for c in n.comparators:
                walk(c, depth + 1)
            return
        raise FormulaError("only arithmetic, the listed functions and 'a if condition else b' are allowed")

    walk(tree, 0)
    return tree


def used(tree: ast.AST) -> list[str]:
    return sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id in VARS})


NAN = float("nan")


def evaluate(tree: ast.AST, env: dict) -> float:
    """Work the formula out. Missing data is NaN and carries through (ifnull replaces it)."""

    def num(x):
        return NAN if x is None else float(x)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            if n.id == "e":
                return math.e
            if n.id == "pi":
                return math.pi
            return num(env.get(n.id))
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            op = type(n.op)
            try:
                if op is ast.Add:
                    return a + b
                if op is ast.Sub:
                    return a - b
                if op is ast.Mult:
                    return a * b
                if op is ast.Div:
                    return a / b if b != 0 else NAN
                if abs(b) > 64 and abs(a) > 1:
                    return NAN
                r = math.pow(a, b)
                return r if math.isfinite(r) else NAN
            except (OverflowError, ValueError, ZeroDivisionError):
                return NAN
        if isinstance(n, ast.Call):
            f = n.func.id
            args = [ev(a) for a in n.args]
            try:
                if f == "ifnull":
                    return args[1] if math.isnan(args[0]) else args[0]
                if any(math.isnan(a) for a in args):
                    return NAN
                if f in ("log", "ln"):
                    return math.log(args[0]) if args[0] > 0 else NAN
                if f == "log2":
                    return math.log2(args[0]) if args[0] > 0 else NAN
                if f == "exp":
                    return math.exp(args[0]) if args[0] < 50 else NAN
                if f == "sqrt":
                    return math.sqrt(args[0]) if args[0] >= 0 else NAN
                if f == "abs":
                    return abs(args[0])
                if f == "min":
                    return min(args)
                if f == "max":
                    return max(args)
                if f == "clip":
                    return min(max(args[0], args[1]), args[2])
            except (OverflowError, ValueError):
                return NAN
        if isinstance(n, ast.IfExp):
            t = ev(n.test)
            if math.isnan(t):
                return NAN
            return ev(n.body) if t else ev(n.orelse)
        if isinstance(n, ast.Compare):
            left = ev(n.left)
            for op, c in zip(n.ops, n.comparators):
                right = ev(c)
                if math.isnan(left) or math.isnan(right):
                    return NAN
                ok = {ast.Lt: left < right, ast.LtE: left <= right, ast.Gt: left > right, ast.GtE: left >= right,
                      ast.Eq: left == right, ast.NotEq: left != right}[type(op)]
                if not ok:
                    return 0.0
                left = right
            return 1.0
        return NAN

    return ev(tree)


# ---------------------------------------------------------------------- LaTeX
_PREC = {ast.Add: 1, ast.Sub: 1, ast.Mult: 2, ast.Div: 2, ast.Pow: 4}


def _sym(name: str) -> str:
    if name in VARS:
        return VARS[name][0]
    if name == "pi":
        return r"\pi"
    if name == "e":
        return "e"
    base, _, sub = name.partition("_")
    b = "\\" + base if base in GREEK else (base if len(base) == 1 else r"\mathit{" + base + "}")
    return b + ("_{" + r"\mathit{" + sub.replace("_", r"\_") + "}}" if sub else "")


def _num(v: float) -> str:
    s = f"{v:g}"
    if "e" in s:
        m, ex = s.split("e")
        return f"{m} \\times 10^{{{int(ex)}}}"
    return s


def latex(tree: ast.AST) -> str:
    def tx(n, parent=0):
        if isinstance(n, ast.Expression):
            return tx(n.body)
        if isinstance(n, ast.Constant):
            return _num(float(n.value))
        if isinstance(n, ast.Name):
            return _sym(n.id)
        if isinstance(n, ast.UnaryOp):
            s = ("-" if isinstance(n.op, ast.USub) else "+") + tx(n.operand, 3)
            return f"\\left({s}\\right)" if parent >= 3 else s
        if isinstance(n, ast.BinOp):
            op = type(n.op)
            p = _PREC[op]
            if op is ast.Div:
                return r"\frac{" + tx(n.left) + "}{" + tx(n.right) + "}"
            if op is ast.Pow:
                base = tx(n.left, 5)
                return base + "^{" + tx(n.right) + "}"
            left = tx(n.left, p)
            right = tx(n.right, p + (1 if op is ast.Sub else 0))
            s = left + {ast.Add: " + ", ast.Sub: " - ", ast.Mult: r" \cdot "}[op] + right
            return f"\\left({s}\\right)" if parent > p else s
        if isinstance(n, ast.Call):
            f = n.func.id
            args = [tx(a) for a in n.args]
            if f == "sqrt":
                return r"\sqrt{" + args[0] + "}"
            if f == "abs":
                return r"\left|" + args[0] + r"\right|"
            if f == "exp":
                return "e^{" + args[0] + "}"
            return FUNCS[f][2] + r"\left(" + ", ".join(args) + r"\right)"
        if isinstance(n, ast.IfExp):
            return (r"\begin{cases}" + tx(n.body) + r" & \text{if } " + tx(n.test) + r" \\ " + tx(n.orelse)
                    + r" & \text{otherwise}\end{cases}")
        if isinstance(n, ast.Compare):
            sy = {ast.Lt: "<", ast.LtE: r"\le", ast.Gt: ">", ast.GtE: r"\ge", ast.Eq: "=", ast.NotEq: r"\ne"}
            s = tx(n.left)
            for op, c in zip(n.ops, n.comparators):
                s += f" {sy[type(op)]} " + tx(c)
            return s
        return "?"

    return tx(tree)


# ---------------------------------------------------------------------- the knobs of the standard estimate
KNOBS: dict[str, dict] = {
    "q":        {"label": "How fast the market moves", "about": "Weekly drift of the market level (standard deviation of log price). Higher: Dure follows the newest auction more.", "min": 0.005, "max": 0.15, "step": 0.005, "default": 0.03, "fmt": "pct"},
    "r":        {"label": "How noisy one auction is", "about": "How far one auction usually lands from the market level. Higher: one result moves the baseline less.", "min": 0.01, "max": 0.20, "step": 0.005, "default": 0.04, "fmt": "pct"},
    "ref_r":    {"label": "Trust in reference prices you type", "about": "Noise of a typed-in reference price. Lower: it counts more.", "min": 0.02, "max": 0.30, "step": 0.01, "default": 0.08, "fmt": "pct"},
    "shade":    {"label": "Buyers end below what they say", "about": "Starting assumption for how far the final price lands from buyers' stated top (log). Learned once there are 4 results.", "min": -0.15, "max": 0.05, "step": 0.005, "default": -0.03, "fmt": "pct"},
    "survey_sd": {"label": "Trust in buyers' answers", "about": "Noise of buyers' stated top prices. Lower: this week's answers count more against the market level.", "min": 0.02, "max": 0.30, "step": 0.01, "default": 0.06, "fmt": "pct"},
    "beta":     {"label": "Supply and demand strength", "about": "Price change per doubling of coffee offered against coffee asked for. Learned once there are 6 weeks.", "min": 0.0, "max": 0.40, "step": 0.01, "default": 0.08, "fmt": "num"},
    "cap":      {"label": "Largest supply-and-demand lean", "about": "Supply and demand never move the baseline by more than this.", "min": 0.0, "max": 0.40, "step": 0.01, "default": 0.15, "fmt": "pct"},
}


def check_knobs(k: dict) -> dict:
    out = {}
    if not isinstance(k, dict):
        raise FormulaError("weights must be a list of numbers")
    for name, v in k.items():
        if name == "learn":
            out["learn"] = bool(v)
            continue
        spec = KNOBS.get(name)
        if not spec:
            raise FormulaError(f"unknown weight '{name}'")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise FormulaError(f"{spec['label']} needs a number")
        if not spec["min"] - 1e-9 <= v <= spec["max"] + 1e-9:
            raise FormulaError(f"{spec['label']} must be between {spec['min']} and {spec['max']}")
        out[name] = float(v)
    return out


def knobs(db) -> dict:
    k = {n: s["default"] for n, s in KNOBS.items()}
    k["learn"] = True
    saved = db.flag("price_knobs") or {}
    try:
        k.update(check_knobs(saved))
    except FormulaError:
        pass
    return k


def current(db) -> dict:
    """The formula in use: {expr, params, custom}. An invalid saved formula falls back to the standard one."""
    f = db.flag("price_formula") or {}
    expr, params = f.get("expr") or STANDARD, f.get("params") or {}
    try:
        params = check_params(params)
        parse(expr, params)
    except FormulaError:
        expr, params = STANDARD, {}
    return {"expr": expr, "params": params, "custom": expr.replace(" ", "") != STANDARD.replace(" ", "") or bool(params)}
