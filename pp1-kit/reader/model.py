"""The only place where a language model is called.

SWAPPING THE BACKEND
A backend is one function:

    def my_backend(system: str, content: list, model: str) -> dict

  system   the instructions, plain text
  content  what the model sees, a list of blocks in this order of appearance:
             {"type": "text", "text": "..."}
             {"type": "image", "png": <bytes of a PNG>}
  model    the model's name, passed through from --model
  returns  {"text": <the model's answer>, "cost_usd": <number or None>}
  raises   BackendError when there is no trustworthy answer (it is retried)

Write it in any importable module and select it with  --backend package.module:my_backend  or the environment variable
READER_BACKEND. The backend must give the model no tools and send nothing but `system` and `content`. Everything else
(checking the answer against the schema, retries, the cache on disk, the counts) stays here and does not change.

THE DEFAULT BACKEND, claude_cli, runs the `claude` command line with no tools, in an empty folder, without the user's
settings, memory files or connectors. The first line the command prints lists the session's tools; if it lists any, or
does not appear, the answer is thrown away. (The earlier lab saw sessions start with connector tools in spite of
--tools "".)
"""
import base64
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

DEFAULT_MODEL = "claude-haiku-5-5"
TIMEOUT_S = 420
ATTEMPTS = 3


class BackendError(Exception):
    """The service gave no trustworthy answer."""


class ModelError(Exception):
    """No valid answer after every attempt. The caller must not go on as if the document had been read."""


