"""
Banco de dados SQLite da Rey Pizzaria.

Substitui o antigo data.json. Continua entregando os mesmos dicionários
Python que o app.py já sabe usar, então o resto do código quase não muda.

Diferença importante em relação ao JSON:
- Registrar uma venda agora é UM INSERT numa linha da tabela `sales`,
  não uma reescrita do arquivo inteiro. Isso é o que evita que duas vendas
  ao mesmo tempo se atropelem ou corrompam os dados.
- O SQLite cuida sozinho de travar a escrita quando duas requisições
  chegam ao mesmo tempo (uma espera meio milissegundo pela outra, em vez
  de corromper o arquivo).

O arquivo do banco (pizzaria.db) fica na mesma pasta do projeto.
"""

import sqlite3
import json
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FUSO_LOJA = ZoneInfo("America/Sao_Paulo")

BASE_PATH = os.path.dirname(os.path.abspath(__file__))

# Pasta onde ficam os dados que NÃO podem se perder (banco e fotos enviadas).
# No Render, defina DATA_DIR=/var/data (o Mount Path do Persistent Disk).
# Sem a variável, usa a pasta do projeto, como antes (bom para rodar local).
DATA_DIR = os.environ.get("DATA_DIR") or BASE_PATH
os.makedirs(DATA_DIR, exist_ok=True)

DB_PATH = os.path.join(DATA_DIR, "pizzaria.db")
OLD_JSON_PATH = os.path.join(BASE_PATH, "data.json")

