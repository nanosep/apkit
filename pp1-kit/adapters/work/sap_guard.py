"""The single door to SAP for scripted access. Display and list only.

The guard refuses, with a message and a log line: any transaction not on the allowlist, any key or button that is not
execute, any field outside the selection screen, a table not on the allowlist, and a display screen that is not
provably in display mode. The guard logic is tested with a fake session.

GuardedSession, the helper that drives SAP GUI scripting, is UNTESTED: written without access to SAP. The screen ids it
uses are the usual ones and must be confirmed on the work computer with a person watching.

The guard protects only what goes through it. Never call GetObject("SAPGUI") or findById anywhere else. The real
protection is a SAP user without posting rights; ask for one if scripting is ever used.
"""
import datetime as dt
import re
from pathlib import Path

# "list": selection screen, execute once, export. "display": opens a document; may be started and read, nothing more.
ALLOWED_TRANSACTIONS = {
    "ME2N": ("list", "purchase orders by PO number"),
    "ME2M": ("list", "purchase orders by material"),
    "ME2L": ("list", "purchase orders by vendor"),
    "ME80FN": ("list", "purchasing reporting, with PO history"),
    "MIR5": ("list", "list of invoice documents"),
    "MIR6": ("list", "invoice overview, list only"),
    "FBL1N": ("list", "vendor line items"),
    "MB51": ("list", "material document list"),
    "SE16N": ("list", "table display, tables below only"),
    "ME23N": ("display", "display purchase order"),
    "XK03": ("display", "display vendor"),
    "ML81N": ("display", "service entry sheet, display only"),
}
ALLOWED_TABLES = {"EKKO", "EKPO", "EKBE", "EKET", "EKKN", "ESSR", "RBKP", "RSEG", "BKPF", "BSIK", "BSAK", "VBKPF",
                  "VBSEGK", "LFA1", "LFB1", "LFBK", "TIBAN", "T001"}
# For clarity only: everything not on the allowlist is refused anyway.
DENIED_TRANSACTIONS = {
    "MIRO": "posts an invoice", "MIR7": "parks an invoice", "MIRA": "enters an invoice for background posting",
    "MIR4": "invoice document, can switch to change", "MR8M": "cancels an invoice", "MRBR": "releases blocked invoices",
    "FB60": "posts a vendor invoice", "FB65": "posts a vendor credit note", "FB01": "posts a document",
    "FB02": "changes a document", "FB08": "reverses a document", "FBV0": "posts a parked document",
    "FBV1": "parks a document", "F-43": "posts a vendor invoice", "F-53": "posts a payment", "F110": "runs payments",
    "MIGO": "posts a goods movement", "MB01": "posts a goods receipt", "ML81": "maintains service entry sheets",
    "ME21N": "creates a purchase order", "ME22N": "changes a purchase order", "ME29N": "releases a purchase order",
    "XK01": "creates a vendor", "XK02": "changes a vendor", "FK01": "creates a vendor", "FK02": "changes a vendor",
    "BP": "maintains business partners", "SE16": "table browser that can edit", "SM30": "maintains tables",
    "SE38": "runs any program", "SA38": "runs any program",
}
EXECUTE_KEY, ENTER_KEY, SAVE_KEY = 8, 0, 11
FIELD_ID = re.compile(r"^wnd\[0\]/usr/(?:[^/]+/)*(ctxt|txt|chk|rad|cmb)[^/]+$")
CHANGE_WORDS = re.compile(r"\b(change|create|enter|park|post|maintain|ändern|anlegen|erfassen|buchen|pflegen|"
                          r"modificar|crear|registrar|contabilizar|actualizar)\b", re.I)
DISPLAY_WORDS = re.compile(r"\b(display|anzeigen|anzeige|visualizar|visualización)\b", re.I)


class GuardRefused(Exception):
    """The action is not allowed. Do not catch this to try another way."""


