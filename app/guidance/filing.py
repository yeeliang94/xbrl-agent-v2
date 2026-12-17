"""The instructions agreed at confirmation, independent of subsequent edits."""
import json

from app.guidance import store

DEFAULTS = [
    "When cash is reported as one balance, check the notes for a breakdown. If it remains unsplit and the "
    "field definition fits, use the field for bank balances (such as “Balances with licensed banks”). Explain that this follows firm practice."
]


def read(conn, run_id):
    row = conn.execute("SELECT * FROM filing_guidance WHERE run_id = ?", (run_id,)).fetchone()
    if not row:
        return None
    return {"firm": store.version(conn, None, row["firm_version"]),
            "company": store.version(conn, row["company_id"], row["company_version"]),
            "filing": json.loads(row["filing_json"]), "origin": row["origin"]}


def unlinked(conn, company_id):
    """No run grants access to this company's saved lines until setup reconnects it."""
    return company_id is not None and not conn.execute(
        "SELECT 1 FROM runs WHERE company_id=? LIMIT 1", (company_id,)).fetchone()


def freeze(conn, run_id, company_id, existing, draft, actor):
    """Called under the setup savepoint. Never attach a draft for a different client."""
    firm = store.latest(conn, None)
    company = store.latest(conn, company_id)
    lines = []
    if draft is not None:
        if not isinstance(draft, dict):
            raise store.GuidanceRefused("Check the guidance before starting.")
        number = (int, type(None))
        if not (isinstance(draft.get("firm_version"), int) and isinstance(draft.get("company_version"), number)
                and isinstance(draft.get("company_id"), number)):
            raise store.GuidanceRefused("Check the guidance before starting.")
        hidden = existing and unlinked(conn, company_id)
        if (draft.get("company_id") != (company_id if existing else None)
                or draft.get("company_version") != (None if hidden else company["version"])
                or draft.get("firm_version") != firm["version"]):
            raise store.GuidanceRefused(store.STALE, 409)
        lines = store.clean_lines(draft.get("filing"))
        changes = store.clean_lines(draft.get("company_lines"))
        if hidden and changes:
            raise store.GuidanceRefused(store.STALE, 409)
        if not hidden and changes != company["lines"]:
            company = store.save(conn, company_id, {"based_on": company["version"], "lines": changes}, actor)
    conn.execute("INSERT INTO filing_guidance VALUES (?, ?, ?, ?, ?, 'setup')",
                 (run_id, company_id, firm["version"], company["version"], json.dumps(lines)))
    return {"firm": firm["version"], "company": company["version"], "filing_lines": len(lines)}


def for_agent(conn, run_id, company_id):
    """Older runs keep the last recorded choice from that company, or freeze on first use."""
    saved = read(conn, run_id)
    if saved:
        return saved
    last = conn.execute("SELECT * FROM run_guidance WHERE run_id=? AND company_id IS ? ORDER BY id DESC LIMIT 1",
                        (run_id, company_id)).fetchone()
    firm = last["firm_version"] if last else store.latest(conn, None)["version"]
    company = last["company_version"] if last else (store.latest(conn, company_id)["version"] if company_id else 0)
    conn.execute("INSERT INTO filing_guidance VALUES (?, ?, ?, ?, '[]', 'resumed')",
                 (run_id, company_id, firm, company))
    return read(conn, run_id)