SCHEMA = """
CREATE TABLE IF NOT EXISTS store (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT '',
    logo TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    hours_open TEXT NOT NULL DEFAULT '18:00',
    hours_close TEXT NOT NULL DEFAULT '20:00',
    force_status INTEGER,
    delivery_time TEXT NOT NULL DEFAULT '',
    min_order REAL NOT NULL DEFAULT 0,
    whatsapp_number TEXT NOT NULL DEFAULT '',
    print_agent_token TEXT NOT NULL DEFAULT '',
    bordas TEXT NOT NULL DEFAULT '[]',
    pix_key TEXT NOT NULL DEFAULT '',
    pix_name TEXT NOT NULL DEFAULT '',
    pix_city TEXT NOT NULL DEFAULT ''
);

-- Senha do entregador. Fica numa tabela própria (e não em "store") porque
-- save_menu_data() reescreve a linha inteira de "store" a cada salvamento do
-- cardápio e apagaria a senha.
CREATE TABLE IF NOT EXISTS courier_access (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password TEXT NOT NULL DEFAULT ''
);

-- Avisos do desenvolvedor para o administrador (novidades do sistema).
-- Tabela própria: o "Salvar" do cardápio não mexe nela.
CREATE TABLE IF NOT EXISTS dev_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    seen INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS today_post (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    promo_extra REAL NOT NULL DEFAULT 0,
    featured INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS promotions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    price REAL NOT NULL DEFAULT 0,
    slots_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    password TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pizza_sizes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    cm INTEGER NOT NULL DEFAULT 0,
    price REAL NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_id INTEGER,
    shift_name TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL,
    items_json TEXT NOT NULL DEFAULT '[]',
    total REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    customer_name TEXT NOT NULL DEFAULT '',
    customer_phone TEXT NOT NULL DEFAULT '',
    delivery_type TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    payment_method TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    items_json TEXT NOT NULL DEFAULT '[]',
    total REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pendente',
    printed_at TEXT,
    troco_paid_with REAL,
    troco_amount REAL,
    delivery_fee REAL,
    stage TEXT NOT NULL DEFAULT 'confirmado',
    stage_updated_at TEXT,
    track_token TEXT
);

-- Proteção do cardápio: cópia dos produtos ANTES de cada salvamento do admin
-- (para poder recuperar produtos apagados) e um contador de "revisão" que
-- impede uma tela desatualizada de sobrescrever alterações mais novas.
CREATE TABLE IF NOT EXISTS menu_backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    item_count INTEGER NOT NULL DEFAULT 0,
    items_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Noite de entregas do entregador: abre quando ele entra (login) e fecha
-- quando ele toca em "Fechar entregas". O contador é incrementado na hora
-- em que uma entrega é confirmada (1 UPDATE), então não depende do horário
-- (a pizzaria vai das 18h às 2h) nem de o admin apagar o histórico depois.
CREATE TABLE IF NOT EXISTS courier_shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    closed_at TEXT,
    deliveries INTEGER NOT NULL DEFAULT 0,
    fees REAL NOT NULL DEFAULT 0
);

-- Cada entrega confirmada na noite do entregador (cópia dos dados do pedido
-- no momento da entrega). É uma CÓPIA independente: continua aqui mesmo que o
-- admin use "Apagar histórico", e nunca guarda o telefone do cliente.
CREATE TABLE IF NOT EXISTS courier_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    customer_name TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    delivery_fee REAL NOT NULL DEFAULT 0,
    delivered_at TEXT NOT NULL
);

-- Registro de abertura/fechamento da loja. "Hoje" no admin = a NOITE atual
-- (a pizzaria vai das 18h às 2h), então os cortes vêm daqui e não da data.
CREATE TABLE IF NOT EXISTS store_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opened_at TEXT NOT NULL,
    closed_at TEXT
);

-- Pedidos feitos pelos funcionários em /funcionarios (mesa ou retirada).
-- O pedido em si fica em orders; aqui só a ligação com a noite da loja,
-- para a tela dos funcionários listar "pedidos desta noite".
CREATE TABLE IF NOT EXISTS staff_orders (
    order_id INTEGER PRIMARY KEY,
    store_session_id INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_staff_orders_session ON staff_orders(store_session_id);

-- Pedidos de acesso a /funcionarios: a pessoa digita o nome e o admin aceita
-- ou recusa. Valem só para a noite (store_sessions) em que foram feitos.
CREATE TABLE IF NOT EXISTS staff_access_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_session_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    token TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

-- Aparelhos do entregador que ativaram os avisos (push) para receber
-- "pedido pronto" mesmo com o navegador fechado.
CREATE TABLE IF NOT EXISTS push_subs (
    endpoint TEXT PRIMARY KEY,
    sub_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Aparelhos de CLIENTES que pediram para ser avisados do status de um pedido.
-- Separado de push_subs: o alarme do entregador manda para todas aquelas.
CREATE TABLE IF NOT EXISTS order_push_subs (
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL,
    sub_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (order_id, endpoint)
);

"""


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL: permite que leituras (menu do cliente) e escritas (uma venda)
    # aconteçam ao mesmo tempo sem se bloquear.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Cria as tabelas se não existirem. Se o banco está vazio e existe um
    data.json antigo, migra os dados de lá uma única vez."""
    conn = get_connection()
    conn.executescript(SCHEMA)
    # Versão de teste antiga (popup para clientes), já descartada.
    conn.execute("DROP TABLE IF EXISTS announcement")
    conn.commit()

    # Se o banco já existia de uma versão anterior (antes da coluna
    # whatsapp_number existir), adiciona a coluna sem apagar nada.
    existing_columns = [r["name"] for r in conn.execute("PRAGMA table_info(store)").fetchall()]
    if "whatsapp_number" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN whatsapp_number TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if "print_agent_token" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN print_agent_token TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if "bordas" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN bordas TEXT NOT NULL DEFAULT '[]'")
        conn.commit()
    if "pix_key" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN pix_key TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if "pix_name" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN pix_name TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if "pix_city" not in existing_columns:
        conn.execute("ALTER TABLE store ADD COLUMN pix_city TEXT NOT NULL DEFAULT ''")
        conn.commit()

    # Troco (vuelto): colunas novas na tabela orders, para bancos criados
    # antes desse recurso existir.
    existing_order_columns = [r["name"] for r in conn.execute("PRAGMA table_info(orders)").fetchall()]
    if "troco_paid_with" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN troco_paid_with REAL")
        conn.commit()
    if "troco_amount" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN troco_amount REAL")
        conn.commit()
    if "delivery_fee" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN delivery_fee REAL")
        conn.commit()

    # Telefone do cliente: coluna nova, para bancos criados antes desse
    # recurso existir (pedidos antigos ficam com telefone em branco).
    if "customer_phone" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN customer_phone TEXT NOT NULL DEFAULT ''")
        conn.commit()

    # Etapas do pedido (painel da cozinha): confirmado -> pronto -> em_rota
    # -> entregue. Pedidos antigos (de antes desse recurso) entram como
    # 'entregue' pra não lotar o painel da cozinha com pedidos velhos.
    if "stage" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN stage TEXT NOT NULL DEFAULT 'confirmado'")
        conn.execute("UPDATE orders SET stage = 'entregue'")
        conn.commit()
    if "stage_updated_at" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN stage_updated_at TEXT")
        conn.commit()
    if "track_token" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN track_token TEXT")
        conn.commit()
    # Alerta de preço (modo observação): só ACRESCENTA colunas; pedidos
    # antigos ficam sem alerta ('' / NULL).
    if "price_alert" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN price_alert TEXT NOT NULL DEFAULT ''")
        conn.commit()
    if "server_total" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN server_total REAL")
        conn.commit()

    # Chave de repetição: se o navegador reenviar o mesmo pedido (internet caiu
    # na resposta), devolvemos o que já existe em vez de criar outro.
    if "client_ref" not in existing_order_columns:
        conn.execute("ALTER TABLE orders ADD COLUMN client_ref TEXT")
        conn.commit()

    # Disponibilidade (produto "esgotado"): coluna nova na tabela items,
    # para bancos criados antes desse recurso existir. Todo item antigo
    # entra como disponível (1), pra não sumir nada do cardápio.
    existing_item_columns = [r["name"] for r in conn.execute("PRAGMA table_info(items)").fetchall()]
    if "available" not in existing_item_columns:
        conn.execute("ALTER TABLE items ADD COLUMN available INTEGER NOT NULL DEFAULT 1")
        conn.commit()

    # Índices (só acrescentam; depois das colunas acima, que bancos antigos
    # ganham por ALTER TABLE). Aceleram o acompanhamento do pedido, a cozinha,
    # a fila de impressão e os fechamentos de turno do entregador.
    for statement in (
        "CREATE INDEX IF NOT EXISTS idx_orders_track_token ON orders(track_token)",
        "CREATE INDEX IF NOT EXISTS idx_orders_stage ON orders(stage)",
        "CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status)",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_client_ref ON orders(client_ref) WHERE client_ref IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_courier_deliveries_shift_id ON courier_deliveries(shift_id)",
        "CREATE INDEX IF NOT EXISTS idx_courier_shifts_closed_at ON courier_shifts(closed_at)",
    ):
        conn.execute(statement)
    conn.commit()

    row = conn.execute("SELECT COUNT(*) AS c FROM store").fetchone()
    is_empty = row["c"] == 0

    # Tamanhos de pizza: se ainda não existe nenhum (banco novo, ou banco
    # de uma versão anterior a esse recurso), cria os padrões da Rey
    # Pizzaria. O admin pode depois editar os preços e nomes.
    sizes_count = conn.execute("SELECT COUNT(*) AS c FROM pizza_sizes").fetchone()["c"]
    if sizes_count == 0:
        conn.executemany(
            "INSERT INTO pizza_sizes (id, name, cm, price, sort_order) VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Broto", 25, 20.0, 1),
                (2, "Média", 30, 30.0, 2),
                (3, "Grande", 40, 40.0, 3),
                (4, "Família", 45, 50.0, 4),
            ],
        )
        conn.commit()

    conn.close()

    if is_empty and os.path.exists(OLD_JSON_PATH):
        _migrate_from_json()
    elif is_empty:
        # Sem data.json para migrar (banco novo, ou o arquivo já foi
        # migrado antes e renomeado para data.json.migrado): garante que
        # sempre exista uma linha padrão em `store` e em `today_post`,
        # senão load_data() devolve {} pra elas e o site quebra ao
        # checar se está aberto (store) ou ao mostrar o post do dia.
        conn = get_connection()
        conn.execute(
            """INSERT OR IGNORE INTO store
            (id, name, logo, address, hours_open, hours_close, force_status, delivery_time, min_order, whatsapp_number, print_agent_token)
            VALUES (1, '', '', '', '18:00', '20:00', NULL, '', 0, '', '')"""
        )
        conn.execute(
            "INSERT OR IGNORE INTO today_post (id, title, text, image) VALUES (1, '', '', '')"
        )
        conn.commit()
        conn.close()


def _migrate_from_json():
    with open(OLD_JSON_PATH, "r", encoding="utf-8") as f:
        old = json.load(f)

    conn = get_connection()
    store = old.get("store", {})
    hours = store.get("hours", {})
    conn.execute(
        """INSERT OR REPLACE INTO store
        (id, name, logo, address, hours_open, hours_close, force_status, delivery_time, min_order, whatsapp_number, print_agent_token)
        VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            store.get("name", ""),
            store.get("logo", ""),
            store.get("address", ""),
            hours.get("open", "18:00"),
            hours.get("close", "20:00"),
            _bool_to_int_or_none(store.get("force_status")),
            store.get("delivery_time", ""),
            float(store.get("min_order", 0) or 0),
            store.get("whatsapp_number", ""),
            store.get("print_agent_token", ""),
        ),
    )

    post = old.get("today_post", {})
    conn.execute(
        "INSERT OR REPLACE INTO today_post (id, title, text, image) VALUES (1, ?, ?, ?)",
        (post.get("title", ""), post.get("text", ""), post.get("image", "")),
    )

    for item in old.get("items", []):
        conn.execute(
            """INSERT OR REPLACE INTO items
            (id, category, name, price, description, image, promo_extra, featured)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(item["id"]),
                item.get("category", ""),
                item.get("name", ""),
                float(item.get("price", 0) or 0),
                item.get("description", ""),
                item.get("image", ""),
                float(item.get("promo_extra", 0) or 0),
                1 if item.get("featured") else 0,
            ),
        )

    for promo in old.get("promotions", []):
        conn.execute(
            """INSERT OR REPLACE INTO promotions
            (id, name, description, image, price, slots_json)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (
                int(promo["id"]),
                promo.get("name", ""),
                promo.get("description", ""),
                promo.get("image", ""),
                float(promo.get("price", 0) or 0),
                json.dumps(promo.get("slots", []), ensure_ascii=False),
            ),
        )

    for shift in old.get("shifts", []):
        conn.execute(
            "INSERT OR REPLACE INTO shifts (id, name, password) VALUES (?, ?, ?)",
            (int(shift["id"]), shift.get("name", ""), shift.get("password", "")),
        )

    for sale in old.get("sales", []):
        conn.execute(
            """INSERT OR REPLACE INTO sales (id, shift_id, shift_name, timestamp, items_json, total)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (
                int(sale["id"]),
                sale.get("shift_id"),
                sale.get("shift_name", ""),
                sale.get("timestamp", ""),
                json.dumps(sale.get("items", []), ensure_ascii=False),
                float(sale.get("total", 0) or 0),
            ),
        )

    conn.commit()
    conn.close()

    backup_path = OLD_JSON_PATH + ".migrado"
    if not os.path.exists(backup_path):
        os.rename(OLD_JSON_PATH, backup_path)


def _bool_to_int_or_none(value):
    if value is None:
        return None
    return 1 if value else 0


def _int_to_bool_or_none(value):
    if value is None:
        return None
    return bool(value)


# ---------- bordas (bordas recheadas de pizza) ----------

_DEFAULT_BORDAS = [
    {"id": 1, "name": "Catupiry", "price": 10.0},
    {"id": 2, "name": "Cheddar", "price": 10.0},
]


def _load_bordas(store_row):
    raw = store_row["bordas"] if "bordas" in store_row.keys() else None
    if not raw:
        return list(_DEFAULT_BORDAS)
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return list(_DEFAULT_BORDAS)
    if not isinstance(parsed, list) or not parsed:
        return list(_DEFAULT_BORDAS)
    return parsed


# ---------- leitura ----------

BUILTIN_CATEGORIES = ("pizza", "salgado", "bebida")


def _recover_missing_sections(sections, items):
    """Seções extras criadas no admin precisam existir junto com seus
    produtos. Se algum produto aponta para uma categoria "sec-N" que não tem
    seção (acontecia porque o servidor antigo não guardava as seções), cria a
    seção na hora com o nome "Seção N" - o dono pode renomear no admin."""
    known = {s["category"] for s in sections}
    out = list(sections)
    for it in items:
        cat = it.get("category", "")
        if not cat or cat in BUILTIN_CATEGORIES or cat in known:
            continue
        digits = "".join(ch for ch in cat if ch.isdigit())
        sid = int(digits) if digits else max([s["id"] for s in out] + [0]) + 1
        while any(s["id"] == sid for s in out):
            sid += 1
        out.append({"id": sid, "category": cat, "name": f"Seção {digits or sid}"})
        known.add(cat)
    return out


def load_data(include_sales=True):
    """Devolve o mesmo formato de dicionário que o antigo data.json tinha,
    para que o resto do app.py não precise mudar sua lógica interna.

    include_sales=False não lê a tabela de vendas (cresce a cada venda e cada
    linha passa por json.loads): "sales" volta como lista vazia. Use nas rotas
    que não precisam das vendas (cardápio público, criar pedido...)."""
    conn = get_connection()
    try:
        store_row = conn.execute("SELECT * FROM store WHERE id = 1").fetchone()
        post_row = conn.execute("SELECT * FROM today_post WHERE id = 1").fetchone()
        item_rows = conn.execute("SELECT * FROM items ORDER BY id").fetchall()
        promo_rows = conn.execute("SELECT * FROM promotions ORDER BY id").fetchall()
        shift_rows = conn.execute("SELECT * FROM shifts ORDER BY id").fetchall()
        sale_rows = conn.execute("SELECT * FROM sales ORDER BY id").fetchall() if include_sales else []
        size_rows = conn.execute("SELECT * FROM pizza_sizes ORDER BY sort_order, id").fetchall()
        section_rows = conn.execute("SELECT * FROM sections ORDER BY sort_order, id").fetchall()
    finally:
        conn.close()

    store = {
        "name": store_row["name"],
        "logo": store_row["logo"],
        "address": store_row["address"],
        "hours": {"open": store_row["hours_open"], "close": store_row["hours_close"]},
        "force_status": _int_to_bool_or_none(store_row["force_status"]),
        "delivery_time": store_row["delivery_time"],
        "min_order": store_row["min_order"],
        "whatsapp_number": store_row["whatsapp_number"],
        "print_agent_token": store_row["print_agent_token"],
        "bordas": _load_bordas(store_row),
        "pix_key": store_row["pix_key"],
        "pix_name": store_row["pix_name"],
        "pix_city": store_row["pix_city"],
    } if store_row else {}
    if store:
        options_conn = get_connection()
        try:
            store["order_options"] = _order_options(options_conn)
        finally:
            options_conn.close()

    today_post = {
        "title": post_row["title"],
        "text": post_row["text"],
        "image": post_row["image"],
    } if post_row else {}

    items = [
        {
            "id": r["id"],
            "category": r["category"],
            "name": r["name"],
            "price": r["price"],
            "description": r["description"],
            "image": r["image"],
            "promo_extra": r["promo_extra"],
            "featured": bool(r["featured"]),
            "available": bool(r["available"]),
        }
        for r in item_rows
    ]

    promotions = [
        {
            "id": r["id"],
            "name": r["name"],
            "description": r["description"],
            "image": r["image"],
            "price": r["price"],
            "slots": json.loads(r["slots_json"]),
        }
        for r in promo_rows
    ]

    shifts = [
        {"id": r["id"], "name": r["name"], "password": r["password"]}
        for r in shift_rows
    ]

    sales = [
        {
            "id": r["id"],
            "shift_id": r["shift_id"],
            "shift_name": r["shift_name"],
            "timestamp": r["timestamp"],
            "items": json.loads(r["items_json"]),
            "total": r["total"],
        }
        for r in sale_rows
    ]

    pizza_sizes = [
        {"id": r["id"], "name": r["name"], "cm": r["cm"], "price": r["price"]}
        for r in size_rows
    ]

    sections = [
        {"id": r["id"], "category": r["category"], "name": r["name"]}
        for r in section_rows
    ]
    sections = _recover_missing_sections(sections, items)

    return {
        "store": store,
        "today_post": today_post,
        "items": items,
        "promotions": promotions,
        "shifts": shifts,
        "sales": sales,
        "pizza_sizes": pizza_sizes,
        "sections": sections,
    }


# ---------- escrita (painel do admin: cardápio, turnos, loja) ----------

class StaleMenuError(Exception):
    """A tela do admin está desatualizada: o cardápio foi alterado (em outra
    aba ou aparelho) depois que ela foi carregada."""


MENU_BACKUP_KEEP = 40


def get_menu_revision(conn=None):
    close = conn is None
    conn = conn or get_connection()
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'menu_revision'").fetchone()
        return int(row["value"]) if row else 0
    finally:
        if close:
            conn.close()


def _bump_menu_revision(conn):
    new_value = get_menu_revision(conn) + 1
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('menu_revision', ?)", (str(new_value),))
    return new_value


def _snapshot_items(conn):
    """Guarda uma cópia dos produtos atuais em menu_backups (se houver
    produtos e se forem diferentes da última cópia). Mantém só as últimas."""
    rows = conn.execute("SELECT * FROM items ORDER BY id").fetchall()
    if not rows:
        return
    items = [dict(r) for r in rows]
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True)
    last = conn.execute("SELECT items_json FROM menu_backups ORDER BY id DESC LIMIT 1").fetchone()
    if last and last["items_json"] == payload:
        return
    conn.execute(
        "INSERT INTO menu_backups (created_at, item_count, items_json) VALUES (?, ?, ?)",
        (datetime_now_iso(), len(items), payload),
    )
    conn.execute(
        "DELETE FROM menu_backups WHERE id NOT IN (SELECT id FROM menu_backups ORDER BY id DESC LIMIT ?)",
        (MENU_BACKUP_KEEP,),
    )


def list_menu_backups(limit=15):
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, created_at, item_count, items_json FROM menu_backups ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        result = []
        for r in rows:
            counts = {}
            try:
                for it in json.loads(r["items_json"]):
                    counts[it.get("category", "")] = counts.get(it.get("category", ""), 0) + 1
            except (TypeError, ValueError):
                pass
            result.append({"id": r["id"], "created_at": r["created_at"], "item_count": r["item_count"], "counts": counts})
        return result
    finally:
        conn.close()


def restore_missing_items(backup_id):
    """Devolve ao cardápio os produtos que existem no backup e NÃO existem
    mais (comparando categoria + nome). Não apaga nem altera nada do que já
    está lá. Os produtos recuperados ganham ids novos (os ids antigos podem
    já ter sido usados por produtos criados depois).
    Devolve (lista de nomes recuperados, nova revisão) ou None se o backup não existe."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT items_json FROM menu_backups WHERE id = ?", (backup_id,)).fetchone()
        if not row:
            conn.rollback()
            return None
        backup_items = json.loads(row["items_json"])
        _snapshot_items(conn)   # segurança: guarda também o estado de agora
        current = conn.execute("SELECT id, category, name FROM items").fetchall()
        known = {(c["category"], str(c["name"]).strip().lower()) for c in current}
        next_id = max([c["id"] for c in current] + [0]) + 1
        restored = []
        for it in backup_items:
            key = (it.get("category", ""), str(it.get("name", "")).strip().lower())
            if key in known:
                continue
            known.add(key)
            conn.execute(
                """INSERT INTO items (id, category, name, price, description, image, promo_extra, featured, available)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    next_id, it.get("category", ""), it.get("name", ""), float(it.get("price", 0) or 0),
                    it.get("description", "") or "", it.get("image", "") or "",
                    float(it.get("promo_extra", 0) or 0), 1 if it.get("featured") else 0,
                    0 if it.get("available") in (0, False) else 1,
                ),
            )
            next_id += 1
            restored.append(it.get("name", ""))
        revision = _bump_menu_revision(conn) if restored else get_menu_revision(conn)
        conn.commit()
        return restored, revision
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_menu_data(new_data, expected_revision=None):
    """Substitui loja, post do dia, itens, promoções e turnos.
    NÃO mexe na tabela de vendas — essa é só via insert_sale(), para nunca
    travar o registro de vendas por causa de uma edição do admin.

    Proteções: (1) se 'expected_revision' não for a revisão atual, alguém
    alterou o cardápio depois que essa tela foi carregada -> StaleMenuError
    e NADA é salvo; (2) antes de substituir os produtos, guarda uma cópia
    deles em menu_backups. Devolve a nova revisão."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")   # trava outras escritas durante o salvamento
        if expected_revision is not None and get_menu_revision(conn) != expected_revision:
            raise StaleMenuError()
        _snapshot_items(conn)
        store = new_data.get("store", {})
        hours = store.get("hours", {})
        # O token da impressora só muda pelo botão "Gerar novo token"
        # (set_print_agent_token). Salvar o cardápio mantém o atual: antes, uma
        # aba velha do admin devolvia o token antigo e a impressora parava.
        token_row = conn.execute("SELECT print_agent_token FROM store WHERE id = 1").fetchone()
        current_token = token_row["print_agent_token"] if token_row else ""
        conn.execute(
            """INSERT OR REPLACE INTO store
            (id, name, logo, address, hours_open, hours_close, force_status, delivery_time, min_order, whatsapp_number, print_agent_token, bordas, pix_key, pix_name, pix_city)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                store.get("name", ""),
                store.get("logo", ""),
                store.get("address", ""),
                hours.get("open", "18:00"),
                hours.get("close", "20:00"),
                _bool_to_int_or_none(store.get("force_status")),
                store.get("delivery_time", ""),
                float(store.get("min_order", 0) or 0),
                store.get("whatsapp_number", ""),
                current_token or "",
                json.dumps(store.get("bordas") if isinstance(store.get("bordas"), list) else [], ensure_ascii=False),
                store.get("pix_key", ""),
                store.get("pix_name", ""),
                store.get("pix_city", ""),
            ),
        )

        post = new_data.get("today_post", {})
        conn.execute(
            "INSERT OR REPLACE INTO today_post (id, title, text, image) VALUES (1, ?, ?, ?)",
            (post.get("title", ""), post.get("text", ""), post.get("image", "")),
        )

        conn.execute("DELETE FROM items")
        for item in new_data.get("items", []):
            conn.execute(
                """INSERT INTO items (id, category, name, price, description, image, promo_extra, featured, available)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    int(item["id"]),
                    item.get("category", ""),
                    item.get("name", ""),
                    float(item.get("price", 0) or 0),
                    item.get("description", ""),
                    item.get("image", ""),
                    float(item.get("promo_extra", 0) or 0),
                    1 if item.get("featured") else 0,
                    0 if item.get("available") is False else 1,
                ),
            )

        conn.execute("DELETE FROM promotions")
        for promo in new_data.get("promotions", []):
            conn.execute(
                """INSERT INTO promotions (id, name, description, image, price, slots_json)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    int(promo["id"]),
                    promo.get("name", ""),
                    promo.get("description", ""),
                    promo.get("image", ""),
                    float(promo.get("price", 0) or 0),
                    json.dumps(promo.get("slots", []), ensure_ascii=False),
                ),
            )

        conn.execute("DELETE FROM shifts")
        for shift in new_data.get("shifts", []):
            conn.execute(
                "INSERT INTO shifts (id, name, password) VALUES (?, ?, ?)",
                (int(shift["id"]), shift.get("name", ""), shift.get("password", "")),
            )

        if "pizza_sizes" in new_data:
            conn.execute("DELETE FROM pizza_sizes")
            for order, size in enumerate(new_data.get("pizza_sizes", [])):
                conn.execute(
                    "INSERT INTO pizza_sizes (id, name, cm, price, sort_order) VALUES (?, ?, ?, ?, ?)",
                    (
                        int(size["id"]),
                        size.get("name", ""),
                        int(size.get("cm", 0) or 0),
                        float(size.get("price", 0) or 0),
                        order,
                    ),
                )

        # Seções extras (ex.: Sobremesas). Só mexe se o admin mandou a lista.
        # Toda categoria extra que tenha produtos ganha uma seção, mesmo que
        # a lista venha incompleta: assim nenhum produto fica "órfão".
        if "sections" in new_data:
            clean = []
            for sec in new_data.get("sections") or []:
                if not isinstance(sec, dict):
                    continue
                category = str(sec.get("category") or "").strip()
                name = str(sec.get("name") or "").strip()[:60]
                try:
                    sid = int(sec.get("id"))
                except (TypeError, ValueError):
                    continue
                if (category and name and category not in BUILTIN_CATEGORIES
                        and all(c["category"] != category and c["id"] != sid for c in clean)):
                    clean.append({"id": sid, "category": category, "name": name})
            clean = _recover_missing_sections(clean, new_data.get("items", []))
            conn.execute("DELETE FROM sections")
            for order, sec in enumerate(clean):
                conn.execute(
                    "INSERT INTO sections (id, category, name, sort_order) VALUES (?, ?, ?, ?)",
                    (sec["id"], sec["category"], sec["name"], order),
                )

        revision = _bump_menu_revision(conn)
        conn.commit()
        return revision
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_item_availability(item_id, available):
    """Liga/desliga um único produto (marcar como 'esgotado' e voltar a
    disponibilizar), sem precisar reescrever o cardápio inteiro. Usado pelo
    botão rápido do admin, que aplica na hora, sem precisar clicar em Salvar."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE items SET available = ? WHERE id = ?",
            (1 if available else 0, int(item_id)),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def set_item_featured(item_id, featured):
    """Liga/desliga o destaque ("Mais pedidos") de um produto, na hora."""
    conn = get_connection()
    try:
        cursor = conn.execute("UPDATE items SET featured = ? WHERE id = ?", (1 if featured else 0, int(item_id)))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def set_store_force_status(force_status):
    """Grava só o status da loja (None = automático, True/False = forçado)."""
    conn = get_connection()
    try:
        conn.execute("UPDATE store SET force_status = ? WHERE id = 1", (_bool_to_int_or_none(force_status),))
        conn.commit()
    finally:
        conn.close()


def _order_options(conn):
    """Entrega, retirada e categorias desligadas pelo admin."""
    row = conn.execute("SELECT value FROM meta WHERE key = 'order_options'").fetchone()
    saved = json.loads(row["value"]) if row else {}
    return {"delivery": saved.get("delivery", True), "pickup": saved.get("pickup", True),
            "off": saved.get("off", [])}


def set_order_option(key, enabled):
    """key: "delivery", "pickup" ou o nome de uma categoria."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        options = _order_options(conn)
        if key in ("delivery", "pickup"):
            options[key] = enabled
        else:
            off = set(options["off"]) - {key}
            options["off"] = sorted(off if enabled else off | {key})
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('order_options', ?)",
                     (json.dumps(options),))
        conn.commit()
        return options
    finally:
        conn.close()


# ---------- escrita (funcionários: uma venda por vez) ----------

def insert_sale(sale):
    """Insere UMA venda. É só isso que acontece quando um funcionário
    registra uma venda — nunca reescreve o restante dos dados."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            """INSERT INTO sales (shift_id, shift_name, timestamp, items_json, total)
            VALUES (?, ?, ?, ?, ?)""",
            (
                sale.get("shift_id"),
                sale.get("shift_name", ""),
                sale.get("timestamp", ""),
                json.dumps(sale.get("items", []), ensure_ascii=False),
                float(sale.get("total", 0) or 0),
            ),
        )
        conn.commit()
        new_id = cursor.lastrowid
        return new_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------- pedidos do cliente (fila de impressão) ----------
#
# Quando o cliente confirma o pedido no carrinho, o navegador manda o
# pedido para cá (POST /api/pedidos) E abre o WhatsApp. O agente de
# impressão que roda no computador da pizzaria (imprimir_agent.py) fica
# perguntando pra cá "tem pedido novo?" (GET /api/pedidos/pendentes) a
# cada poucos segundos, e quando acha um, manda pra impressora térmica
# e avisa que já imprimiu (POST /api/pedidos/<id>/impresso).

def insert_order(order):
    """Grava um pedido novo do cliente, status inicial 'pendente'."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            """INSERT INTO orders
            (created_at, customer_name, customer_phone, delivery_type, address, payment_method, notes, items_json, total, status, troco_paid_with, troco_amount, delivery_fee, stage, stage_updated_at, track_token, price_alert, server_total, client_ref)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pendente', ?, ?, ?, 'confirmado', ?, ?, ?, ?, ?)""",
            (
                order.get("created_at"),
                order.get("customer_name", ""),
                order.get("customer_phone", ""),
                order.get("delivery_type", ""),
                order.get("address", ""),
                order.get("payment_method", ""),
                order.get("notes", ""),
                json.dumps(order.get("items", []), ensure_ascii=False),
                float(order.get("total", 0) or 0),
                order.get("troco_paid_with"),
                order.get("troco_amount"),
                order.get("delivery_fee"),
                order.get("created_at"),
                order.get("track_token"),
                order.get("price_alert") or "",
                order.get("server_total"),
                order.get("client_ref"),
            ),
        )
        conn.commit()
        return cursor.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_order_by_client_ref(client_ref):
    """{"id", "track_token"} do pedido já gravado com essa chave, ou None."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT id, track_token FROM orders WHERE client_ref = ?", (client_ref,)).fetchone()
    finally:
        conn.close()
    return {"id": row["id"], "track_token": row["track_token"]} if row else None


def _order_row_to_dict(r):
    return {
        "id": r["id"],
        "created_at": r["created_at"],
        "customer_name": r["customer_name"],
        "customer_phone": r["customer_phone"] if "customer_phone" in r.keys() else "",
        "delivery_type": r["delivery_type"],
        "address": r["address"],
        "payment_method": r["payment_method"],
        "notes": r["notes"],
        "items": json.loads(r["items_json"]),
        "total": r["total"],
        "status": r["status"],
        "printed_at": r["printed_at"],
        "troco_paid_with": r["troco_paid_with"],
        "troco_amount": r["troco_amount"],
        "delivery_fee": r["delivery_fee"],
        "stage": r["stage"],
        "stage_updated_at": r["stage_updated_at"],
        "price_alert": r["price_alert"] if "price_alert" in r.keys() else "",
        "server_total": r["server_total"] if "server_total" in r.keys() else None,
    }


# ---------- etapas do pedido (painel da cozinha + acompanhamento do cliente) ----------
#
#   confirmado -> pronto -> em_rota -> entregue
#
# Pedido de retirada não passa por 'em_rota' (vai de 'pronto' direto para
# 'entregue'). A coluna 'stage' é independente da coluna 'status', que
# continua sendo só o controle de impressão (pendente/impresso).

DELIVERY_TYPE_VALUE = "Entrega (delivery)"
ORDER_STAGES = ["confirmado", "preparando", "pronto", "em_rota", "entregue"]


def next_stage(stage, delivery_type):
    if stage == "confirmado":
        return "preparando"
    if stage == "preparando":
        return "pronto"
    if stage == "pronto":
        return "em_rota" if delivery_type == DELIVERY_TYPE_VALUE else "entregue"
    if stage == "em_rota":
        return "entregue"
    return None


def list_kitchen_orders():
    """Pedidos em andamento (ainda não entregues nem cancelados), do mais
    antigo (primeiro a chegar) para o mais novo."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM orders WHERE stage NOT IN ('entregue', 'cancelado') ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()
    return [_order_row_to_dict(r) for r in rows]