# ---------------------------------------------------------------- backend
def claude_cli(system, content, model):
    exe = shutil.which("claude")
    if not exe:
        raise BackendError("the claude command was not found")
    blocks = []
    for b in content:
        if b["type"] == "text":
            blocks.append({"type": "text", "text": b["text"]})
        else:
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                       "data": base64.b64encode(b["png"]).decode("ascii")}})
    message = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
    env = dict(os.environ, ENABLE_CLAUDEAI_MCP_SERVERS="false", MAX_THINKING_TOKENS="0")
    with tempfile.TemporaryDirectory(prefix="reader_", ignore_cleanup_errors=True) as empty:
        system_file = os.path.join(empty, "system.txt")
        Path(system_file).write_text(system, encoding="utf-8")
        cmd = [exe, "-p", "--model", model, "--tools", "", "--safe-mode", "--setting-sources", "", "--strict-mcp-config",
               "--no-session-persistence", "--system-prompt-file", system_file,
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        try:
            p = subprocess.run(cmd, input=message.encode("utf-8"), capture_output=True, cwd=empty, timeout=TIMEOUT_S, env=env)
        except subprocess.TimeoutExpired:
            raise BackendError("no answer after %d s" % TIMEOUT_S)
    init = result = None
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            init = ev
        elif ev.get("type") == "result":
            result = ev
    cost = (result or {}).get("total_cost_usd")
    if init is None or init.get("tools") != []:
        raise _priced("session discarded, its tools were %s" % (init.get("tools") if init else "not reported"), cost)
    if result is None or result.get("is_error"):
        detail = (result or {}).get("result") or p.stderr.decode("utf-8", "replace")
        raise _priced("the command failed (exit %s): %s" % (p.returncode, str(detail)[:200]), cost)
    return {"text": result.get("result") or "", "cost_usd": cost}


def _priced(message, cost):
    e = BackendError(message)
    e.cost_usd = cost
    return e


def load_backend(name=None):
    name = name or os.environ.get("READER_BACKEND")
    if not name:
        return claude_cli
    module, _, func = name.partition(":")
    return getattr(importlib.import_module(module), func)


# ---------------------------------------------------------------- the answer
def check(value, schema, where="answer"):
    """Problems of `value` against the parts of JSON Schema that schema.json uses."""
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    actual = ("null" if value is None else "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float))
              else "string" if isinstance(value, str) else "array" if isinstance(value, list) else "object")
    if actual not in types:
        return ["%s: expected %s, got %s" % (where, " or ".join(types), actual)]
    out = []
    if value is not None and "enum" in schema and value not in schema["enum"]:
        out.append("%s: %r is not one of %s" % (where, value, schema["enum"]))
    if actual == "string" and "pattern" in schema and not re.match(schema["pattern"], value):
        out.append("%s: %r does not have the form %s" % (where, value, schema["pattern"]))
    if actual == "number" and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        out.append("%s: %r is out of range" % (where, value))
    if actual == "array":
        for i, x in enumerate(value):
            out += check(x, schema["items"], "%s[%d]" % (where, i))
    if actual == "object":
        props = schema["properties"]
        out += ["%s: %s is missing" % (where, k) for k in schema["required"] if k not in value]
        out += ["%s: unknown key %s" % (where, k) for k in value if k not in props]
        for k in value:
            if k in props:
                out += check(value[k], props[k], "%s.%s" % (where, k))
    return out


def parse_answer(text, schema, extra_check=None):
    """Return the object in `text`, or raise ValueError saying what is wrong with it."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        value = json.loads(t)
    except ValueError as e:
        raise ValueError("not one JSON object (%s): %s" % (e, t[:120]))
    problems = check(value, schema)
    if not problems and extra_check:
        problems = extra_check(value)
    if problems:
        raise ValueError("; ".join(problems[:8]))
    return value


class Reader:
    """Calls the backend, checks and caches the answers, counts calls and cost. Safe to share between threads."""

    def __init__(self, model=DEFAULT_MODEL, cache_dir=None, backend=None):
        self.model, self.backend = model, backend or claude_cli
        self.cache = Path(cache_dir) if cache_dir else None
        if self.cache:
            self.cache.mkdir(parents=True, exist_ok=True)
        self.calls = self.cache_hits = self.retries = 0
        self.cost = 0.0
        self._lock = threading.Lock()

    def key(self, system, content):
        h = hashlib.sha256()
        for part in [self.model, system] + [b.get("text") if b["type"] == "text" else b["png"] for b in content]:
            raw = part if isinstance(part, bytes) else part.encode("utf-8", "surrogatepass")
            h.update(b"%d:" % len(raw))
            h.update(raw)
        return h.hexdigest()

    def _keep(self, path, value, text, cost):
        if path:
            tmp = path.with_suffix(".%d.tmp" % threading.get_ident())
            tmp.write_text(json.dumps({"model": self.model, "cost_usd": cost, "answer": text}, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, path)
        return value

    def ask(self, system, content, schema, extra_check=None, look_again=None):
        """One document in, one checked structure out. Raises ModelError when no attempt gives a valid answer.

        extra_check(answer) lists what makes an answer invalid. look_again(answer) lists what looks misread in a valid
        one: the document is then read once more, and that second reading is taken whatever it says.
        """
        path = self.cache / (self.key(system, content) + ".json") if self.cache else None
        if path and path.exists():
            try:
                value = parse_answer(json.loads(path.read_text(encoding="utf-8"))["answer"], schema, extra_check)
                with self._lock:
                    self.cache_hits += 1
                return value
            except (ValueError, KeyError, TypeError):
                pass                                   # damaged or outdated entry: ask again
        problem, history, doubted = None, [], None
        for attempt in range(ATTEMPTS):
            blocks = list(content)
            if problem:
                blocks.append({"type": "text", "text": problem})
            cost = None
            try:
                got = self.backend(system, blocks, self.model)
                cost = got.get("cost_usd")
                value = parse_answer(got["text"], schema, extra_check)
                doubts = look_again(value) if look_again and doubted is None else []
                if doubts:
                    doubted, value = (value, got["text"], cost), None
                    problem = ("A first reading of this document looks misread: %s\nRead those places again and give the "
                               "whole answer. If the document really prints it so, copy it as it is." % "; ".join(doubts))
            except BackendError as e:
                cost, value, problem = getattr(e, "cost_usd", None), None, None
                history.append(str(e))
            except ValueError as e:
                value = None
                history.append(str(e))
                problem = ("Your previous answer was rejected by the program: %s\n"
                           "Read the document again and answer in the required form." % e)
            with self._lock:
                self.calls += 1
                self.retries += attempt > 0
                self.cost += cost or 0
            if value is not None:
                return self._keep(path, value, got["text"], cost)
        if doubted:                 # the first reading was valid, the second never came
            return self._keep(path, *doubted)
        raise ModelError("no valid answer after %d attempts: %s" % (ATTEMPTS, " | ".join(history)))
