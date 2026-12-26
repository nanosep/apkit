"""Find out what this computer offers, without changing anything.

    python tools/discover.py [--out DISCOVERY_REPORT.md]

Writes the report and, next to it, discovery.json. Standard library only. Installs nothing, opens no workbook, reads no
mail, sends nothing to SAP and uses no network. Names of settings are reported, never their values.
"""
import argparse
import datetime as dt
import importlib.metadata
import json
import locale
import os
import platform
import re
import shutil
import site
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import winreg
except ImportError:
    winreg = None

MODULES = {  # import name -> (package, what it is for here)
    "openpyxl": ("openpyxl", "reads and writes .xlsx; the prototype needs it"),
    "pandas": ("pandas", "not needed"),
    "win32com.client": ("pywin32", "scripted access to SAP GUI, Excel and Outlook"),
    "fitz": ("PyMuPDF", "text and pictures from PDF invoices"),
    "lxml": ("lxml", "XML invoices; the standard library can do it too"),
    "PIL": ("Pillow", "picture invoices"),
    "snowflake.connector": ("snowflake-connector-python", "reading a Snowflake warehouse"),
    "pyodbc": ("pyodbc", "reading any database through ODBC"),
    "hdbcli": ("hdbcli", "reading SAP HANA directly"),
    "pyrfc": ("pyrfc", "calling SAP functions directly; do not use for this prototype"),
    "requests": ("requests", "not needed"),
}
SECRET = re.compile(r"(?i)((?:password|passwd|pwd|token|secret|api_?key)\s*[=:]\s*)\S+|://[^/\s:@]+:[^/\s@]+@")


def run(command, timeout=30):
    """-> (exit code or None, first part of the output)"""
    try:
        r = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, cwd=sys.prefix, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return None, f"no answer in {timeout} seconds"
    except OSError as e:
        return None, type(e).__name__


def reg_value(root, path, name=""):
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            continue
    return None


def reg_names(root, path, view):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
            return [winreg.EnumValue(key, i)[0] for i in range(winreg.QueryInfoKey(key)[1])]
    except OSError:
        return []


def windows_only(probe):
    def wrapped():
        if winreg is None:
            return ["not a Windows computer"], "high", "This probe says nothing here."
        return probe()
    return wrapped


# Each probe returns (facts, how sure, what it means).

def probe_python():
    bits = struct.calcsize("P") * 8
    ok = sys.version_info >= (3, 9)
    return ([f"Python {platform.python_version()}, {bits}-bit", f"{platform.system()} {platform.release()}"], "high",
            ("Good enough for the kit." if ok else "Too old: the kit needs Python 3.9 or newer.")
            + (" A 32-bit Python needs 32-bit ODBC drivers." if bits == 32 else ""))


def probe_modules():
    facts, have = [], set()
    for name, (package, use) in MODULES.items():
        code, text = run([sys.executable, "-c", f"import {name}"], 60)
        if code == 0:
            have.add(name)
            try:
                version = importlib.metadata.version(package)
            except importlib.metadata.PackageNotFoundError:
                version = "version unknown"
            facts.append(f"{package} {version}: works ({use})")
        elif "ModuleNotFoundError" in text:
            facts.append(f"{package}: not installed ({use})")
        else:
            last = text.splitlines()[-1].split(":")[0] if text else "no message"
            facts.append(f"{package}: present or partly present but does not import, {last} ({use})")
    meaning = ("The prototype can run as it is." if "openpyxl" in have else
               "openpyxl is missing: without it no workbook can be written. Ask IT for it first.")
    if "win32com.client" not in have:
        meaning += " Without pywin32 there is no scripted access to SAP; exports made by hand still work."
    return facts, "high", meaning