def list_recent_cancelled_orders(minutes=15, limit=20):
    """Pedidos cancelados nos últimos minutos (aviso grande na cozinha)."""
    since = (now_store() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM orders WHERE stage = 'cancelado' AND stage_updated_at >= ? ORDER BY id DESC LIMIT ?",
            (since, limit),
        ).fetchall()
    finally:
        conn.close()
    return [_order_row_to_dict(r) for r in rows]


def cancel_order_by_token(token):
    """Cancelamento feito pelo CLIENTE (em /pedido/<código> ou /meus-pedidos).
    Só vale enquanto o pedido está em 'confirmado', ou seja, enquanto a cozinha
    ainda NÃO clicou em "iniciar preparo". É um único UPDATE condicionado à
    etapa: se a cozinha avançar o pedido no mesmo instante, só um dos dois
    ganha (nunca cancela um pedido que já entrou em preparo).
    Devolve o pedido atualizado, ou None se não deu pra cancelar."""
    if not token:
        return None
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE orders SET stage = 'cancelado', stage_updated_at = ?, customer_phone = '' WHERE track_token = ? AND stage = 'confirmado'",
            (datetime_now_iso(), token),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM orders WHERE track_token = ?", (token,)).fetchone()
        return _order_row_to_dict(row)
    finally:
        conn.close()