class SapGuard:
    def __init__(self, log_path):
        self.log_path = Path(log_path)

    def log(self, outcome, action, detail=""):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        action, clean = (re.sub(r"\s+", " ", str(x)) for x in (action, detail))  # one step, one line
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now().isoformat(timespec='seconds')}\t{outcome}\t{action}\t{clean}\n")

    def refuse(self, action, why):
        self.log("REFUSED", action, why)
        raise GuardRefused(f"{action}: {why}")

    def check_transaction(self, code):
        """-> the clean code of an allowed transaction. Accepts 'ME2N' or '/nME2N', nothing else."""
        text = str(code).strip().upper()
        clean = text[2:].strip() if text.startswith("/N") else text
        if not re.fullmatch(r"[A-Z0-9_-]+", clean, re.ASCII):
            self.refuse(f"transaction {code}", "not a plain transaction code")
        if clean in DENIED_TRANSACTIONS:
            self.refuse(f"transaction {clean}", f"denied: {DENIED_TRANSACTIONS[clean]}")
        if clean not in ALLOWED_TRANSACTIONS:
            self.refuse(f"transaction {clean}", "not on the allowlist of display and list transactions")
        return clean

    def check_table(self, table):
        clean = str(table).strip().upper()
        if clean not in ALLOWED_TABLES:
            self.refuse(f"table {clean or '(empty)'}", "not on the allowlist of tables")
        return clean

    def check_key(self, key, transaction):
        """Only execute (F8), and only on a list transaction."""
        if key == SAVE_KEY:
            self.refuse("press save/post", "this prototype never saves or posts anything in SAP")
        if key != EXECUTE_KEY or ALLOWED_TRANSACTIONS[self.check_transaction(transaction)][0] != "list":
            self.refuse(f"press key {key} in {transaction}", "only execute (F8) on a list transaction is allowed")

    def check_field(self, field_id, value, transaction):
        if not FIELD_ID.fullmatch(field_id) or "okcd" in field_id.lower():
            self.refuse(f"fill {field_id}", "only selection fields of the main window may be filled")
        if ALLOWED_TRANSACTIONS[self.check_transaction(transaction)][0] != "list":
            self.refuse(f"fill {field_id}", f"{transaction} opens a document; its fields are never filled")
        if transaction == "SE16N":
            if "GD-EDIT" in field_id.upper():
                self.refuse(f"fill {field_id}", "table editing is never allowed")
            if field_id.upper().endswith("GD-TAB"):
                self.check_table(value)

    def screen_mode(self, session):
        """'change', 'display' or 'unknown', from the window title and the save button."""
        try:
            title = str(session.findById("wnd[0]").Text)
        except Exception:
            title = ""
        try:
            save_on = bool(session.findById("wnd[0]/tbar[0]/btn[11]").Changeable)
        except Exception:
            save_on = None
        if save_on or CHANGE_WORDS.search(title):
            return "change"
        return "display" if save_on is False or DISPLAY_WORDS.search(title) else "unknown"

    def check_screen(self, session, transaction):
        """The session must be where we think it is and, for a document, provably in display mode."""
        try:
            now = str(session.Info.Transaction).strip().upper()
        except Exception:
            self.refuse(f"use session for {transaction}", "cannot read which transaction is open")
        if now != transaction:
            self.refuse(f"use session for {transaction}", f"the session is in {now or '(none)'}")
        if ALLOWED_TRANSACTIONS[transaction][0] == "display":
            mode = self.screen_mode(session)
            if mode != "display":
                self.refuse(f"stay in {transaction}", f"screen mode is {mode}, not display; close it by hand")


class GuardedSession:
    """UNTESTED: written without access to SAP. start -> fill -> execute -> export, every step guarded and logged."""

    def __init__(self, session, guard):
        self._session, self.guard = session, guard
        self.transaction, self._executed = None, False

    def start(self, code):
        clean = self.guard.check_transaction(code)
        self.transaction, self._executed = None, False
        self.guard.log("STEP", f"start {clean}")
        self._session.findById("wnd[0]/tbar[0]/okcd").Text = "/n" + clean
        self._session.findById("wnd[0]").sendVKey(ENTER_KEY)
        self.guard.check_screen(self._session, clean)
        self.transaction = clean

    def _ready(self, action, executed):
        if not self.transaction:
            self.guard.refuse(action, "no allowed transaction has been started")
        if self._executed != executed:
            self.guard.refuse(action, "only before the list runs" if self._executed else "only after the list has run")
        self.guard.check_screen(self._session, self.transaction)

    def fill(self, fields):
        """fields: {'wnd[0]/usr/ctxt...': value}; True/False for check boxes and radio buttons."""
        for field_id, value in fields.items():
            self._ready(f"fill {field_id}", executed=False)
            self.guard.check_field(field_id, value, self.transaction)
            self.guard.log("STEP", f"fill {field_id}", value)
            control = self._session.findById(field_id)
            if isinstance(value, bool):
                control.Selected = value
            else:
                control.Text = str(value)

    def press(self, key):
        """Exists so that a wrong key is refused in one place; execute is the only one that passes."""
        self._ready(f"press key {key}", executed=False) if key != SAVE_KEY else None
        self.guard.check_key(key, self.transaction or "")
        if self.transaction == "SE16N":
            self.guard.check_table(self._session.findById("wnd[0]/usr/ctxtGD-TAB").Text)
        self.guard.log("STEP", "execute")
        self._session.findById("wnd[0]").sendVKey(EXECUTE_KEY)
        self._executed = True

    def execute(self):
        self.press(EXECUTE_KEY)

    def export(self, path):
        """List to a local text file with | borders ("unconverted"). Never overwrites a file."""
        path = Path(path).resolve()
        self._ready(f"export to {path.name}", executed=True)
        if path.exists():
            self.guard.refuse(f"export to {path.name}", "the file already exists")
        self.guard.log("STEP", "export", path)
        find = self._session.findById
        find("wnd[0]/tbar[0]/okcd").Text = "%pc"  # list > save > local file
        find("wnd[0]").sendVKey(ENTER_KEY)
        find("wnd[1]/usr/subSUBSCREEN_STEPLOOP:SAPLSPO5:0150/sub:SAPLSPO5:0150/radSPOPLI-SELFLAG[0,0]").Select()
        find("wnd[1]/tbar[0]/btn[0]").press()
        find("wnd[1]/usr/ctxtDY_PATH").Text = str(path.parent)
        find("wnd[1]/usr/ctxtDY_FILENAME").Text = path.name
        find("wnd[1]/tbar[0]/btn[0]").press()  # "generate"; "replace" is another button and is never used
        if not path.exists():
            self.guard.refuse(f"export to {path.name}", "SAP did not write the file; look at the screen")
        self.guard.log("STEP", "exported", f"{path.stat().st_size} bytes")
        return path


def connect(log_path):
    """The first open session of a running SAP GUI, behind the guard. Needs pywin32 and scripting allowed."""
    try:
        import win32com.client
    except ImportError:
        raise RuntimeError("pywin32 is not available; run the list by hand and export it") from None
    engine = win32com.client.GetObject("SAPGUI").GetScriptingEngine
    if not engine.Children.Count or not engine.Children(0).Children.Count:
        raise RuntimeError("no open SAP session; log on by hand first")
    return GuardedSession(engine.Children(0).Children(0), SapGuard(log_path))
