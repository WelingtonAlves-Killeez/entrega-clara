"""Private inbox. Links are built from known routes, never from form values."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    recipient TEXT NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    item TEXT NOT NULL,
    created INTEGER NOT NULL,
    read_at INTEGER
);
CREATE INDEX IF NOT EXISTS notifications_inbox ON notifications(recipient,read_at,id);
CREATE TABLE IF NOT EXISTS delivery_access_issues (
    project TEXT NOT NULL,
    version INTEGER NOT NULL,
    reported INTEGER NOT NULL,
    resolved INTEGER,
    PRIMARY KEY(project,version),
    FOREIGN KEY(project,version) REFERENCES deliveries(project,version)
);
"""
LABELS = {
    "proposal": "Você recebeu uma proposta",
    "counter": "Você recebeu uma contraproposta",
    "agreement": "Acordo concluído. O projeto já pode ser aberto",
    "negotiation_accept": "A outra parte aceitou os termos",
    "delivery": "Nova entrega para revisar",
    "revision": "O contratante pediu ajustes",
    "approved": "A entrega foi aprovada",
    "access_issue": "O contratante não conseguiu abrir o material",
    "access_restored": "O contratante confirmou que já consegue abrir o material",
    "contract_pending": "Minuta do contrato disponível para revisar",
    "contract_partial": "A outra parte confirmou a minuta do contrato",
    "contract_final": "As duas partes confirmaram a minuta do contrato",
    "scope_proposal": "Alteração no combinado para revisar",
    "scope_decision": "A outra parte respondeu à alteração no combinado",
}
ROUTES = {"negotiation": "negociacoes", "owner": "projetos", "client": "contratacoes"}
VISIBLE = """
    FROM notifications a WHERE a.recipient=? AND (
        (a.target='negotiation' AND EXISTS (
            SELECT 1 FROM negotiations n JOIN opportunities o ON o.id=n.opportunity
            WHERE n.id=a.item AND a.recipient IN (n.freelancer,o.hirer)))
        OR (a.target='owner' AND EXISTS (
            SELECT 1 FROM projects p WHERE p.id=a.item AND p.owner=a.recipient))
        OR (a.target='client' AND EXISTS (
            SELECT 1 FROM project_clients c JOIN projects p ON p.id=c.project
            JOIN accounts u ON u.id=c.account WHERE p.id=a.item AND c.account=a.recipient
            AND p.owner<>c.account AND p.client_email=u.email))
    )
"""

def add(db, recipient, kind, target, item, now):
    if recipient and kind in LABELS and target in ROUTES:
        db.execute("INSERT INTO notifications(recipient,kind,target,item,created) VALUES (?,?,?,?,?)",
                   (recipient, kind, target, item, now))

def unread(db, account):
    return db.execute("SELECT COUNT(*)" + VISIBLE + " AND a.read_at IS NULL", (account,)).fetchone()[0]

def items(db, account):
    return db.execute("SELECT a.*" + VISIBLE + " ORDER BY a.id DESC LIMIT 80", (account,)).fetchall()

def open_item(db, account, item_id, now):
    row = db.execute("SELECT a.*" + VISIBLE + " AND a.id=?", (account,item_id)).fetchone()
    if row is None:
        return None
    db.execute("UPDATE notifications SET read_at=COALESCE(read_at,?) WHERE id=? AND recipient=?",
               (now, item_id, account))
    suffix = "/contrato" if row["kind"].startswith("contract_") else ""
    return f"/{ROUTES[row['target']]}/{row['item']}{suffix}"

def clear(db, account, now):
    db.execute("UPDATE notifications SET read_at=? WHERE recipient=? AND read_at IS NULL", (now,account))

def approaching_review(db, account, now):
    return db.execute("""SELECT p.id,p.title,d.sent FROM projects p
        JOIN project_clients c ON c.project=p.id JOIN accounts u ON u.id=c.account
        JOIN deliveries d ON d.project=p.id
        WHERE c.account=? AND p.owner<>c.account AND p.client_email=u.email
        AND d.version=(SELECT MAX(x.version) FROM deliveries x WHERE x.project=p.id)
        AND d.stage='waiting' AND d.sent<=?
        AND NOT EXISTS(SELECT 1 FROM delivery_access_issues i WHERE i.project=p.id
                       AND i.version=d.version AND i.resolved IS NULL)
        ORDER BY d.sent LIMIT 30""", (account,now-2*86400)).fetchall()