def cancel_order(order_id):
    """Cancela um pedido (ex.: trote, endereço errado, cliente desistiu).
    Sai do painel da cozinha e não entra nas pizzas vendidas do histórico do
    admin. Não cancela um pedido que já foi entregue ou já está cancelado.
    Devolve o pedido atualizado, ou None se não deu pra cancelar."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE orders SET stage = 'cancelado', stage_updated_at = ?, customer_phone = '' WHERE id = ? AND stage NOT IN ('entregue', 'cancelado')",
            (datetime_now_iso(), order_id),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return _order_row_to_dict(row)
    finally:
        conn.close()


_EDITABLE_ORDER_COLUMNS = (
    "customer_name", "customer_phone", "address", "payment_method", "notes",
    "delivery_fee", "troco_paid_with", "total",
)


def requeue_print(order_id):
    """Volta o pedido para a fila de impressão (o agente térmico o pega de novo
    em /api/pedidos/pendentes). Devolve o pedido atualizado, ou None se não existe
    ou está cancelado."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE orders SET status = 'pendente', printed_at = NULL WHERE id = ? AND stage != 'cancelado'",
            (order_id,),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return _order_row_to_dict(row)
    finally:
        conn.close()


def update_order_fields(order_id, fields, items=None):
    """Edita um pedido AINDA EM ANDAMENTO (nem entregue nem cancelado), num único
    UPDATE. `fields`: só colunas de _EDITABLE_ORDER_COLUMNS (já validadas pelo app).
    `items`: lista de {index, name, qty, unit_price}; cada item editado mantém as
    outras chaves do original (ex.: pizza_count) e é identificado pelo índice; os
    índices que não vierem na lista são removidos; item com index None é novo
    (name, qty, unit_price, pizza_count). O troco é recalculado.
    Devolve o pedido atualizado, None se não pode mais ser editado; ValueError se
    algum índice de item é inválido."""
    values = {k: v for k, v in fields.items() if k in _EDITABLE_ORDER_COLUMNS}
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ? AND stage NOT IN ('entregue', 'cancelado')", (order_id,)
        ).fetchone()
        if not row:
            conn.rollback()
            return None
        if items is not None:
            current = json.loads(row["items_json"])
            merged = []
            for edit in items:
                if edit["index"] is None:   # item novo, adicionado na edição
                    merged.append({
                        "name": edit["name"], "qty": edit["qty"], "unit_price": edit["unit_price"],
                        "pizza_count": edit.get("pizza_count", 0),
                    })
                    continue
                if not 0 <= edit["index"] < len(current):
                    raise ValueError("índice de item inválido")
                merged.append({**current[edit["index"]], "name": edit["name"], "qty": edit["qty"], "unit_price": edit["unit_price"]})
            values["items_json"] = json.dumps(merged, ensure_ascii=False)
        # Troco: só existe pagando em dinheiro e com valor que cobre o total.
        if values.get("payment_method", row["payment_method"]) != "Dinheiro":
            values["troco_paid_with"] = None
            values["troco_amount"] = None
        elif "troco_paid_with" in values or "total" in values:
            paid = values.get("troco_paid_with", row["troco_paid_with"])
            total = values.get("total", row["total"])
            if paid is not None and paid < total:
                paid = None
            values["troco_paid_with"] = paid
            values["troco_amount"] = round(paid - total, 2) if paid is not None else None
        if values:
            assignments = ", ".join(f"{column} = ?" for column in values)   # colunas vêm de whitelist
            conn.execute(
                f"UPDATE orders SET {assignments} WHERE id = ? AND stage NOT IN ('entregue', 'cancelado')",
                (*values.values(), order_id),
            )
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        conn.commit()
        return _order_row_to_dict(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_orders(order_ids):
    """Apaga em definitivo os pedidos com esses ids. Usado para limpar o
    histórico do dia no admin. Só apaga pedidos JÁ FINALIZADOS (entregues ou
    cancelados) mesmo que outro id venha na lista por engano — assim nunca
    some um pedido que ainda está em andamento (cozinha, entrega, ou que o
    cliente ainda está acompanhando pelo código dele)."""
    if not order_ids:
        return 0
    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in order_ids)
        cursor = conn.execute(
            f"DELETE FROM orders WHERE id IN ({placeholders}) AND stage IN ('entregue', 'cancelado')",
            list(order_ids),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def list_all_orders():
    """Todos os pedidos feitos pelo site (qualquer etapa, inclusive já
    entregues), do mais novo para o mais antigo. Usado no histórico de
    vendas do admin — diferente de list_kitchen_orders, que só mostra os
    que ainda estão em andamento."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    finally:
        conn.close()
    return [_order_row_to_dict(r) for r in rows]


def advance_order_stage(order_id, expected_stage):
    """Passa o pedido para a próxima etapa. 'expected_stage' é a etapa que
    a tela da cozinha estava mostrando: se outra pessoa já avançou o pedido
    (ou o botão foi tocado duas vezes), não avança de novo e devolve None.
    Devolve o pedido atualizado, ou None."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not row or row["stage"] != expected_stage:
            return None
        target = next_stage(row["stage"], row["delivery_type"])
        if not target:
            return None
        # Ao entregar, o pedido está finalizado: apaga o telefone do cliente,
        # já que não precisamos mais guardar esse dado pessoal.
        if target == "entregue":
            cursor = conn.execute(
                "UPDATE orders SET stage = ?, stage_updated_at = ?, customer_phone = '' WHERE id = ? AND stage = ?",
                (target, datetime_now_iso(), order_id, expected_stage),
            )
        else:
            cursor = conn.execute(
                "UPDATE orders SET stage = ?, stage_updated_at = ? WHERE id = ? AND stage = ?",
                (target, datetime_now_iso(), order_id, expected_stage),
            )
        if cursor.rowcount and target == "entregue" and row["delivery_type"] == DELIVERY_TYPE_VALUE:
            # Conta na noite de entregas aberta (se o entregador ainda não
            # entrou, não há noite aberta e nada é contado).
            conn.execute(
                "UPDATE courier_shifts SET deliveries = deliveries + 1, fees = fees + ? WHERE closed_at IS NULL",
                (float(row["delivery_fee"] or 0),),
            )
            # Mesma transação: cópia do detalhe da entrega (nome, taxa, endereço),
            # só se há noite aberta. Nunca o telefone.
            open_shift = conn.execute(
                "SELECT id FROM courier_shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if open_shift:
                conn.execute(
                    "INSERT INTO courier_deliveries (shift_id, order_id, customer_name, address, delivery_fee, delivered_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        open_shift["id"],
                        order_id,
                        row["customer_name"] or "",
                        row["address"] or "",
                        float(row["delivery_fee"] or 0),
                        datetime_now_iso(),
                    ),
                )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return _order_row_to_dict(row)
    finally:
        conn.close()


def get_order_stage(order_id):
    """Etapa atual do pedido (ou None se não existir)."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT stage FROM orders WHERE id = ?", (order_id,)).fetchone()
        return row["stage"] if row else None
    finally:
        conn.close()


def courier_pickup_order(order_id):
    """O entregador pegou o pedido pronto na cozinha: 'pronto' -> 'em_rota'.
    Só vale para pedidos de ENTREGA (retirada nunca passa por aqui) e é um
    único UPDATE condicionado à etapa, então dois toques não avançam duas vezes."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE orders SET stage = 'em_rota', stage_updated_at = ? WHERE id = ? AND stage = 'pronto' AND delivery_type = ?",
            (datetime_now_iso(), order_id, DELIVERY_TYPE_VALUE),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return _order_row_to_dict(row)
    finally:
        conn.close()


def get_order_by_token(token):
    if not token:
        return None
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM orders WHERE track_token = ?", (token,)).fetchone()
    finally:
        conn.close()
    return _order_row_to_dict(row) if row else None


def list_pending_orders():
    """Pedidos ainda não impressos, do mais antigo para o mais novo."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM orders WHERE status = 'pendente' AND stage != 'cancelado' ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()
    return [_order_row_to_dict(r) for r in rows]


def mark_order_printed(order_id):
    """Marca um pedido como impresso. Devolve False se o id não existia
    ou já estava marcado (evita reimprimir por engano)."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE orders SET status = 'impresso', printed_at = ? WHERE id = ? AND status = 'pendente'",
            (datetime_now_iso(), order_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def now_store():
    """Hora atual da loja (America/Sao_Paulo), sem fuso (naive). É a ÚNICA fonte
    de "agora" do sistema: o servidor roda em UTC e o que vai pro banco, as idades
    dos pedidos e os cortes de "hoje"/"7 dias" têm que usar a mesma hora."""
    return datetime.now(FUSO_LOJA).replace(tzinfo=None)


def datetime_now_iso():
    return now_store().isoformat(timespec="seconds")


def set_print_agent_token(token):
    """Grava o token que o agente de impressão usa para se autenticar,
    sem mexer no resto dos dados da loja."""
    conn = get_connection()
    try:
        conn.execute("UPDATE store SET print_agent_token = ? WHERE id = 1", (token,))
        conn.commit()
    finally:
        conn.close()


def migrate_plaintext_shift_passwords(hash_fn):
    """Troca por hash as senhas de turno que ainda estão em texto puro (vindas
    do data.json antigo ou de versões antigas). Só mexe na linha se ela ainda
    tem o mesmo texto puro (não pisa numa troca feita pelo admin no meio).
    Devolve quantas migrou."""
    conn = get_connection()
    try:
        migrated = 0
        for row in conn.execute("SELECT id, password FROM shifts").fetchall():
            plain = row["password"] or ""
            if not plain or plain.startswith(("pbkdf2:", "scrypt:")):
                continue
            new_hash = hash_fn(plain)
            if not new_hash or new_hash == plain:
                continue
            cur = conn.execute(
                "UPDATE shifts SET password = ? WHERE id = ? AND password = ?",
                (new_hash, row["id"], plain),
            )
            migrated += cur.rowcount
        conn.commit()
        return migrated
    finally:
        conn.close()


def get_courier_password():
    """Hash da senha do entregador ('' se o admin ainda não definiu.)"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT password FROM courier_access WHERE id = 1").fetchone()
        return row["password"] if row else ""
    finally:
        conn.close()


def set_courier_password(password_hash):
    """Grava o hash da senha do entregador, sem mexer no resto dos dados."""
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO courier_access (id, password) VALUES (1, ?)",
            (password_hash,),
        )
        conn.commit()
    finally:
        conn.close()


# ---------- avisos do desenvolvedor para o administrador ----------

def _dev_notice_row(r):
    return {
        "id": r["id"], "title": r["title"], "text": r["text"],
        "active": bool(r["active"]), "seen": bool(r["seen"]), "created_at": r["created_at"],
    }


def list_dev_notices(only_unseen=False):
    """Todos os avisos (ordem de criação). `only_unseen`: só os ativos que o
    administrador ainda não viu."""
    sql = "SELECT * FROM dev_notices"
    if only_unseen:
        sql += " WHERE active = 1 AND seen = 0"
    conn = get_connection()
    try:
        return [_dev_notice_row(r) for r in conn.execute(sql + " ORDER BY id").fetchall()]
    finally:
        conn.close()


def add_dev_notice(title, text, active=True):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO dev_notices (title, text, active, seen, created_at) VALUES (?, ?, ?, 0, ?)",
            (title, text, 1 if active else 0, datetime_now_iso()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_dev_notice(notice_id, title, text, active):
    """Atualiza um aviso. Se título ou texto mudaram, volta a ser 'não visto'
    para o administrador ler a versão nova. Devolve False se não existe."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT title, text FROM dev_notices WHERE id = ?", (notice_id,)).fetchone()
        if not row:
            return False
        changed = row["title"] != title or row["text"] != text
        conn.execute(
            "UPDATE dev_notices SET title = ?, text = ?, active = ?, seen = CASE WHEN ? THEN 0 ELSE seen END WHERE id = ?",
            (title, text, 1 if active else 0, 1 if changed else 0, notice_id),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def delete_dev_notice(notice_id):
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM dev_notices WHERE id = ?", (notice_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def mark_dev_notices_seen(ids):
    if not ids:
        return
    conn = get_connection()
    try:
        conn.execute(
            f"UPDATE dev_notices SET seen = 1 WHERE id IN ({','.join('?' * len(ids))})", ids
        )
        conn.commit()
    finally:
        conn.close()


def reset_dev_notices_seen():
    conn = get_connection()
    try:
        conn.execute("UPDATE dev_notices SET seen = 0")
        conn.commit()
    finally:
        conn.close()


# ---------- noite de entregas do entregador ----------

def _shift_row(r):
    if not r:
        return None
    return {
        "id": r["id"],
        "started_at": r["started_at"],
        "closed_at": r["closed_at"],
        "deliveries": r["deliveries"],
        "fees": r["fees"],
    }


def open_courier_shift(now_iso):
    """Abre a noite de entregas (se já houver uma aberta, devolve a mesma —
    entrar duas vezes ou de dois celulares não zera nem duplica a contagem)."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM courier_shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            cursor = conn.execute("INSERT INTO courier_shifts (started_at) VALUES (?)", (now_iso,))
            row = conn.execute("SELECT * FROM courier_shifts WHERE id = ?", (cursor.lastrowid,)).fetchone()
        conn.commit()
        return _shift_row(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_open_courier_shift():
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM courier_shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return _shift_row(row)
    finally:
        conn.close()


def close_courier_shift(now_iso):
    """Fecha a noite aberta e devolve o resumo (ou None se não havia)."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM courier_shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            conn.rollback()
            return None
        conn.execute("UPDATE courier_shifts SET closed_at = ? WHERE id = ?", (now_iso, row["id"]))
        row = conn.execute("SELECT * FROM courier_shifts WHERE id = ?", (row["id"],)).fetchone()
        conn.commit()
        return _shift_row(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_closed_courier_shifts(limit=30):
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM courier_shifts WHERE closed_at IS NOT NULL ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_shift_row(r) for r in rows]
    finally:
        conn.close()


def get_courier_shift(shift_id):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM courier_shifts WHERE id = ?", (shift_id,)).fetchone()
        return _shift_row(row)
    finally:
        conn.close()


def list_courier_deliveries(shift_id):
    """Detalhe das entregas de uma noite (nome, taxa, endereço, hora), em ordem
    de entrega. Nunca inclui telefone. Noites antigas (de antes deste recurso)
    voltam com lista vazia."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT order_id, customer_name, address, delivery_fee, delivered_at "
            "FROM courier_deliveries WHERE shift_id = ? ORDER BY id",
            (shift_id,),
        ).fetchall()
        return [
            {
                "order_id": r["order_id"],
                "customer_name": r["customer_name"],
                "address": r["address"],
                "delivery_fee": r["delivery_fee"],
                "delivered_at": r["delivered_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


# ---------- abertura/fechamento da loja (noites) ----------

def sync_store_session(is_open, now_iso, open_iso=None, close_iso=None, auto=False, first_open_iso=None):
    """Mantém store_sessions em sintonia com o estado da loja (idempotente):
    abre e não há sessão aberta -> INSERT; fecha e há uma aberta -> UPDATE closed_at.

    Em modo automático (auto=True) o app passa a hora PROGRAMADA mais recente
    (open_iso / close_iso), para que o corte da noite seja 18:00/02:00 e não a
    hora em que alguém abriu a página. Os horários são ajustados aqui dentro
    (na mesma transação) para nunca haver sessões sobrepostas nem fechamento
    antes da abertura. first_open_iso só vale para a primeira sessão da vida.
    Devolve "opened", "closed" ou None (nada mudou)."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        last = conn.execute("SELECT * FROM store_sessions ORDER BY id DESC LIMIT 1").fetchone()
        cur_open = last is not None and last["closed_at"] is None
        last_closed_at = last["closed_at"] if (last is not None and not cur_open) else None
        changed = None

        # Loja aberta pelo horário, mas a sessão aberta é de uma noite anterior
        # (ninguém acessou o site entre o fechamento e esta abertura): fecha a
        # velha no fechamento programado e abre a nova logo abaixo.
        if is_open and cur_open and auto and close_iso and last["opened_at"] < close_iso <= now_iso:
            conn.execute("UPDATE store_sessions SET closed_at = ? WHERE id = ?", (close_iso, last["id"]))
            cur_open = False
            last_closed_at = close_iso
            changed = "closed"

        if is_open and not cur_open:
            start = first_open_iso if (last is None and first_open_iso) else (open_iso if auto and open_iso else None)
            if not start or start > now_iso or (last_closed_at and start < last_closed_at):
                start = now_iso
            conn.execute("INSERT INTO store_sessions (opened_at) VALUES (?)", (start,))
            changed = "opened"
        elif not is_open and cur_open:
            end = close_iso if (auto and close_iso) else now_iso
            if end < last["opened_at"] or end > now_iso:
                end = now_iso
            conn.execute("UPDATE store_sessions SET closed_at = ? WHERE id = ?", (end, last["id"]))
            changed = "closed"
        conn.commit()
        return changed
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_current_store_session():
    """A sessão mais recente: a aberta (closed_at None) ou, se a loja está
    fechada agora, a última que fechou. None se nunca houve registro."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM store_sessions ORDER BY id DESC LIMIT 1").fetchone()
        return {"id": row["id"], "opened_at": row["opened_at"], "closed_at": row["closed_at"]} if row else None
    finally:
        conn.close()


def list_store_sessions_between(start_iso, end_iso):
    """Aberturas da loja que encostam no intervalo [start, end)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM store_sessions WHERE opened_at < ? AND (closed_at IS NULL OR closed_at > ?) ORDER BY id",
            (end_iso, start_iso),
        ).fetchall()
        return [{"id": r["id"], "opened_at": r["opened_at"], "closed_at": r["closed_at"]} for r in rows]
    finally:
        conn.close()


def courier_deliveries_between(start_iso, end_iso):
    """Entregas confirmadas pelo entregador no intervalo [start, end)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM courier_deliveries WHERE delivered_at >= ? AND delivered_at < ? ORDER BY delivered_at",
            (start_iso, end_iso),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_store_sessions(limit=10):
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM store_sessions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r["id"], "opened_at": r["opened_at"], "closed_at": r["closed_at"]} for r in rows]
    finally:
        conn.close()


# ---------- avisos push do entregador ----------

PUSH_SUBS_MAX = 5   # no máximo 5 aparelhos guardados (os mais novos)


def get_meta(key):
    conn = get_connection()
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def bump_meta_counter(key):
    """Soma 1 num contador guardado em meta (cria com 1) e devolve o novo valor."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        try:
            value = int(row["value"]) + 1 if row else 1
        except (TypeError, ValueError):
            value = 1
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, str(value)))
        conn.commit()
        return value
    finally:
        conn.close()