def probe_pip():
    code, text = run([sys.executable, "-m", "pip", "--version"], 60)
    m = re.match(r"pip (\S+)", text)
    facts = [f"pip {m[1]} present" if code == 0 and m else "pip does not answer"]
    facts.append("a personal package folder is " + ("allowed" if site.ENABLE_USER_SITE else "not in use"))
    facts.append("running inside a virtual environment" if sys.prefix != sys.base_prefix else "not a virtual environment")
    names = sorted({k.upper() for k in os.environ if k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
                    "PIP_INDEX_URL", "PIP_PROXY", "PIP_CERT", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE")})
    facts.append("network variables set (values not shown): " + (", ".join(names) or "none"))
    if code == 0:
        _, conf = run([sys.executable, "-m", "pip", "config", "list"], 60)
        keys = sorted(re.findall(r"^([\w.:-]+)=", conf, re.M))
        facts.append("pip settings present (values not shown): " + (", ".join(keys) or "none"))
    return facts, "low", ("Installing may work, but this was not tried: company policy or the network can still stop it. "
                          "Ask before installing anything." if code == 0 else
                          "Assume nothing can be installed; use what is already here.")


@windows_only
def probe_office():
    facts = []
    for name in ("Excel", "Outlook"):
        there = reg_value(winreg.HKEY_CLASSES_ROOT, f"{name}.Application\\CLSID")
        version = reg_value(winreg.HKEY_CLASSES_ROOT, f"{name}.Application\\CurVer") or ""
        facts.append(f"{name}: " + (f"registered for automation ({version})" if there else "not registered"))
    return facts, "medium", ("Read from the registry; the programs were not started. The new Outlook cannot be automated, "
                             "even where the classic one is still registered. Excel is only needed by people who open the "
                             "result, and to convert old .xls exports.")


SAP_SCRIPT = """On Error Resume Next
Set gui = GetObject("SAPGUI")
If Err.Number <> 0 Then
  WScript.Echo "NOTRUNNING"
  WScript.Quit
End If
Set engine = gui.GetScriptingEngine
If Err.Number <> 0 Then
  WScript.Echo "NOENGINE"
  WScript.Quit
End If
n = 0
c = engine.Children.Count
For i = 0 To c - 1
  n = n + engine.Children(CLng(i)).Children.Count
Next
WScript.Echo "ENGINE " & c & " " & n
"""


@windows_only
def probe_sap():
    path = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\saplogon.exe"
    places = [Path(os.environ.get(v, "C:\\Program Files")) / "SAP/FrontEnd/SAPgui/saplogon.exe"
              for v in ("ProgramFiles", "ProgramFiles(x86)")]
    installed = bool(reg_value(winreg.HKEY_LOCAL_MACHINE, path)) or any(p.exists() for p in places)
    facts = ["SAP GUI: " + ("installed" if installed else "not found in the usual places")]
    folder = tempfile.mkdtemp(prefix="discover_")
    try:
        script = Path(folder) / "probe.vbs"
        script.write_text(SAP_SCRIPT, encoding="ascii")
        code, text = run(["cscript.exe", "//Nologo", "//E:VBScript", str(script)], 30)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    m = re.search(r"ENGINE (\d+) (\d+)", text)
    if m:
        facts.append(f"scripting engine answers: {m[1]} connection(s), {m[2]} open session(s) visible")
        meaning = ("Scripting works on this side. With SAP open and 0 sessions visible, the server probably has it switched "
                   "off. Use it only through adapters/work/sap_guard.py.")
    elif "NOTRUNNING" in text:
        facts.append("scripting engine: SAP GUI is not running, or does not offer itself")
        meaning = "If SAP GUI is installed, log on by hand and run this probe again. Exports made by hand need no scripting."
    elif "NOENGINE" in text:
        facts.append("scripting engine: SAP GUI runs but scripting is not available")
        meaning = "Scripting is switched off. Use exports made by hand."
    else:
        facts.append("scripting engine: could not be asked (" + ("no answer; perhaps a question from SAP is waiting on "
                     "the screen" if code is None else "Windows scripts may be blocked") + ")")
        meaning = "Unknown. Use exports made by hand until someone has looked."
    return facts, "high" if m else "medium", meaning + " No command was sent to any session."


@windows_only
def probe_odbc():
    sources, drivers = set(), set()
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            sources.update(reg_names(root, "SOFTWARE\\ODBC\\ODBC.INI\\ODBC Data Sources", view))
        drivers.update(reg_names(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\ODBC\\ODBCINST.INI\\ODBC Drivers", view))
    shipped = {"SQL Server", "Microsoft ODBC for Oracle"}  # come with Windows, so they say nothing
    known = [d for d in drivers - shipped
             if re.search(r"snowflake|hdb|hana|sql server|oracle|databricks|redshift", d, re.I)]
    return (["data sources: " + (", ".join(sorted(sources)) or "none"), "drivers: " + (", ".join(sorted(drivers)) or "none")],
            "high", (f"Database drivers present ({', '.join(sorted(known))}): ask whether purchase-order and invoice tables "
                     "can be read there." if known else "No warehouse driver found. A warehouse may still be reachable "
                     "through the browser, with a download to a file."))


def probe_claude():
    path = shutil.which("claude")
    if not path:
        return ["claude command: not on the path"], "medium", "Claude Code may still run inside an editor or the desktop app."
    code, text = run([path, "--version"], 60)
    return ([f"claude command: {text.splitlines()[0][:80] if code == 0 and text else 'present but gives no version'}"], "high",
            "The reading and building steps can be started from a script, if company rules allow it.")


def probe_disk():
    facts = []
    for label, place in (("kit folder", Path(__file__).resolve().parent), ("temp folder", Path(tempfile.gettempdir()))):
        facts.append(f"{label}: {shutil.disk_usage(place).free / 1e9:.0f} GB free")
    with tempfile.TemporaryFile() as f:
        f.write(b"x")
    facts.append("temp folder can be written")
    kit = str(Path(__file__).resolve())
    if "onedrive" in kit.lower():
        facts.append("the kit sits inside a OneDrive folder")
    return facts, "high", ("The kit is synchronised to the cloud. Move it, or keep the data folder outside."
                           if "onedrive" in kit.lower() else "Enough if there are a few GB; the tables are small.")


def probe_locale():
    facts = [f"language setting: {locale.getlocale()[0] or 'unknown'}", f"file encoding: {locale.getpreferredencoding(False)}"]
    if winreg:
        for name, label in (("LocaleName", "Windows region"), ("sDecimal", "decimal separator"),
                            ("sThousand", "thousands separator"), ("sShortDate", "date format"), ("sList", "list separator")):
            value = reg_value(winreg.HKEY_CURRENT_USER, "Control Panel\\International", name)
            facts.append(f"{label}: {value!r}")
    return facts, "high", ("Excel and .csv files follow these settings. SAP follows its own: the user's defaults in SAP "
                           "(own data, defaults) decide number and date format of text exports, so look there too.")


PROBES = [("python", "Python", probe_python), ("modules", "Python packages", probe_modules),
          ("pip", "Installing packages", probe_pip), ("office", "Excel and Outlook", probe_office),
          ("sap_gui", "SAP GUI and scripting", probe_sap), ("odbc", "ODBC data sources and drivers", probe_odbc),
          ("claude", "Claude command line", probe_claude), ("disk", "Disk and temp folder", probe_disk),
          ("locale", "Region, numbers and dates", probe_locale)]


def clean(text):
    """No secrets, and no home folder (it holds the person's name)."""
    text = re.sub(re.escape(str(Path.home())), "~", str(text), flags=re.I)
    return SECRET.sub(lambda m: (m[1] or "://") + "***" + ("" if m[1] else "@"), text)


def discover(probes=PROBES):
    results = []
    for key, title, probe in probes:
        try:
            facts, sure, meaning = probe()
            ok = True
        except Exception as e:  # one probe must never stop the others
            facts, sure, meaning, ok = [f"probe failed: {type(e).__name__}"], "none", "Unknown; look by hand.", False
        results.append({"id": key, "title": title, "ok": ok, "facts": [clean(f) for f in facts], "confidence": sure,
                        "meaning": meaning})
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default="DISCOVERY_REPORT.md")
    out = Path(p.parse_args(argv).out)
    results, now = discover(), dt.datetime.now().isoformat(timespec="seconds")
    lines = ["# What this computer offers", "", f"Run on {now}. Nothing was installed, changed or sent.", ""]
    for r in results:
        lines += [f"## {r['title']}", "", *[f"- {f}" for f in r["facts"]], "", f"**How sure:** {r['confidence']}", "",
                  f"**What it means:** {r['meaning']}", ""]
    lines += ["## What this cannot find out: ask a person", "",
              "- Which transactions and tables the SAP user may open, and whether it has posting rights.",
              "- Whether a warehouse holds purchase orders, their history and invoices, and how old its data is.",
              "- Where the invoices from the mailbox and the output of the reading step are kept.",
              "- Whether Claude Code may see real invoices and vendor data under company rules.", ""]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    side = out.with_name("discovery.json")
    side.write_text(json.dumps({"generated_at": now, "probes": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [r["id"] for r in results if not r["ok"]]
    print(f"{out} and {side.name} written; {len(results)} probes" + (f", failed: {failed}" if failed else ", none failed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