def get_shift_password(shift_id):
    """Hash da senha de um turno, ou None se o turno não existe mais."""
    try:
        shift_id = int(shift_id)
    except (TypeError, ValueError):
        return None
    conn = get_connection()
    try:
        row = conn.execute("SELECT password FROM shifts WHERE id = ?", (shift_id,)).fetchone()
        return row["password"] if row and row["password"] else None
    finally:
        conn.close()


def set_meta_if_absent(key, value):
    """Grava só se ainda não existir e devolve o valor que ficou (evita duas
    requisições simultâneas gerarem chaves diferentes)."""
    conn = get_connection()
    try:
        conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (key, value))
        conn.commit()
        return conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()["value"]
    finally:
        conn.close()


def save_push_sub(endpoint, sub_json):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO push_subs (endpoint, sub_json, created_at) VALUES (?, ?, ?)",
            (endpoint, sub_json, datetime_now_iso()),
        )
        conn.execute(
            "DELETE FROM push_subs WHERE endpoint NOT IN (SELECT endpoint FROM push_subs ORDER BY created_at DESC LIMIT ?)",
            (PUSH_SUBS_MAX,),
        )
        conn.commit()
    finally:
        conn.close()


def remove_push_sub(endpoint):
    conn = get_connection()
    try:
        conn.execute("DELETE FROM push_subs WHERE endpoint = ?", (endpoint,))
        conn.commit()
    finally:
        conn.close()


def list_push_subs():
    conn = get_connection()
    try:
        return [r["sub_json"] for r in conn.execute("SELECT sub_json FROM push_subs").fetchall()]
    finally:
        conn.close()


# ---------- acesso dos funcionários (/funcionarios) ----------
# O funcionário digita o nome; o admin aceita ou recusa. O acesso vale só até
# a loja fechar. Claiton entra com senha fixa (hash em meta, nunca no código).

CLAITON_KEY = "claiton_password_hash"
STAFF_REQUEST_MAX_PENDING = 20


def set_meta(key, value):
    conn = get_connection()
    try:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
        conn.commit()
    finally:
        conn.close()


def _request_row(r):
    return {"id": r["id"], "sid": r["store_session_id"], "name": r["name"], "token": r["token"],
            "status": r["status"], "created_at": r["created_at"]}


def create_staff_request(session_id, name, token):
    """Cria um pedido de acesso pendente. Devolve o id, ou None se já há pedidos demais."""
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        pending = conn.execute(
            "SELECT COUNT(*) AS c FROM staff_access_requests WHERE store_session_id = ? AND status = 'pending'",
            (session_id,),
        ).fetchone()["c"]
        if pending >= STAFF_REQUEST_MAX_PENDING:
            conn.rollback()
            return None
        cur = conn.execute(
            "INSERT INTO staff_access_requests (store_session_id, name, token, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
            (session_id, name, token, datetime_now_iso()),
        )
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_staff_request(request_id):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM staff_access_requests WHERE id = ?", (request_id,)).fetchone()
        return _request_row(row) if row else None
    finally:
        conn.close()


def list_staff_requests(session_id):
    """Pedidos pendentes e aceitos da noite (os recusados somem da lista)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM staff_access_requests WHERE store_session_id = ? AND status IN ('pending', 'approved') ORDER BY id",
            (session_id,),
        ).fetchall()
        return [_request_row(r) for r in rows]
    finally:
        conn.close()


def set_staff_request_status(request_id, session_id, status):
    """Aceita/recusa um pedido da noite `session_id`. False se não existe."""
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE staff_access_requests SET status = ? WHERE id = ? AND store_session_id = ?",
            (status, request_id, session_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def insert_staff_order(order_id, session_id, label, created_at):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO staff_orders (order_id, store_session_id, label, created_at) VALUES (?, ?, ?, ?)",
            (order_id, session_id, label, created_at),
        )
        conn.commit()
    finally:
        conn.close()


def list_staff_orders(session_id):
    """Pedidos dos funcionários nesta noite, mais novos primeiro."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT o.*, s.label AS staff_label FROM staff_orders s JOIN orders o ON o.id = s.order_id "
            "WHERE s.store_session_id = ? ORDER BY o.id DESC LIMIT 200",
            (session_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = _order_row_to_dict(r)
            d["staff_label"] = r["staff_label"]
            out.append(d)
        return out
    finally:
        conn.close()


def staff_order_session(order_id):
    """Noite (store_session_id) em que o funcionário fez o pedido, ou None."""
    conn = get_connection()
    try:
        row = conn.execute("SELECT store_session_id FROM staff_orders WHERE order_id = ?", (order_id,)).fetchone()
        return row["store_session_id"] if row else None
    finally:
        conn.close()


# ---------- avisos de status para o cliente (push por pedido) ----------

ORDER_PUSH_SUBS_MAX = 5      # aparelhos por pedido
ORDER_PUSH_SUBS_DAYS = 2     # limpeza de inscrições antigas


def save_order_push_sub(order_id, endpoint, sub_json):
    old = (now_store() - timedelta(days=ORDER_PUSH_SUBS_DAYS)).isoformat(timespec="seconds")
    conn = get_connection()
    try:
        conn.execute("DELETE FROM order_push_subs WHERE created_at < ?", (old,))
        conn.execute(
            "INSERT OR REPLACE INTO order_push_subs (order_id, endpoint, sub_json, created_at) VALUES (?, ?, ?, ?)",
            (order_id, endpoint, sub_json, datetime_now_iso()),
        )
        conn.execute(
            "DELETE FROM order_push_subs WHERE order_id = ? AND endpoint NOT IN "
            "(SELECT endpoint FROM order_push_subs WHERE order_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?)",
            (order_id, order_id, ORDER_PUSH_SUBS_MAX),
        )
        conn.commit()
    finally:
        conn.close()


def list_order_push_subs(order_id):
    conn = get_connection()
    try:
        rows = conn.execute("SELECT sub_json FROM order_push_subs WHERE order_id = ?", (order_id,)).fetchall()
    finally:
        conn.close()
    return [r["sub_json"] for r in rows]


def remove_order_push_sub(order_id, endpoint):
    conn = get_connection()
    try:
        conn.execute("DELETE FROM order_push_subs WHERE order_id = ? AND endpoint = ?", (order_id, endpoint))
        conn.commit()
    finally:
        conn.close()


def remove_push_endpoint_from_orders(endpoint):
    """O serviço de push disse que o aparelho não existe mais (404/410)."""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM order_push_subs WHERE endpoint = ?", (endpoint,))
        conn.commit()
    finally:
        conn.close()


def delete_order_push_subs(order_id):
    conn = get_connection()
    try:
        conn.execute("DELETE FROM order_push_subs WHERE order_id = ?", (order_id,))
        conn.commit()
    finally:
        conn.close()


def get_order_push_info(order_id):
    conn = get_connection()
    try:
        row = conn.execute("SELECT stage, delivery_type, track_token FROM orders WHERE id = ?", (order_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None
