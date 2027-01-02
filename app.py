"""
Servidor Flask da Rey Pizzaria.

/              -> vista do cliente (pública)
/admin         -> painel do administrador (requer senha)
/funcionarios  -> registro de vendas por turno (requer senha do turno)

Os dados do cardápio, promoções, turnos e vendas são armazenados em um banco
SQLite (pizzaria.db), pelo módulo db.py. Isso evita que duas vendas ao mesmo
tempo corrompam os dados, coisa que podia acontecer com o antigo data.json.
As imagens enviadas pelo administrador são armazenadas em:
static/uploads/

Variáveis de ambiente usadas em produção (configure-as no Render):
- ADMIN_PASSWORD  -> senha do painel /admin (OBRIGATÓRIA: sem ela o painel fica bloqueado)
- DEV_PASSWORD    -> senha da área do desenvolvedor /dev (avisos para o admin; sem ela /dev fica bloqueado)
- SECRET_KEY      -> chave para assinar os cookies de sessão
- PORT            -> porta em que o servidor escuta (o Render define sozinho)
- FLASK_DEBUG     -> "1" para ligar o modo debug (deixe desligado em produção)
- NEIGHBORHOOD_FEES -> taxas fixas de entrega por zona (veja delivery_fee.py)
- SITE_URL        -> endereço público do site (só se usar domínio próprio)
- GA_MEASUREMENT_ID -> código G-... do Google Analytics (sem ele, não há medição)
"""

from flask import Flask, Response, abort, jsonify, request, render_template, send_file, send_from_directory, session, redirect, url_for, g
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import date, datetime, timedelta
from functools import wraps
import os
import re
import uuid
import hashlib
import hmac
import secrets
import sqlite3
import ipaddress
import json
import math
import base64
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import db
import delivery_fee
import fotos
import print_format

# Avisos push (o celular do entregador recebe "pedido pronto" mesmo com o
# navegador fechado). Se a biblioteca não estiver instalada, o resto do site
# funciona normalmente — só ficam sem push.
try:
    from pywebpush import webpush, WebPushException
except Exception:  # pragma: no cover
    webpush = None
    WebPushException = Exception


def _is_password_hash(value):
    """Detecta si un valor ya es un hash de Werkzeug (pbkdf2/scrypt)."""
    if not value or not isinstance(value, str):
        return False
    return value.startswith("pbkdf2:") or value.startswith("scrypt:")


def hash_shift_password(plain):
    """Hashea una contraseña de turno. Si ya es un hash, la deja igual."""
    plain = str(plain or "").strip()
    if not plain:
        return plain
    if _is_password_hash(plain):
        return plain
    return generate_password_hash(plain)


def check_shift_password(stored, plain):
    """Compara contraseña de turno. Acepta hashes nuevos y texto plano antiguo (migración)."""
    stored = str(stored or "")
    plain = str(plain or "")
    if not stored or not plain:
        return False
    if _is_password_hash(stored):
        return check_password_hash(stored, plain)
    # Compatibilidad: turnos guardados antes del hash (texto plano)
    return hmac.compare_digest(stored, plain)


app = Flask(__name__)

BASE_PATH = os.path.dirname(os.path.abspath(__file__))
BUNDLED_UPLOAD_FOLDER = os.path.join(BASE_PATH, "static", "uploads")
# Fotos novas vão para o disco persistente (DATA_DIR/uploads); sem DATA_DIR,
# continuam em static/uploads como antes.
UPLOAD_FOLDER = (
    os.path.join(db.DATA_DIR, "uploads")
    if db.DATA_DIR != BASE_PATH
    else BUNDLED_UPLOAD_FOLDER
)

# Limite de 8 MB por arquivo enviado.
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Cookie de sessão só por HTTPS. O Render define RENDER=true sozinho; em testes
# locais por http:// fica desligado. SESSION_COOKIE_SECURE=1/0 força o valor.
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "1" if os.environ.get("RENDER") else "0") == "1"
)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
DEV_PASSWORD = os.environ.get("DEV_PASSWORD")
# Senha da tela da cozinha: COZINHA_PASSWORD se existir no Render; senão, a do admin.
KITCHEN_PASSWORD = os.environ.get("COZINHA_PASSWORD") or ADMIN_PASSWORD
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(16))

if not ADMIN_PASSWORD:
    print("AVISO: a variável de ambiente ADMIN_PASSWORD não foi definida — "
          "o painel /admin ficará bloqueado. Defina ADMIN_PASSWORD no Render.")
if not DEV_PASSWORD:
    print("AVISO: a variável de ambiente DEV_PASSWORD não foi definida — "
          "a área /dev (avisos para o admin) ficará bloqueada.")
if not os.environ.get("SECRET_KEY"):
    print("AVISO: a variável de ambiente SECRET_KEY não foi definida — "
          "as sessões (login) serão invalidadas sempre que o servidor reiniciar.")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route("/static/uploads/<path:filename>")
def serve_upload(filename):
    """Serve as fotos: primeiro do disco persistente e, se não achar, das
    fotos que já vêm junto com o projeto (as antigas continuam funcionando)."""
    path = os.path.join(UPLOAD_FOLDER, filename)
    if os.path.isfile(path):
        return send_from_directory(UPLOAD_FOLDER, filename)
    return send_from_directory(BUNDLED_UPLOAD_FOLDER, filename)


FOTOS_CACHE_FOLDER = os.path.join(db.DATA_DIR, "fotos-cache")


def _upload_path(filename):
    for folder in (UPLOAD_FOLDER, BUNDLED_UPLOAD_FOLDER):
        path = os.path.join(folder, filename)
        if os.path.isfile(path):
            return path
    return None


@app.route("/foto/<int:width>/<filename>")
def serve_light_photo(width, filename):
    """Cópia leve (WebP/JPG) de uma foto do cardápio. Se não der para gerar,
    manda para a foto original."""
    parts = fotos.split_name(filename)
    if parts is None or width not in fotos.WIDTHS:
        abort(404)
    source, output = parts
    path = _upload_path(source)
    if path is None:
        abort(404)
    light = fotos.light_copy(path, FOTOS_CACHE_FOLDER, width, output)
    if light is None:
        return redirect(url_for("serve_upload", filename=source))
    # Cada foto enviada ganha um nome novo, então o navegador pode guardar.
    return send_file(light, mimetype="image/webp" if output == "webp" else "image/jpeg", max_age=30 * 86400)


def _prepare_light_photos():
    """Gera as cópias das fotos em uso logo após o deploy, em segundo plano,
    para o primeiro cliente não esperar."""
    try:
        data = db.load_data(include_sales=False)
        wanted = [(data["store"].get("logo"), 640), (data["today_post"].get("image"), 1200)]
        wanted += [(i.get("image"), 640) for i in data["promotions"] + data["items"]]
        for url, width in wanted:
            source = os.path.basename(str(url or ""))
            path = _upload_path(source) if fotos.split_name(f"{source}.webp") else None
            if path:
                fotos.light_copy(path, FOTOS_CACHE_FOLDER, width, "webp")
    except Exception as exc:  # noqa: BLE001
        print(f"AVISO: preparo das fotos leves interrompido: {exc!r}")


db.init_db()

if os.environ.get("RENDER"):
    threading.Thread(target=_prepare_light_photos, daemon=True).start()

# Senhas de turno em texto puro (data.json antigo / bancos antigos) viram hash
# aqui, uma vez, no arranque. Se falhar, o app continua subindo: o login ainda
# aceita texto puro (check_shift_password) e tenta de novo no próximo arranque.
try:
    _n_migrated = db.migrate_plaintext_shift_passwords(hash_shift_password)
    if _n_migrated:
        print(f"Senhas de turno migradas de texto puro para hash: {_n_migrated}.")
except Exception as _exc:  # noqa: BLE001
    print(f"AVISO: não foi possível migrar senhas de turno para hash: {_exc!r}")


def is_allowed_image(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# Extensão -> formato real (jpg e jpeg são o mesmo formato).
_IMAGE_EXTENSION_FAMILY = {"png": "png", "jpg": "jpg", "jpeg": "jpg", "webp": "webp", "gif": "gif"}


def _detect_image_extension(head):
    """Formato real da imagem pelos primeiros bytes (PNG/JPG/WEBP/GIF) ou None."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def is_open_now(store):
    """Decide se a loja está aberta pelo horário ou pelo status forçado.

    Importante: usamos sempre o horário de Río de Janeiro (America/Sao_Paulo),
    não o horário do servidor. O Render roda os containers em UTC, então sem
    isso a loja fechava (e abria) 3 horas antes do horário configurado."""
    if store.get("force_status") is not None:
        return store["force_status"]

    now = db.now_store().strftime("%H:%M")
    hours = store["hours"]
    if hours["open"] <= hours["close"]:
        # Caso normal: não cruza a meia-noite (ej. 18:00 - 23:00).
        return hours["open"] <= now <= hours["close"]
    # Caso em que o fechamento é depois da meia-noite (ej. 18:00 - 01:00).
    return now >= hours["open"] or now <= hours["close"]


# ---------- registro de abertura/fechamento da loja (noites) ----------
# O admin trabalha por NOITE (18h às 2h), não por data. store_sessions guarda
# quando a loja abriu/fechou; o resto do sistema usa isso como corte de "hoje".

SESSION_SYNC_EVERY = 30          # segundos entre verificações "preguiçosas" (por processo)
_session_sync_state = {"last": None}
_session_sync_lock = threading.Lock()


def _last_scheduled(hhmm, now):
    """Última ocorrência (<= agora) do horário "HH:MM" da loja, ou None se inválido."""
    try:
        h, m = [int(x) for x in str(hhmm).split(":")[:2]]
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    except (TypeError, ValueError):
        return None
    return t if t <= now else t - timedelta(days=1)


def sync_store_session_now(store=None, force=False):
    """Registra em store_sessions a abertura/fechamento da loja.

    - force=False (uso "preguiçoso", onde já se calcula is_open_now): no máximo
      1 vez a cada ~30 s por processo, só memória; nada de consulta extra
      entre uma verificação e outra.
    - force=True (admin acabou de salvar o force_status): sempre verifica.
    Em modo automático grava a hora PROGRAMADA (hours open/close), não a hora em
    que a mudança foi percebida, para que nenhum pedido fique fora da noite.
    Nunca derruba a requisição: qualquer erro só vai pro log."""
    with _session_sync_lock:
        t = time.monotonic()
        last = _session_sync_state["last"]
        if not force and last is not None and t - last < SESSION_SYNC_EVERY:
            return
        _session_sync_state["last"] = t
    try:
        if store is None:
            store = db.load_data(include_sales=False)["store"]
        now = db.now_store()
        now_iso = now.isoformat(timespec="seconds")
        auto = store.get("force_status") is None
        hours = store.get("hours") or {}
        open_dt = _last_scheduled(hours.get("open"), now)
        close_dt = _last_scheduled(hours.get("close"), now)
        # Primeira sessão da vida (banco novo): se o horário diz "aberto", começa
        # na abertura programada; senão, à meia-noite (igual ao "hoje" antigo).
        sched_open = is_open_now({**store, "force_status": None}) if hours else False
        first_dt = open_dt if (sched_open and open_dt) else now.replace(hour=0, minute=0, second=0, microsecond=0)
        db.sync_store_session(
            bool(is_open_now(store)),
            now_iso,
            open_iso=open_dt.isoformat(timespec="seconds") if open_dt else None,
            close_iso=close_dt.isoformat(timespec="seconds") if close_dt else None,
            auto=auto,
            first_open_iso=first_dt.isoformat(timespec="seconds"),
        )
    except Exception:
        app.logger.exception("Falha ao registrar abertura/fechamento da loja")


def _night_window():
    """(início, fim) da noite atual — fim None se a loja está aberta — ou None
    se ainda não há nenhum registro (aí valem os cortes antigos)."""
    sess = db.get_current_store_session()
    if not sess:
        return None
    try:
        start = datetime.fromisoformat(sess["opened_at"])
        end = datetime.fromisoformat(sess["closed_at"]) if sess["closed_at"] else None
    except (TypeError, ValueError):
        return None
    return start, end


# Sessão do admin: dura no máximo 12 h e "Sair" encerra a sessão em TODOS os
# aparelhos (o número de versão guardado no banco muda e as cookies antigas,
# mesmo copiadas, deixam de valer).
ADMIN_SESSION_MAX_S = 12 * 3600
ADMIN_SESSION_VERSION_KEY = "admin_session_version"


def _admin_session_version():
    return db.get_meta(ADMIN_SESSION_VERSION_KEY) or "0"


def _start_admin_session():
    session["is_admin"] = True
    session["admin_v"] = _admin_session_version()
    session["admin_at"] = int(time.time())


def _is_admin():
    if not session.get("is_admin"):
        return False
    try:
        age = time.time() - int(session.get("admin_at") or 0)
    except (TypeError, ValueError):
        return False
    if age > ADMIN_SESSION_MAX_S or session.get("admin_v") != _admin_session_version():
        session.pop("is_admin", None)
        return False
    return True


def require_admin(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _is_admin():
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Sessão de administrador expirada. Entre novamente."}), 401
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def require_dev(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("is_dev"):
            if request.path.startswith("/api/"):
                return jsonify({"ok": False, "error": "Sessão expirada. Entre novamente em /dev."}), 401
            return redirect(url_for("dev_login"))
        return view(*args, **kwargs)
    return wrapped


def require_print_agent(view):
    """Protege as rotas que o programinha da impressora térmica usa.
    Ele não faz login como o admin; manda o token num cabeçalho."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        data = db.load_data(include_sales=False)
        expected = (data["store"].get("print_agent_token") or "").strip()
        sent = (request.headers.get("X-Print-Token") or "").strip()
        if not expected or not sent or not hmac.compare_digest(sent, expected):
            return jsonify({"ok": False, "error": "Token do agente de impressão inválido ou não configurado."}), 401
        return view(*args, **kwargs)
    return wrapped


def require_kitchen(view):
    """Painel da cozinha: entra quem está logado como admin OU com a senha da cozinha."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not (_kitchen_session_valid() or _is_admin()):
            return jsonify({"ok": False, "error": "Entre com a senha da cozinha para ver os pedidos."}), 401
        return view(*args, **kwargs)
    return wrapped


def _kitchen_session_valid():
    """Vale enquanto a senha da cozinha for a mesma de quando a pessoa entrou:
    trocar a variável no Render desconecta quem estava dentro."""
    fp = session.get("kitchen_fp")
    if not fp or not KITCHEN_PASSWORD:
        return False
    if not hmac.compare_digest(fp, _courier_fingerprint(KITCHEN_PASSWORD)):
        session.pop("kitchen_fp", None)
        return False
    return True


def _courier_fingerprint(stored_hash):
    """Identificador curto da senha atual do entregador. Vai dentro da sessão:
    quando o admin troca a senha, o valor muda e a sessão antiga deixa de valer."""
    return hashlib.sha256(str(stored_hash or "").encode("utf-8")).hexdigest()[:16]


def require_courier(view):
    """Painel do entregador: entra quem fez login com a SENHA DO ENTREGADOR
    (sessão própria, que não abre cozinha nem funcionários) ou o admin. A senha
    de turno NÃO serve aqui, e a do entregador NÃO serve nas outras telas."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if _is_admin():
            return view(*args, **kwargs)
        stored = db.get_courier_password()
        if not stored or session.get("courier_pw") != _courier_fingerprint(stored):
            return jsonify({"ok": False, "error": "Entre com a senha do entregador."}), 401
        return view(*args, **kwargs)
    return wrapped


def _staff_open_sid():
    """Id da noite aberta, ou None com a loja fechada."""
    sync_store_session_now()
    sess = db.get_current_store_session()
    if not sess or sess["closed_at"]:
        return None
    return sess["id"]


def _claiton_fingerprint(sid, stored_hash):
    return hashlib.sha256(f"{sid}:claiton:{stored_hash}".encode("utf-8")).hexdigest()[:16]


def _staff_request_state():
    """Estado do pedido de acesso desta sessão: (linha, sid da noite aberta).
    Linha None se não há pedido válido (outro token, outra noite, loja fechada)."""
    sid = _staff_open_sid()
    req_id, token = session.get("staff_req"), session.get("staff_req_t")
    if not sid or not req_id or not token:
        return None, sid
    row = db.get_staff_request(req_id)
    if not row or row["sid"] != sid or not hmac.compare_digest(str(row["token"]), str(token)):
        session.pop("staff_req", None)
        session.pop("staff_req_t", None)
        return None, sid
    return row, sid


def _staff_session_valid():
    """(noite, identificador) se a sessão pode usar /funcionarios, senão None.
    Vale só na noite aberta: a loja fechar desconecta todo mundo. Claiton: senha
    fixa (trocar a senha o desconecta). Os demais: pedido aceito pelo admin."""
    fp = session.get("staff_fp")
    if fp:
        sid = _staff_open_sid()
        stored = db.get_meta(db.CLAITON_KEY)
        if sid and stored and hmac.compare_digest(fp, _claiton_fingerprint(sid, stored)):
            return sid, "claiton"
        session.pop("staff_fp", None)
    row, sid = _staff_request_state()
    if row and row["status"] == "approved":
        return sid, f"req{row['id']}"
    return None


def require_staff(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _staff_session_valid():
            return jsonify({"ok": False, "error": "Acesso encerrado. Peça acesso de novo ao gerente."}), 401
        return view(*args, **kwargs)
    return wrapped


# ---------- proteção contra excesso de requisições (plano de 7 dólares) ----------
# O servidor roda com 1 worker e poucos threads (veja o Procfile), num plano
# pequeno do Render. Poucas dezenas de requisições rápidas na mesma rota já
# bastam para deixar o site lento ou travado pra todo mundo. As proteções
# abaixo são só sobre "quantas vezes o MESMO visitante pode bater na MESMA
# rota" — não impedem uma enchente vinda de muitos IPs diferentes ao mesmo
# tempo (isso é proteção de rede/infraestrutura, fora do alcance do código
# da aplicação), mas cobrem os dois casos mais prováveis aqui: alguém
# tentando adivinhar uma senha por tentativa e erro, e um cliente (ou bug no
# navegador) mandando pedidos repetidos rápido demais.
#
# Fica tudo em memória (sem Redis, sem tabela nova): como o gunicorn roda
# com 1 worker só, um dicionário comum já é compartilhado por todas as
# requisições do processo.

_rate_lock = threading.Lock()
_rate_buckets = {}   # "chave:ip" -> [timestamps das últimas requisições]
_rate_hits_since_cleanup = 0


def _parse_trusted_proxies():
    raw = os.environ.get("TRUSTED_PROXIES", "").strip()
    if not raw:
        return None
    try:
        n = int(raw)
        if 0 <= n <= 10:
            return n
    except ValueError:
        pass
    print(f"AVISO: TRUSTED_PROXIES={raw!r} inválido (use um inteiro de 0 a 10) — ignorado.")
    return None


# Quantos proxies confiáveis ficam na frente do app (cada um ACRESCENTA o IP de
# quem falou com ele no fim do X-Forwarded-For). None = não configurado (usa o
# primeiro valor, que o cliente consegue falsificar). 0 = sem proxy (usa
# remote_addr). N >= 1 = usa o N-ésimo valor contando da DIREITA, que é o que
# o último proxy confiável escreveu e o cliente não controla.
TRUSTED_PROXIES = _parse_trusted_proxies()
_ip_debug_left = 30 if os.environ.get("IP_DEBUG") == "1" else 0

if TRUSTED_PROXIES is None:
    print("AVISO: TRUSTED_PROXIES não definido — o limite de tentativas usa o primeiro IP do "
          "X-Forwarded-For, que pode ser falsificado. Ligue IP_DEBUG=1 uma vez para ver a cadeia "
          "de IPs nos logs e então defina TRUSTED_PROXIES.")


def _client_ip():
    """IP de quem fez a requisição, usado só pelo limite de tentativas.
    O Render fica atrás de proxies que ACRESCENTAM o IP no fim do
    X-Forwarded-For sem apagar o que o cliente mandou: o primeiro valor é
    falsificável, o da direita (escrito pelo proxy) não. Ver TRUSTED_PROXIES."""
    cached = getattr(g, "_client_ip", None)
    if cached:
        return cached
    global _ip_debug_left
    forwarded = request.headers.get("X-Forwarded-For", "")
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    remote = request.remote_addr or "desconhecido"
    if not parts:
        ip = remote
    elif TRUSTED_PROXIES is None:
        ip = parts[0]                      # comportamento antigo
    elif TRUSTED_PROXIES == 0:
        ip = remote
    else:
        # Se vieram menos valores que o esperado, nunca devolve o IP do proxy
        # (todos os clientes cairiam no mesmo balde): cai no primeiro valor.
        ip = parts[-TRUSTED_PROXIES] if len(parts) >= TRUSTED_PROXIES else parts[0]
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            ip = remote
    if _ip_debug_left > 0:
        _ip_debug_left -= 1
        app.logger.warning("IP_DEBUG xff=%r remote_addr=%s trusted=%s -> %s", forwarded, remote, TRUSTED_PROXIES, ip)
    g._client_ip = ip
    return ip


# Teto de chaves guardadas na memória. Cada IP diferente cria uma chave; sem
# teto, uma enxurrada de IPs (ou de X-Forwarded-For inventados) enchia os
# 512 MB do plano. Apagar uma chave só deixa o limite mais folgado para aquele
# IP, nunca bloqueia ninguém por engano.
RATE_MAX_KEYS = 20000
RATE_CLEANUP_EVERY = 500
_rate_max_window = [600]   # maior janela já usada (s): chave sem acesso há mais que isso é lixo


def _rate_cleanup(now):
    """Apaga as chaves sem acesso dentro da maior janela e, se ainda passar do
    teto, as de acesso mais antigo. Chamar com _rate_lock já travado."""
    cutoff = now - _rate_max_window[0]
    for stale_key in [k for k, v in _rate_buckets.items() if not v or v[-1] < cutoff]:
        del _rate_buckets[stale_key]
    excess = len(_rate_buckets) - RATE_MAX_KEYS
    if excess > 0:
        # Abre folga de 10% para não limpar de novo a cada requisição.
        oldest = sorted(_rate_buckets.items(), key=lambda kv: kv[1][-1])[: excess + RATE_MAX_KEYS // 10]
        for stale_key, _ in oldest:
            del _rate_buckets[stale_key]


def _rate_limited(key, max_hits, window_seconds):
    """True se `key` já bateu `max_hits` vezes nos últimos `window_seconds`
    segundos (e registra esta tentativa). De tempos em tempos (ou quando passa
    do teto de chaves) apaga as chaves velhas, para a memória não crescer."""
    global _rate_hits_since_cleanup
    now = time.monotonic()
    cutoff = now - window_seconds
    with _rate_lock:
        if window_seconds > _rate_max_window[0]:
            _rate_max_window[0] = window_seconds
        hits = _rate_buckets.setdefault(key, [])
        while hits and hits[0] < cutoff:
            hits.pop(0)
        if len(hits) >= max_hits:
            return True
        hits.append(now)

        _rate_hits_since_cleanup += 1
        if _rate_hits_since_cleanup >= RATE_CLEANUP_EVERY or len(_rate_buckets) > RATE_MAX_KEYS:
            _rate_hits_since_cleanup = 0
            _rate_cleanup(now)
    return False


def rate_limit(name, max_hits, window_seconds):
    """Decorator: no máximo `max_hits` requisições por IP a cada
    `window_seconds` segundos, nesta rota. Passa direto quem está dentro do
    limite; devolve 429 (\"muitas tentativas\") pra quem estourou."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            key = f"{name}:{_client_ip()}"
            if _rate_limited(key, max_hits, window_seconds):
                return jsonify({
                    "ok": False,
                    "error": "Muitas tentativas em pouco tempo. Espere um instante e tente de novo.",
                }), 429
            return view(*args, **kwargs)
        return wrapped
    return decorator


# ---------- teto GLOBAL de senhas erradas (não depende do IP) ----------
# O limite por IP acima não segura quem troca de IP a cada tentativa. Este
# conta as senhas ERRADAS de cada tela de login, somando todos os IPs: passou
# do teto, aquela tela recusa novas tentativas por alguns minutos. Quem já
# está logado (cozinha, entregador, admin) não é afetado.
STAFF_PASSWORD_MIN = 8            # mínimo para senhas novas de turno e do entregador
LOGIN_GLOBAL_MAX_FAILS = 60       # senhas erradas somando todos os IPs...
LOGIN_GLOBAL_WINDOW_S = 600       # ...em 10 minutos
_login_failures = {}              # tela -> [momentos das senhas erradas]

LOGIN_BLOCKED_MESSAGE = "Muitas senhas erradas nos últimos minutos. Espere uns minutos e tente de novo."


def _login_globally_blocked(kind):
    cutoff = time.monotonic() - LOGIN_GLOBAL_WINDOW_S
    with _rate_lock:
        fails = _login_failures.setdefault(kind, [])
        while fails and fails[0] < cutoff:
            fails.pop(0)
        return len(fails) >= LOGIN_GLOBAL_MAX_FAILS


def _record_login_failure(kind):
    with _rate_lock:
        fails = _login_failures.setdefault(kind, [])
        fails.append(time.monotonic())
        count = len(fails)
    if count == LOGIN_GLOBAL_MAX_FAILS:
        app.logger.warning("LOGIN_GLOBAL_BLOCK kind=%s fails=%d window_s=%d", kind, count, LOGIN_GLOBAL_WINDOW_S)


# Teto geral e mais folgado pra qualquer rota /api/ que não tenha um limite
# próprio (rede de segurança contra uma rota esquecida ser martelada). Os
# números abaixo dão bastante folga pra uso normal: o polling mais rápido do
# site (painel da cozinha) já é só 1 requisição a cada 3 segundos.
API_GENERAL_MAX_HITS = int(os.environ.get("API_RATE_LIMIT_MAX", "180"))
API_GENERAL_WINDOW_S = int(os.environ.get("API_RATE_LIMIT_WINDOW_S", "60"))


@app.before_request
def _api_general_rate_limit():
    if not request.path.startswith("/api/"):
        return None
    key = f"api:{_client_ip()}"
    if _rate_limited(key, API_GENERAL_MAX_HITS, API_GENERAL_WINDOW_S):
        return jsonify({
            "ok": False,
            "error": "Muitas requisições em pouco tempo. Espere um instante e tente de novo.",
        }), 429
    return None


# Cabeçalhos de segurança em todas as respostas. A CSP vai em modo
# Report-Only: o navegador NÃO bloqueia nada, só avisa (POST /csp-report ->
# log "CSP_REPORT"). script-src sem 'unsafe-inline' de propósito: assim os
# <script> inline de produto.html/promocao.html aparecem nos relatórios.
# worker-src blob: é o Worker do live.js (relógio da cozinha em 2º plano).

# Google Analytics: só existe se GA_MEASUREMENT_ID estiver definido, e só
# carrega no navegador de quem aceitar os cookies (static/privacy.js).
GA_MEASUREMENT_ID = os.environ.get("GA_MEASUREMENT_ID", "").strip().upper()
if GA_MEASUREMENT_ID and not re.fullmatch(r"G-[A-Z0-9]{4,20}", GA_MEASUREMENT_ID):
    print("AVISO: GA_MEASUREMENT_ID inválido (o formato é G-XXXXXXXXXX) — medição desligada.")
    GA_MEASUREMENT_ID = ""
_GA_SCRIPT = " https://www.googletagmanager.com" if GA_MEASUREMENT_ID else ""
_GA_SEND = " https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com" if GA_MEASUREMENT_ID else ""

NOINDEX_PREFIXES = ("/admin", "/dev", "/cozinha", "/funcionarios", "/entregador",
                    "/pedido/", "/meus-pedidos", "/carrinho")

CSP_REPORT_ONLY = "; ".join([
    "default-src 'self'",
    "script-src 'self'" + _GA_SCRIPT,
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: blob:" + _GA_SEND,
    "connect-src 'self'" + _GA_SEND,
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    "media-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
    "report-uri /csp-report",
])


@app.after_request
def _security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if response.mimetype == "text/html":
        response.headers.setdefault("Content-Security-Policy-Report-Only", CSP_REPORT_ONLY)
    # O Render já manda http:// para https://; com isto o navegador nem tenta
    # mais a versão sem cifra. Só em produção, para não afetar testes locais.
    if os.environ.get("RENDER"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    # Telas internas e páginas pessoais (pedido, carrinho) fora do Google.
    if request.path.startswith(NOINDEX_PREFIXES):
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    return response


@app.route("/csp-report", methods=["POST"])
@rate_limit("csp_report", max_hits=30, window_seconds=600)
def csp_report():
    """Recebe os avisos da CSP em modo Report-Only e só escreve no log."""
    if (request.content_length or 0) <= 10000:
        text = request.get_data(cache=False, as_text=True)[:800]
        app.logger.warning("CSP_REPORT %s", text.replace("\n", " ").replace("\r", " "))
    return "", 204


# ---------- páginas ----------

SITE_NAME = "Rei Pizzaria"
LEGAL_UPDATED = "28 de dezembro de 2026"


def _site_url():
    """Endereço público, sem barra no fim (links para o Google e redes)."""
    explicit = os.environ.get("SITE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
    return f"https://{host}" if host else request.url_root.rstrip("/")


def _light_photo_url(url, width, output="webp"):
    """/static/uploads/x.jpg -> /foto/640/x.jpg.webp (outros endereços ficam iguais)."""
    prefix = "/static/uploads/"
    url = str(url or "")
    name = url[len(prefix):] if url.startswith(prefix) else ""
    if not fotos.split_name(f"{name}.{output}"):
        return url
    return url_for("serve_light_photo", width=width, filename=f"{name}.{output}")


def _whatsapp_number(store):
    """Número para o link wa.me, que exige o código do país. Se o admin
    digitou só o número local, completa com 55 e o DDD 21 (Rio)."""
    digits = re.sub(r"\D", "", str(store.get("whatsapp_number") or ""))
    if len(digits) in (8, 9):
        return "5521" + digits
    if len(digits) in (10, 11):
        return "55" + digits
    return digits


def _pretty_name(name):
    """'BANANA COM CANELA' -> 'Banana com Canela' (só para títulos)."""
    name = " ".join(str(name or "").split())
    letters = [c for c in name if c.isalpha()]
    if sum(c.isupper() for c in letters) < len(letters) / 2:
        return name
    small = {"de", "da", "do", "com", "e", "ao"}
    words = name.lower().split(" ")
    return " ".join(w if i and w in small else w.capitalize() for i, w in enumerate(words))


def _money(value):
    return f"R$ {float(value or 0):.2f}".replace(".", ",")


def _seo(title, description, path, image=None, image_alt=None):
    base = _site_url()
    return {
        "title": title,
        "description": description,
        "url": base + path,
        "image": base + (image or "/static/compartilhar.jpg"),
        "image_alt": image_alt or "Pizza e logo da Rei Pizzaria",
        "default_image": not image,
    }


def _share_image(url):
    light = _light_photo_url(url, 1200, "jpg")
    return light if light.startswith("/") else None


# Tema de Natal (neve, gorro no logo, luzes): liga sozinho de 1º de dezembro a
# 6 de janeiro, no horário da loja. NATAL=1 força ligado e NATAL=0 desliga.
CHRISTMAS_MODE = os.environ.get("NATAL", "").strip()
# O gorro foi desenhado na medida deste logo; com outro logo ele não aparece.
CHRISTMAS_HAT_LOGO = "logo-transparente.png"


def _is_christmas(today=None):
    if CHRISTMAS_MODE in ("0", "1"):
        return CHRISTMAS_MODE == "1"
    today = today or db.now_store()
    return today.month == 12 or (today.month == 1 and today.day <= 6)


NEW_YEAR_MODE = os.environ.get("ANONOVO", "").strip()


def _is_new_year(today=None):
    """Enfeites de 2027: de 27/12 a 6/1. NATAL=1 força o Natal no lugar."""
    if NEW_YEAR_MODE in ("0", "1"):
        return NEW_YEAR_MODE == "1"
    if CHRISTMAS_MODE == "1":
        return False
    today = today or db.now_store()
    return (today.year, today.month, today.day) >= (2026, 12, 27) and (
        today.year, today.month, today.day) <= (2027, 1, 6)


def _christmas_hat(logo):
    return _is_christmas() and os.path.basename(str(logo or "")) == CHRISTMAS_HAT_LOGO


@app.context_processor
def _template_globals():
    return {"site_name": SITE_NAME, "ga_id": GA_MEASUREMENT_ID, "light_photo": _light_photo_url,
            "anonovo": _is_new_year(),
            "natal": _is_christmas() and not _is_new_year(),
            "natal_hat": lambda logo: _christmas_hat(logo) and not _is_new_year()}


@app.route("/")
def cliente():
    data = db.load_data(include_sales=False)
    return render_template("cliente.html", store=data["store"], post=data["today_post"], seo=_seo(
        "Rei Pizzaria | Pizza, salgados e delivery em Ramos, RJ",
        "Peça pizza, salgados, bebidas e sobremesas da Rei Pizzaria, no Rio de Janeiro. "
        "Veja o cardápio com preços e faça seu pedido online, para entrega ou retirada.", "/"))


@app.route("/privacidade")
def privacidade():
    return _legal_page("privacidade.html", "Política de Privacidade · Rei Pizzaria",
                       "Quais dados a Rei Pizzaria usa para receber e entregar seu pedido, e como pedir a exclusão.")


@app.route("/termos")
def termos():
    return _legal_page("termos.html", "Termos e Condições · Rei Pizzaria",
                       "Regras de pedido, entrega, pagamento e cancelamento da Rei Pizzaria.")


def _zone_label(name):
    """As zonas são guardadas sem acento; devolve o nome como se escreve."""
    written = {delivery_fee.normalize_address(n): n for n, _ in delivery_fee._DEFAULT_NEIGHBORHOOD_FEES}
    return _pretty_name(written.get(name, name).upper())


def _legal_page(template, title, description):
    store = db.load_data(include_sales=False)["store"]
    zones = [(_zone_label(name), _money(fee)) for name, fee in delivery_fee.NEIGHBORHOOD_FEES]
    return render_template(template, store=store, whatsapp=_whatsapp_number(store), updated=LEGAL_UPDATED,
                           min_order=_money(store.get("min_order")), zones=zones,
                           seo=_seo(title, description, request.path))


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(app.static_folder, "favicon.ico", max_age=7 * 86400)


@app.route("/robots.txt")
def robots_txt():
    # /api/ não entra aqui: o Google precisa de /api/data para ver o cardápio.
    # /pedido, /carrinho e /meus-pedidos já saem do Google pelo X-Robots-Tag.
    blocked = ("/admin", "/dev", "/cozinha", "/funcionarios", "/entregador")
    lines = ["User-agent: *", *(f"Disallow: {path}" for path in blocked), "Allow: /", "",
             f"Sitemap: {_site_url()}/sitemap.xml", ""]
    return Response("\n".join(lines), mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap_xml():
    data = db.load_data(include_sales=False)
    paths = ["/"]
    paths += [f"/promocao/{int(p['id'])}" for p in data["promotions"]]
    paths += [f"/produto/{int(i['id'])}" for i in data["items"]]
    paths += ["/privacidade", "/termos"]
    base = _site_url()
    urls = "".join(f"  <url><loc>{base}{path}</loc></url>\n" for path in paths)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')
    return Response(xml, mimetype="application/xml")


@app.errorhandler(404)
def page_not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Endereço não encontrado."}), 404
    if request.path.startswith(("/static/", "/foto/")):
        return Response("Arquivo não encontrado.", status=404, mimetype="text/plain")
    return render_template("404.html"), 404


@app.route("/admin/login", methods=["GET"])
def admin_login():
    if _is_admin():
        return redirect(url_for("admin"))
    return render_template("admin_login.html", error=None)


@app.route("/admin/login", methods=["POST"])
@rate_limit("admin_login", max_hits=8, window_seconds=300)
def admin_login_submit():
    if _login_globally_blocked("admin"):
        return render_template("admin_login.html", error=LOGIN_BLOCKED_MESSAGE), 429
    password = (request.form.get("password") or "").strip()
    if ADMIN_PASSWORD and password and hmac.compare_digest(password, ADMIN_PASSWORD):
        _start_admin_session()
        return redirect(url_for("admin"))
    _record_login_failure("admin")
    return render_template("admin_login.html", error="Senha incorreta."), 401


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    # Só quem está mesmo logado pode encerrar as sessões dos outros aparelhos.
    if _is_admin():
        db.bump_meta_counter(ADMIN_SESSION_VERSION_KEY)
    session.pop("is_admin", None)
    session.pop("admin_v", None)
    session.pop("admin_at", None)
    return redirect(url_for("admin_login"))


@app.route("/admin")
@require_admin
def admin():
    return render_template("admin.html")


# ---------- área do desenvolvedor: avisos para o administrador ----------

@app.route("/dev/login", methods=["GET"])
def dev_login():
    if session.get("is_dev"):
        return redirect(url_for("dev"))
    return render_template("admin_login.html", error=None, login_title="Área do desenvolvedor",
                           login_action="/dev/login", login_back="/admin", login_back_text="← ir para o painel")


@app.route("/dev/login", methods=["POST"])
@rate_limit("dev_login", max_hits=8, window_seconds=300)
def dev_login_submit():
    if _login_globally_blocked("dev"):
        return render_template("admin_login.html", error=LOGIN_BLOCKED_MESSAGE, login_title="Área do desenvolvedor",
                               login_action="/dev/login", login_back="/admin", login_back_text="← ir para o painel"), 429
    password = (request.form.get("password") or "").strip()
    if DEV_PASSWORD and password and hmac.compare_digest(password, DEV_PASSWORD):
        session["is_dev"] = True
        return redirect(url_for("dev"))
    _record_login_failure("dev")
    return render_template("admin_login.html", error="Senha incorreta.", login_title="Área do desenvolvedor",
                           login_action="/dev/login", login_back="/admin", login_back_text="← ir para o painel"), 401


@app.route("/dev/logout", methods=["POST"])
def dev_logout():
    session.pop("is_dev", None)
    return redirect(url_for("dev_login"))


@app.route("/dev")
@require_dev
def dev():
    return render_template("dev.html")


NOTICE_TITLE_MAX = 80
NOTICE_TEXT_MAX = 800


def _parse_notice_body():
    """Valida título/texto/ativo vindos do /dev. Devolve (dados, None) ou (None, resposta de erro)."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return None, (jsonify({"ok": False, "error": "Dados inválidos."}), 400)
    title = str(body.get("title") or "").strip()
    text = str(body.get("text") or "").strip()
    if not text:
        return None, (jsonify({"ok": False, "error": "Escreva o texto do aviso."}), 400)
    if len(title) > NOTICE_TITLE_MAX:
        return None, (jsonify({"ok": False, "error": f"O título pode ter no máximo {NOTICE_TITLE_MAX} caracteres."}), 400)
    if len(text) > NOTICE_TEXT_MAX:
        return None, (jsonify({"ok": False, "error": f"O texto pode ter no máximo {NOTICE_TEXT_MAX} caracteres."}), 400)
    return (title, text, body.get("active") is not False), None


@app.route("/api/dev/novedades", methods=["GET"])
@require_dev
def dev_list_notices():
    return jsonify({"ok": True, "notices": db.list_dev_notices()})


@app.route("/api/dev/novedades", methods=["POST"])
@require_dev
def dev_create_notice():
    parsed, error = _parse_notice_body()
    if error:
        return error
    notice_id = db.add_dev_notice(*parsed)
    return jsonify({"ok": True, "id": notice_id})


@app.route("/api/dev/novedades/<int:notice_id>", methods=["POST"])
@require_dev
def dev_update_notice(notice_id):
    parsed, error = _parse_notice_body()
    if error:
        return error
    if not db.update_dev_notice(notice_id, *parsed):
        return jsonify({"ok": False, "error": "Aviso não encontrado."}), 404
    return jsonify({"ok": True})


@app.route("/api/dev/novedades/<int:notice_id>/excluir", methods=["POST"])
@require_dev
def dev_delete_notice(notice_id):
    if not db.delete_dev_notice(notice_id):
        return jsonify({"ok": False, "error": "Aviso não encontrado."}), 404
    return jsonify({"ok": True})


@app.route("/api/dev/novedades/reenviar", methods=["POST"])
@require_dev
def dev_resend_notices():
    """Marca todos como 'não vistos': o admin os verá de novo ao entrar."""
    db.reset_dev_notices_seen()
    return jsonify({"ok": True})


# Lado do administrador: só lê os avisos novos e marca como vistos.
@app.route("/api/admin/novedades", methods=["GET"])
@require_admin
def admin_get_notices():
    notices = [{"id": n["id"], "title": n["title"], "text": n["text"]} for n in db.list_dev_notices(only_unseen=True)]
    return jsonify({"ok": True, "notices": notices})


@app.route("/api/admin/novedades/vistas", methods=["POST"])
@require_admin
def admin_mark_notices_seen():
    body = request.get_json(silent=True) or {}
    ids = body.get("ids")
    if not isinstance(ids, list) or len(ids) > 100 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return jsonify({"ok": False, "error": "Dados inválidos."}), 400
    db.mark_dev_notices_seen(ids)
    return jsonify({"ok": True})


@app.route("/funcionarios")
def funcionarios():
    return render_template("funcionarios.html")


@app.route("/cozinha")
def cozinha():
    return render_template("cozinha.html")


@app.route("/pedido/<token>")
def acompanhar_pedido(token):
    store = db.load_data(include_sales=False)["store"]
    return render_template("pedido.html", whatsapp=_whatsapp_number(store))


@app.route("/produto/<int:item_id>")
def produto(item_id):
    # include_sales=False: a página não usa as vendas, e lê-las a cada visita
    # deixava o produto lento (195 ms com 20 mil vendas, contra 3 ms).
    data = db.load_data(include_sales=False)
    item = next((i for i in data["items"] if int(i["id"]) == item_id), None)
    if not item:
        abort(404)
    name = _pretty_name(item["name"])
    if item.get("category") == "pizza" and "pizza" not in name.lower():
        name = f"Pizza {name}"
    price = float(item.get("price") or 0)
    details = str(item.get("description") or "").strip()
    description = f"Peça {name} na Rei Pizzaria, no Rio de Janeiro."
    if price > 0:
        description += f" {'A partir de' if item.get('category') == 'pizza' else 'Por'} {_money(price)}."
    description += f" {details}" if details else " Pedido online, para entrega ou retirada."
    return render_template("produto.html", item_id=item_id, seo=_seo(
        f"{name} · Rei Pizzaria", description[:300], f"/produto/{item_id}",
        _share_image(item.get("image")), name))


@app.route("/promocao/<int:promo_id>")
def promocao(promo_id):
    data = db.load_data(include_sales=False)
    promo = next((p for p in data["promotions"] if int(p["id"]) == promo_id), None)
    if not promo:
        abort(404)
    name = _pretty_name(promo["name"])
    details = str(promo.get("description") or "").strip()
    description = f"{name} por {_money(promo.get('price'))} na Rei Pizzaria. {details}".strip()
    return render_template("promocao.html", promo_id=promo_id, seo=_seo(
        f"{name} · Rei Pizzaria", description[:300], f"/promocao/{promo_id}",
        _share_image(promo.get("image")), name))


@app.route("/carrinho")
def carrinho():
    return render_template("carrinho.html")


# ---------- API pública (vista do cliente) ----------

def _categories_off(data):
    return set(data["store"].get("order_options", {}).get("off", []))


def _hide_disabled(data, items):
    """Na visão pública, produto de categoria desligada conta como indisponível."""
    off = _categories_off(data)
    return [{**i, "available": False} if i.get("category") in off else i for i in items]


def _uses_disabled_category(entry, data):
    off = _categories_off(data)
    if not off:
        return False

    def as_id(value):
        # mesma conversão do price_line: "01" e 1.5 valem 1
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return None

    categories = {int(i["id"]): i.get("category") for i in data["items"]}
    sel = entry.get("sel") if isinstance(entry.get("sel"), dict) else {}
    split = sel.get("split_ids") if isinstance(sel.get("split_ids"), list) else []
    refs = [*split]
    if entry.get("type") == "promotion":
        promo = next((p for p in data["promotions"] if int(p["id"]) == as_id(entry.get("id"))), None)
        if promo and any(isinstance(s, dict) and s.get("category") in off for s in promo.get("slots") or []):
            return True
        for slot in sel.get("slots") if isinstance(sel.get("slots"), list) else []:
            if isinstance(slot, dict) and isinstance(slot.get("ids"), list):
                refs += slot["ids"]
    else:
        refs.append(entry.get("id"))
    return any(categories.get(as_id(ref)) in off for ref in refs)


@app.route("/api/data", methods=["GET"])
def get_data():
    """Dados públicos para a vista do cliente. Não inclui turnos, senhas nem vendas."""
    data = db.load_data(include_sales=False)
    data["store"]["is_open"] = is_open_now(data["store"])
    sync_store_session_now(data["store"])
    # O token do agente de impressão é uma senha: nunca vai para o público.
    public_store = {k: v for k, v in data["store"].items() if k != "print_agent_token"}
    public_store["whatsapp_number"] = _whatsapp_number(public_store)
    public = {
        "store": public_store,
        "today_post": data["today_post"],
        "items": _hide_disabled(data, data["items"]),
        "promotions": data["promotions"],
        "pizza_sizes": data["pizza_sizes"],
        "sections": data["sections"],
    }
    return jsonify(public)


@app.route("/api/item/<int:item_id>", methods=["GET"])
def get_item(item_id):
    """Dados públicos de um único produto, para a página de detalhe."""
    data = db.load_data(include_sales=False)
    item = next((i for i in data["items"] if int(i["id"]) == item_id), None)
    if not item:
        return jsonify({"ok": False, "error": "Produto não encontrado."}), 404
    return jsonify({
        "ok": True,
        "item": _hide_disabled(data, [item])[0],
        "pizza_sizes": data["pizza_sizes"] if item.get("category") == "pizza" else [],
        "store": {
            "whatsapp_number": _whatsapp_number(data["store"]),
            "bordas": data["store"].get("bordas", []),
            "logo": data["store"].get("logo") or "",   # final do envio do pedido
            "order_options": data["store"].get("order_options"),
        },
    })


@app.route("/api/promotion/<int:promo_id>", methods=["GET"])
def get_promotion(promo_id):
    """Dados públicos de uma única promoção, para a página de detalhe."""
    data = db.load_data(include_sales=False)
    promo = next((p for p in data["promotions"] if int(p["id"]) == promo_id), None)
    if not promo:
        return jsonify({"ok": False, "error": "Promoção não encontrada."}), 404
    return jsonify({
        "ok": True,
        "promotion": promo,
        "items": _hide_disabled(data, data["items"]),
        "store": {
            "whatsapp_number": _whatsapp_number(data["store"]),
            "bordas": data["store"].get("bordas", []),
            "logo": data["store"].get("logo") or "",   # final do envio do pedido
            "order_options": data["store"].get("order_options"),
        },
    })


# ---------- taxa de entrega por zona ----------

@app.route("/api/calcular-tarifa", methods=["POST"])
@rate_limit("calcular_tarifa", max_hits=40, window_seconds=300)
def calcular_tarifa():
    """Recebe {address} e devolve {fee, distance_km, cached}. Resposta na
    hora: é só conferir se o texto cita uma zona com taxa fixa conhecida."""
    body = request.get_json(silent=True) or {}
    try:
        result = delivery_fee.calculate_fee(body.get("address"))
    except delivery_fee.DeliveryFeeError as exc:
        payload = {"ok": False, "code": exc.code, "error": exc.message}
        payload.update(exc.extra)
        return jsonify(payload), exc.status
    return jsonify({"ok": True, **result})


# ---------- pedidos do cliente (fila de impressão térmica) ----------

MAX_ORDER_ITEMS = 40
MAX_UNIT_PRICE = 100000.0   # teto por unidade (R$): barra 1e308 e afins
MAX_TROCO = 100000.0


def _price_enforced():
    """PRICE_ENFORCE=1 -> o servidor usa o preço que ele mesmo calculou.
    Sem a variável (padrão) fica em modo observação: grava o preço do
    navegador e só registra no log quando o cálculo do servidor difere."""
    return os.environ.get("PRICE_ENFORCE", "") == "1"


def _pizza_price_for_size(pizza, size, sizes):
    """Mesma fórmula de pizzaPriceForSize() em static/produto.js."""
    own = float(pizza.get("price") or 0)
    if size is None:
        return own
    if not own:
        return float(size.get("price") or 0)
    base = sizes[0] if sizes else None
    return own + float(size.get("price") or 0) - float((base or {}).get("price") or 0)


def _norm_line_name(text):
    """Compara nomes sem ligar para espaços repetidos nem maiúsculas."""
    return " ".join(str(text or "").split()).casefold()


def price_line(entry, data):
    """Recalcula o preço UNITÁRIO de uma linha do carrinho pelo cardápio do
    banco, com a mesma fórmula de static/produto.js (item/tamanho/meia a
    meia/borda) e static/promocao.js (preço + extras dos sabores + bordas).

    Devolve {"price": float|None, "issue": str|None, "hard": bool,
             "name": str|None, "pizza_count": int|None}.
    - price None  -> não deu para calcular com certeza (issue explica). Em
      modo observação quem chama usa o preço do navegador e loga; com
      PRICE_ENFORCE=1 a linha é recusada.
    - hard=True   -> problema CERTO (produto/promoção não existe ou esgotado).
    - name        -> nome da linha montado pelo servidor, no MESMO formato de
      fullProductName() (produto.js) e chosenSlotNames() (promocao.js), que é
      o que print_format.py sabe ler para o ticket.
    """
    def unsure(issue):
        return {"price": None, "issue": issue, "hard": False, "name": None, "pizza_count": None}

    def hard(issue):
        return {"price": None, "issue": issue, "hard": True, "name": None, "pizza_count": None}

    def ok(price, name, pizza_count):
        return {"price": round(price, 2), "issue": None, "hard": False, "name": name, "pizza_count": pizza_count}

    def borda_suffix(borda_id):
        borda = bordas.get(str(borda_id)) if borda_id not in (None, "") else None
        return f" + Borda de {borda.get('name', '')}" if borda else ""

    kind = entry.get("type")
    sel = entry.get("sel")
    try:
        ref_id = int(entry.get("id"))
    except (TypeError, ValueError, OverflowError):
        return unsure("no_id")
    items_by_id = {int(i["id"]): i for i in data.get("items", [])}
    items_by_str = {str(i["id"]): i for i in data.get("items", [])}
    bordas = {str(b.get("id")): b for b in (data.get("store", {}).get("bordas") or []) if isinstance(b, dict)}

    def borda_price(borda_id):
        if borda_id is None or borda_id == "":
            return 0.0
        borda = bordas.get(str(borda_id))
        return None if borda is None else float(borda.get("price") or 0)

    if kind == "item":
        item = items_by_id.get(ref_id)
        if item is None:
            return hard("item_missing")
        if item.get("available") is False:
            return hard("item_unavailable")
        if not isinstance(sel, dict):
            return unsure("no_sel")
        sizes = data.get("pizza_sizes") or []
        base_name = str(item.get("name") or "")
        size_part = ""
        if item.get("category") == "pizza" and sizes:
            size = next((s for s in sizes if str(s["id"]) == str(sel.get("size_id"))), None)
            if size is None:
                return unsure("unknown_size")
            size_part = f" ({size.get('name', '')} {size.get('cm', 0)}cm)"
            split_ids = sel.get("split_ids")
            if split_ids:
                if not isinstance(split_ids, list) or not 2 <= len(split_ids) <= 3:
                    return unsure("bad_split")
                prices = []
                names = []
                for fid in split_ids:
                    flavor = items_by_str.get(str(fid))
                    if flavor is None or flavor.get("category") != "pizza":
                        return unsure("unknown_flavor")
                    if flavor.get("available") is False and int(flavor["id"]) != ref_id:
                        return hard("item_unavailable")
                    prices.append(_pizza_price_for_size(flavor, size, sizes))
                    names.append(str(flavor.get("name") or ""))
                price = max(prices)
                unique_names = list(dict.fromkeys(names))
                if len(unique_names) == 1:
                    base_name = unique_names[0]
                elif len(names) == 2:
                    base_name = f"Meia {names[0]} / Meia {names[1]}"
                else:
                    base_name = " + ".join(f"1/3 {n}" for n in names)
            else:
                price = _pizza_price_for_size(item, size, sizes)
        else:
            price = float(item.get("price") or 0)
        extra = borda_price(sel.get("borda_id"))
        if extra is None:
            return unsure("unknown_borda")
        name = f"{base_name}{size_part}{borda_suffix(sel.get('borda_id'))}"
        return ok(price + extra, name, 1 if item.get("category") == "pizza" else 0)

    if kind == "promotion":
        promo = next((p for p in data.get("promotions", []) if int(p["id"]) == ref_id), None)
        if promo is None:
            return hard("promo_missing")
        slots = promo.get("slots") or []
        if not isinstance(sel, dict) or not isinstance(sel.get("slots"), list):
            return unsure("no_sel")
        if len(sel["slots"]) != len(slots):
            return unsure("bad_sel")
        total = float(promo.get("price") or 0)
        parts = []
        for index, chosen in enumerate(sel["slots"]):
            if not isinstance(chosen, dict) or not isinstance(chosen.get("ids"), list) or not 1 <= len(chosen["ids"]) <= 2:
                return unsure("bad_sel")
            names = []
            for fid in chosen["ids"]:
                flavor = items_by_str.get(str(fid))
                if flavor is None:
                    return unsure("unknown_flavor")
                if flavor.get("available") is False:
                    return hard("item_unavailable")
                total += float(flavor.get("promo_extra") or 0)
                names.append(str(flavor.get("name") or ""))
            extra = borda_price(chosen.get("borda_id"))
            if extra is None:
                return unsure("unknown_borda")
            total += extra
            text = names[0]
            if len(names) == 2 and names[0] != names[1]:
                text = f"Meia {names[0]} / Meia {names[1]}"
            text += borda_suffix(chosen.get("borda_id"))
            slot = slots[index] if isinstance(slots[index], dict) else {}
            label = slot.get("label") or f"Escolha {index + 1}"
            size_name = slot.get("size_name")
            parts.append(f"{label}{f' ({size_name})' if size_name else ''}: {text}")
        name = f"{promo.get('name', '')} ({' | '.join(parts)})"
        pizza_count = sum(1 for s in slots if isinstance(s, dict) and s.get("category") == "pizza")
        return ok(total, name, pizza_count)

    return unsure("no_type")


@app.route("/api/carrinho/conferir", methods=["POST"])
@rate_limit("cart_check", max_hits=60, window_seconds=600)
def cart_check():
    """Usada por cartSyncPrices() (static/cart.js) ao abrir o carrinho:
    devolve o preço atual de cada linha. status "ok" (com unit_price),
    "invalid" (produto/promoção não existe ou esgotou) ou "unsure"
    (não deu para calcular: o navegador não mexe na linha)."""
    body = request.get_json(silent=True)
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or len(items) > MAX_ORDER_ITEMS:
        return jsonify({"ok": False, "error": "Carrinho inválido."}), 400
    data = db.load_data(include_sales=False)
    lines = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "")[:200]
        priced = price_line(entry, data)
        if _uses_disabled_category(entry, data):
            lines.append({"key": key, "status": "invalid"})
        elif priced["price"] is not None:
            lines.append({"key": key, "status": "ok", "unit_price": priced["price"]})
        elif priced["hard"]:
            lines.append({"key": key, "status": "invalid"})
        else:
            lines.append({"key": key, "status": "unsure"})
    return jsonify({"ok": True, "lines": lines})


@app.route("/api/pedidos", methods=["POST"])
@rate_limit("create_order", max_hits=15, window_seconds=600)
def create_order():
    """O carrinho do cliente manda o pedido pra cá antes de abrir o
    WhatsApp, só para que o agente de impressão da pizzaria possa
    imprimir o ticket. Não precisa de login — é o mesmo pedido que o
    cliente já vai mandar por WhatsApp de qualquer forma."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "Pedido inválido."}), 400
    error = _contact_error(body)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    # Reenvio do mesmo pedido: antes do limite por telefone e da loja aberta,
    # para que tentar de novo nunca falhe nem crie um pedido em dobro.
    duplicate = _duplicate_order(_client_ref(body))
    if duplicate:
        return duplicate
    # Além do limite por IP: o mesmo telefone não manda pedidos sem parar.
    phone = re.sub(r"\D", "", str(body.get("customer_phone")))[-11:]
    if _rate_limited(f"order_phone:{phone}", ORDERS_PER_PHONE, 600):
        return jsonify({"ok": False, "error": "Muitos pedidos seguidos com este telefone. Espere alguns minutos ou fale com a pizzaria."}), 429
    return _create_order(body)


ORDERS_PER_PHONE = 6    # por 10 minutos


def _client_ref(body):
    """Chave de repetição gerada pelo navegador (ou None se não vier válida)."""
    value = body.get("client_ref")
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9-]{16,64}", value):
        return value
    return None


def _duplicate_order(client_ref):
    existing = db.get_order_by_client_ref(client_ref) if client_ref else None
    if not existing:
        return None
    return jsonify({"ok": True, "order_id": existing["id"], "track_token": existing["track_token"],
                    "duplicate": True})


def _contact_error(body):
    """Confere os dados de contato do cliente. Mesmas regras de
    cartContactError (static/cart.js). "website" é um campo escondido que
    uma pessoa nunca vê: preenchido = robô de spam."""
    if body.get("website"):
        app.logger.warning("ORDER_SPAM honeypot")
        return "Não foi possível enviar o pedido."
    name = str(body.get("customer_name") or "").strip()
    if sum(c.isalpha() for c in name) < 2 or re.search(r"https?:|www\.", name, re.I):
        return "Digite seu nome para confirmar o pedido."
    digits = re.sub(r"\D", "", str(body.get("customer_phone") or ""))
    if len(digits) > 11 and digits.startswith("55"):
        digits = digits[2:]
    if not 8 <= len(digits) <= 11 or len(set(digits)) == 1:
        return "Confira seu telefone: digite o DDD e o número, por exemplo (21) 99999-9999."
    if str(body.get("delivery_type") or "") == "Entrega (delivery)" and len(str(body.get("address") or "").strip()) < 5:
        return "Digite o endereço de entrega."
    return None


def _create_order(body, staff=None):
    """Valida e grava um pedido. staff = None (cliente) ou, para pedidos feitos
    em /funcionarios: {"delivery_type", "customer_name", "label", "sid"}."""
    data = db.load_data(include_sales=False)
    store = data["store"]
    sync_store_session_now(store)
    if not is_open_now(store):
        return jsonify({"ok": False, "error": "A loja está fechada agora. Não é possível fazer pedidos fora do horário de funcionamento."}), 403

    cart = body.get("items")
    if not isinstance(cart, list) or not cart or len(cart) > MAX_ORDER_ITEMS:
        return jsonify({"ok": False, "error": "Carrinho inválido."}), 400

    enforce = _price_enforced()
    order_items = []
    total = 0.0
    min_check_subtotal = 0.0
    server_total = 0.0   # mesmo total, com o preço do servidor onde ele existe
    n_ok = n_diff = n_unsure = n_name_diff = 0
    for entry in cart:
        if not isinstance(entry, dict):
            return jsonify({"ok": False, "error": "Item de pedido inválido."}), 400
        raw_qty = entry.get("qty")
        if isinstance(raw_qty, float) and raw_qty.is_integer():
            raw_qty = int(raw_qty)
        if type(raw_qty) is not int:
            return jsonify({"ok": False, "error": "Item de pedido inválido."}), 400
        try:
            qty = raw_qty
            unit_price = float(entry.get("unit_price"))
            # Quantas pizzas tem em UMA unidade desta linha (0 para bebida/salgado,
            # 1 para uma pizza normal, 2 para uma promoção de "2 pizzas" etc.).
            # Usado só para o resumo "pizzas vendidas por tipo de entrega" do admin.
            pizza_count = int(entry.get("pizza_count") or 0)
        except (TypeError, ValueError, OverflowError):
            return jsonify({"ok": False, "error": "Item de pedido inválido."}), 400
        # isfinite: o JSON do Flask aceita NaN/Infinity e eles passariam pelas
        # comparações abaixo (NaN < 0 é False) e acabariam gravados / dando 500.
        if (not math.isfinite(unit_price) or qty <= 0 or qty > 500 or unit_price < 0
                or unit_price > MAX_UNIT_PRICE or pizza_count < 0 or pizza_count > 20):
            return jsonify({"ok": False, "error": "Item de pedido inválido."}), 400

        # Preço e nome calculados pelo servidor (ver price_line).
        # - Modo observação (padrão): vale o que o navegador mandou, mas o
        #   pedido ganha um alerta (price_alert) que cozinha, entregador e
        #   ticket mostram quando o preço ou o nome não conferem.
        # - PRICE_ENFORCE=1: valem preço, nome e pizza_count do servidor, e
        #   uma linha que o servidor não consegue calcular é RECUSADA (antes
        #   passava com o preço do navegador, o que anulava a proteção).
        name = str(entry.get("name") or "")[:200]
        if _uses_disabled_category(entry, data):
            return jsonify({"ok": False, "error": f'"{name[:80]}" não está à venda agora. Remova do carrinho.'}), 409
        priced = price_line(entry, data)
        if priced["price"] is None:
            n_unsure += 1
            app.logger.warning("PRICE_UNSURE issue=%s hard=%s type=%s id=%s client=%.2f sel=%s",
                               priced["issue"], priced["hard"], entry.get("type"), entry.get("id"),
                               unit_price, json.dumps(entry.get("sel"), ensure_ascii=False)[:300])
            if enforce:
                if priced["hard"]:
                    return jsonify({"ok": False, "error": "Um item do carrinho não está mais disponível. Atualize o cardápio."}), 409
                return jsonify({"ok": False, "code": "price_unverified",
                                "error": "Não conseguimos conferir um item do carrinho. Remova-o e escolha de novo pelo cardápio."}), 409
        else:
            if abs(priced["price"] - unit_price) > 0.005:
                n_diff += 1
                app.logger.warning("PRICE_DIFF type=%s id=%s client=%.2f server=%.2f enforce=%s sel=%s",
                                   entry.get("type"), entry.get("id"), unit_price, priced["price"], enforce,
                                   json.dumps(entry.get("sel"), ensure_ascii=False)[:300])
            else:
                n_ok += 1
            if _norm_line_name(priced["name"]) != _norm_line_name(name):
                n_name_diff += 1
                app.logger.warning("NAME_DIFF type=%s id=%s enforce=%s client=%r server=%r",
                                   entry.get("type"), entry.get("id"), enforce, name[:120], priced["name"][:120])
            if enforce:
                unit_price = priced["price"]
                name = priced["name"][:200]
                pizza_count = priced["pizza_count"]
        entry_server_price = priced["price"] if priced["price"] is not None else unit_price
        server_total += entry_server_price * qty

        line = {"name": name, "qty": qty, "unit_price": round(unit_price, 2), "pizza_count": pizza_count}
        obs = " ".join(str(entry.get("obs") or "").split())[:120]
        if staff and obs:   # observação por item: só pelo /funcionarios
            line["obs"] = obs
        order_items.append(line)
        total += unit_price * qty
        # Subtotal pro pedido mínimo: usa o preço do servidor quando existe
        # (já vale em modo observação), senão o do navegador.
        min_check_subtotal += entry_server_price * qty

    if not order_items:
        return jsonify({"ok": False, "error": "Carrinho vazio."}), 400

    app.logger.warning("PRICE_CHECK mode=%s lines=%d ok=%d diff=%d unsure=%d name_diff=%d",
                       "enforce" if enforce else "observe", len(order_items), n_ok, n_diff, n_unsure, n_name_diff)

    # Alerta para quem prepara, imprime e cobra (só faz sentido em modo
    # observação: com PRICE_ENFORCE=1 o pedido já foi gravado com os valores
    # do servidor). "diff" = o cardápio dá outro preço ou outro nome: conferir
    # antes de preparar/cobrar. "unsure" = não deu para conferir sozinho.
    price_alert = ""
    if not enforce:
        if n_diff or n_name_diff:
            price_alert = "diff"
        elif n_unsure:
            price_alert = "unsure"

    # Pedido mínimo (só os itens; a taxa de entrega não conta).
    try:
        min_order = float(store.get("min_order") or 0)
    except (TypeError, ValueError):
        min_order = 0.0
    if not staff and min_order > 0 and round(min_check_subtotal, 2) < round(min_order, 2):
        return jsonify({"ok": False, "code": "min_order",
                        "error": f"Pedido mínimo de R$ {min_order:.2f}".replace(".", ",") + " (sem contar a taxa de entrega)."}), 400

    delivery_type = str(body.get("delivery_type") or "")[:60]
    address = str(body.get("address") or "")[:300]
    # Retirada não tem endereço: se o cliente escolheu entrega, digitou o
    # endereço e depois trocou para retirada, o navegador ainda manda o
    # endereço. Guardá-lo fazia o ticket impresso sair com endereço e o
    # pedido ser entregue sem a taxa. Só vale endereço em "Entrega (delivery)".
    if delivery_type != "Entrega (delivery)":
        address = ""
    if staff:
        delivery_type = staff["delivery_type"]
        address = staff.get("address", "")

    if not staff:
        options = store.get("order_options", {})
        if delivery_type == "Entrega (delivery)" and not options.get("delivery", True):
            return jsonify({"ok": False, "error": "As entregas estão desativadas agora."}), 403
        if delivery_type != "Entrega (delivery)" and not options.get("pickup", True):
            return jsonify({"ok": False, "error": "As retiradas estão desativadas agora."}), 403

    # Taxa de entrega: o servidor confere de novo se o endereço cita uma zona
    # com taxa fixa. Não aceitamos o valor vindo do navegador, senão qualquer
    # um mandaria taxa = 0. Sem zona reconhecida -> None ("a combinar" pelo
    # WhatsApp).
    order_delivery_fee = None
    if delivery_type == "Entrega (delivery)":
        order_delivery_fee = delivery_fee.lookup_cached_fee(address)
        if order_delivery_fee is not None:
            total += order_delivery_fee

    payment_method = str(body.get("payment_method") or "")[:60]

    troco_paid_with = None
    troco_amount = None
    raw_troco = body.get("troco_paid_with")
    if raw_troco is not None and payment_method == "Dinheiro":
        try:
            troco_paid_with = round(float(raw_troco), 2)
        except (TypeError, ValueError, OverflowError):
            troco_paid_with = None
        # NaN/inf/valores absurdos não são "troco para" válidos.
        if troco_paid_with is not None and (not math.isfinite(troco_paid_with) or troco_paid_with > MAX_TROCO):
            troco_paid_with = None
        # Se o valor não cobre o total do pedido, não faz sentido como
        # "troco para" — trata como se não tivesse sido informado, em vez
        # de guardar um troco inválido (ex.: negativo).
        if troco_paid_with is not None and troco_paid_with < total:
            troco_paid_with = None
        if troco_paid_with is not None:
            troco_amount = round(troco_paid_with - total, 2)

    order = {
        "created_at": db.datetime_now_iso(),
        "customer_name": (staff["customer_name"] if staff else str(body.get("customer_name") or ""))[:120],
        "customer_phone": "" if staff else str(body.get("customer_phone") or "")[:30],
        "delivery_type": delivery_type,
        "address": address,
        "payment_method": payment_method,
        "notes": str(body.get("notes") or "").strip()[:100],
        "items": order_items,
        "total": round(total, 2),
        "troco_paid_with": troco_paid_with,
        "troco_amount": troco_amount,
        "delivery_fee": order_delivery_fee,
        "price_alert": price_alert,
        # Total pelo cardápio (com a mesma taxa de entrega), só quando há alerta.
        "server_total": round(server_total + (order_delivery_fee or 0), 2) if price_alert else None,
        # Código secreto (impossível de adivinhar) para o cliente acompanhar
        # o pedido em /pedido/<código> sem precisar de login.
        "track_token": secrets.token_urlsafe(12),
        "client_ref": None if staff else _client_ref(body),
    }
    try:
        order_id = db.insert_order(order)
    except sqlite3.IntegrityError:
        # Dois envios do mesmo pedido ao mesmo tempo: fica o primeiro.
        duplicate = _duplicate_order(order["client_ref"])
        if duplicate:
            return duplicate
        raise
    if staff:
        db.insert_staff_order(order_id, staff["sid"], staff["label"], order["created_at"])
    return jsonify({"ok": True, "order_id": order_id, "track_token": order["track_token"]})


# ---------- etapas do pedido: cozinha e acompanhamento do cliente ----------

@app.route("/api/pedido/<token>", methods=["GET"])
def track_order(token):
    """Público (quem tem o código secreto vê). Não devolve endereço nem
    dados de pagamento — só o necessário para mostrar a barra de progresso."""
    order = db.get_order_by_token(token)
    if not order:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    return jsonify({
        "ok": True,
        "order": {
            "id": order["id"],
            "customer_name": order["customer_name"],
            "delivery_type": order["delivery_type"],
            "is_delivery": order["delivery_type"] == db.DELIVERY_TYPE_VALUE,
            "items": order["items"],
            "total": order["total"],
            "created_at": order["created_at"],
            "stage": order["stage"],
            "stage_updated_at": order["stage_updated_at"],
            "can_cancel": order["stage"] == "confirmado",
        },
    })


@app.route("/meus-pedidos")
def meus_pedidos():
    return render_template("meus_pedidos.html")


MY_ORDERS_MAX_HITS = 240   # por IP a cada 10 min (ver /api/meus-pedidos)

CANCEL_TOO_LATE_MESSAGE = (
    "A cozinha já começou a preparar este pedido, então não dá mais para cancelar por aqui. "
    "Se precisar, fale com a pizzaria."
)


@app.route("/api/pedido/<token>/cancelar", methods=["POST"])
@rate_limit("cancel_order", max_hits=10, window_seconds=600)
def customer_cancel_order(token):
    """O cliente cancela o próprio pedido (quem tem o código secreto). Só
    funciona enquanto a cozinha ainda não iniciou o preparo."""
    order = db.get_order_by_token(token)
    if not order:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    if order["stage"] == "cancelado":
        return jsonify({"ok": True})
    if not db.cancel_order_by_token(token):
        return jsonify({"ok": False, "error": CANCEL_TOO_LATE_MESSAGE}), 409
    try:   # foi o próprio cliente: não precisa avisar, só esquecer os aparelhos
        db.delete_order_push_subs(order["id"])
    except Exception as error:
        app.logger.warning("push cliente: limpeza falhou: %s", type(error).__name__)
    return jsonify({"ok": True})


@app.route("/api/meus-pedidos", methods=["POST"])
# A página consulta a cada 10 s (60 vezes em 10 min, mais as consultas ao
# voltar para a aba). Com o limite antigo (20) parava de atualizar em ~3 min.
@rate_limit("my_orders", max_hits=MY_ORDERS_MAX_HITS, window_seconds=600)
def my_orders():
    """'Meus pedidos': o navegador do cliente guarda os códigos dos pedidos
    que ele fez e manda a lista para cá. Não existe login de cliente — só
    quem tem o código secreto de um pedido consegue ver aquele pedido."""
    body = request.get_json(silent=True) or {}
    tokens = body.get("tokens")
    if not isinstance(tokens, list):
        return jsonify({"ok": False, "error": "Lista inválida."}), 400
    now = db.now_store()
    result = []
    for token in tokens[:20]:
        order = db.get_order_by_token(str(token))
        if not order:
            continue
        try:
            age_min = max(0, int((now - datetime.fromisoformat(order["created_at"])).total_seconds() // 60))
        except (TypeError, ValueError):
            age_min = None
        result.append({
            "token": str(token),
            "id": order["id"],
            "delivery_type": order["delivery_type"],
            "is_delivery": order["delivery_type"] == db.DELIVERY_TYPE_VALUE,
            "items": order["items"],
            "total": order["total"],
            "stage": order["stage"],
            "stage_updated_at": order["stage_updated_at"],
            "can_cancel": order["stage"] == "confirmado",
            "age_min": age_min,
        })
    result.sort(key=lambda o: o["id"], reverse=True)
    return jsonify({"ok": True, "orders": result})


@app.route("/api/cozinha/pedidos", methods=["GET"])
@require_kitchen
def kitchen_orders():
    orders = db.list_kitchen_orders()
    now = db.now_store()
    for order in orders:
        order["is_delivery"] = order["delivery_type"] == db.DELIVERY_TYPE_VALUE
        order["is_mesa"] = order["delivery_type"] == STAFF_MESA_TYPE
        # Minutos desde que o pedido chegou (calculado no servidor, pra não
        # depender do fuso horário do navegador).
        try:
            order["age_min"] = max(0, int((now - datetime.fromisoformat(order["created_at"])).total_seconds() // 60))
        except (TypeError, ValueError):
            order["age_min"] = None
    # Cancelados recentes: a tela mostra um aviso grande (só dados úteis, sem telefone).
    cancelled = [{
        "id": o["id"],
        "customer_name": o["customer_name"],
        "is_delivery": o["delivery_type"] == db.DELIVERY_TYPE_VALUE,
        "is_mesa": o["delivery_type"] == STAFF_MESA_TYPE,
        "address": o["address"],
        "payment_method": o["payment_method"],
        "notes": o["notes"],
        "items": o["items"],
        "total": o["total"],
    } for o in db.list_recent_cancelled_orders()]
    return jsonify({"ok": True, "orders": orders, "cancelled": cancelled})


@app.route("/api/cozinha/pedidos/<int:order_id>/avancar", methods=["POST"])
@require_kitchen
def kitchen_advance_order(order_id):
    body = request.get_json(silent=True) or {}
    expected = str(body.get("from_stage") or "")
    if expected not in db.ORDER_STAGES:
        return jsonify({"ok": False, "error": "Etapa inválida."}), 400
    updated = db.advance_order_stage(order_id, expected)
    if not updated:
        return jsonify({"ok": False, "error": "Esse pedido já mudou de etapa. Atualizando a lista..."}), 409
    updated["is_delivery"] = updated["delivery_type"] == db.DELIVERY_TYPE_VALUE
    updated["is_mesa"] = updated["delivery_type"] == STAFF_MESA_TYPE
    if updated["stage"] == "pronto" and updated["is_delivery"]:
        _notify_courier_ready(updated)
    _notify_customer_stage(updated)
    return jsonify({"ok": True, "order": updated})


# ---------- entregador: pedidos em rota + confirmar entrega ----------

@app.route("/entregador")
def entregador():
    return render_template("entregador.html")


@app.route("/api/entregador/login", methods=["POST"])
@rate_limit("courier_login", max_hits=8, window_seconds=300)
def courier_login():
    """Login do entregador, com a senha que o admin define em /admin
    ("Acesso do entregador"). Não usa a senha dos turnos."""
    body = request.get_json(silent=True) or {}
    password = str(body.get("password") or "").strip()
    if not password:
        return jsonify({"ok": False, "error": "Digite a senha do entregador."}), 400
    if _login_globally_blocked("courier"):
        return jsonify({"ok": False, "error": LOGIN_BLOCKED_MESSAGE}), 429
    stored = db.get_courier_password()
    if not stored:
        return jsonify({"ok": False, "error": "A senha do entregador ainda não foi definida. Peça ao administrador."}), 403
    if not check_shift_password(stored, password):
        _record_login_failure("courier")
        return jsonify({"ok": False, "error": "Senha incorreta."}), 401
    session["courier_pw"] = _courier_fingerprint(stored)
    session.permanent = True  # o celular não deve pedir a senha de novo a cada vez que fechar o navegador
    db.open_courier_shift(db.datetime_now_iso())   # começa a contagem das entregas da noite
    return jsonify({"ok": True})


@app.route("/api/entregador/logout", methods=["POST"])
def courier_logout():
    session.pop("courier_pw", None)
    return jsonify({"ok": True})


@app.route("/api/entregador/pedidos", methods=["GET"])
@require_courier
def courier_orders():
    """Pedidos de ENTREGA que o entregador precisa atender: 'pronto' (esperando
    ele pegar na cozinha) e 'em_rota' (já saíram), do mais antigo para o mais
    novo. Retirada nunca aparece aqui. Devolve também a contagem da noite."""
    now = db.now_store()
    orders = []
    for order in db.list_kitchen_orders():
        if order["stage"] not in ("pronto", "em_rota") or order["delivery_type"] != db.DELIVERY_TYPE_VALUE:
            continue
        order["is_delivery"] = True
        # Minutos desde que o pedido entrou nessa etapa (calculado no servidor).
        try:
            minutes = max(0, int((now - datetime.fromisoformat(order["stage_updated_at"])).total_seconds() // 60))
        except (TypeError, ValueError):
            minutes = None
        order["route_min"] = minutes if order["stage"] == "em_rota" else None
        order["ready_min"] = minutes if order["stage"] == "pronto" else None
        orders.append(order)
    # Entregas que ainda estão na cozinha (recebido/em preparo): só para o
    # entregador se organizar; a tela não toca alarme para elas.
    upcoming = []
    for order in db.list_kitchen_orders():
        if order["stage"] not in ("confirmado", "preparando") or order["delivery_type"] != db.DELIVERY_TYPE_VALUE:
            continue
        try:
            age = max(0, int((now - datetime.fromisoformat(order["created_at"])).total_seconds() // 60))
        except (TypeError, ValueError):
            age = None
        upcoming.append({
            "id": order["id"], "stage": order["stage"], "customer_name": order["customer_name"],
            "address": order["address"], "items": order["items"], "age_min": age,
        })
    # Entregas canceladas há pouco: a tela mostra um aviso (sem som).
    cancelled = [{"id": o["id"], "customer_name": o["customer_name"], "address": o["address"]}
                 for o in db.list_recent_cancelled_orders(minutes=60)
                 if o["delivery_type"] == db.DELIVERY_TYPE_VALUE]
    return jsonify({
        "ok": True,
        "orders": orders,
        "upcoming": upcoming,
        "cancelled": cancelled,
        "shift": db.get_open_courier_shift(),
        # True só para a sessão do ENTREGADOR (não para o admin espiando): a tela usa
        # isto para voltar ao login se o admin fechou a noite enquanto ele estava conectado.
        "courier_session": _courier_session_valid(),
    })


@app.route("/api/entregador/pedidos/<int:order_id>/sair", methods=["POST"])
@require_courier
def courier_pickup(order_id):
    """O entregador pegou o pedido pronto na cozinha e saiu para entregar
    ('pronto' -> 'em_rota'). O cliente vê "em rota" sozinho."""
    updated = db.courier_pickup_order(order_id)
    if not updated:
        return jsonify({"ok": False, "error": "Esse pedido já saiu ou não está mais pronto."}), 409
    _notify_customer_stage(updated)
    return jsonify({"ok": True})


@app.route("/api/entregador/pedidos/<int:order_id>/entregar", methods=["POST"])
@require_courier
def courier_deliver_order(order_id):
    """O entregador confirma a entrega: o pedido passa de 'em_rota' para
    'entregue' (e entra na contagem da noite). A cozinha e o cliente veem a
    mudança sozinhos (as telas se atualizam a cada poucos segundos)."""
    # Se o admin fechou a noite e o entregador ainda não voltou ao login, esta
    # entrega abre uma noite nova em vez de ficar sem contar.
    if _courier_session_valid():
        db.open_courier_shift(db.datetime_now_iso())
    updated = db.advance_order_stage(order_id, "em_rota")
    if not updated:
        return jsonify({"ok": False, "error": "Esse pedido já foi confirmado ou não está mais em rota."}), 409
    _notify_customer_stage(updated)
    return jsonify({"ok": True})


# ---------- noite de entregas (contagem do entregador -> admin) ----------

def _courier_session_valid():
    stored = db.get_courier_password()
    return bool(stored) and session.get("courier_pw") == _courier_fingerprint(stored)


@app.route("/api/entregador/turno/iniciar", methods=["POST"])
@require_courier
def courier_shift_start():
    """Garante que existe uma noite aberta. Só a sessão do ENTREGADOR abre
    (o admin só espiando a tela do entregador não começa contagem nenhuma)."""
    if _courier_session_valid():
        return jsonify({"ok": True, "shift": db.open_courier_shift(db.datetime_now_iso())})
    return jsonify({"ok": True, "shift": db.get_open_courier_shift()})


@app.route("/api/entregador/turno/fechar", methods=["POST"])
@require_courier
def courier_shift_close():
    """O entregador toca em "Fechar entregas": a noite é fechada e o total vai
    para o admin. A sessão do entregador é encerrada (na próxima noite, ao
    entrar de novo, começa uma contagem nova)."""
    body = request.get_json(silent=True) or {}
    endpoint = str(body.get("endpoint") or "")
    closed = db.close_courier_shift(db.datetime_now_iso())
    # O aparelho é esquecido aqui, enquanto a sessão ainda vale (depois do
    # logout a chamada de "unsubscribe" já daria 401 e o aviso ficaria salvo).
    if endpoint:
        db.remove_push_sub(endpoint)
    # A sessão termina sempre: se a noite já tinha sido fechada (pelo admin ou
    # em outro aparelho) o entregador não fica preso numa tela sem saída.
    session.pop("courier_pw", None)
    if not closed:
        return jsonify({
            "ok": False,
            "already_closed": True,
            "error": "As entregas já tinham sido fechadas (pelo administrador ou em outro aparelho). Para começar uma nova noite, entre de novo.",
        }), 409
    return jsonify({"ok": True, "shift": closed})


@app.route("/api/admin/entregas/turnos", methods=["GET"])
@require_admin
def admin_courier_shifts():
    open_shift = db.get_open_courier_shift()
    return jsonify({
        "ok": True,
        "open": open_shift,
        # A noite aberta já vem com o detalhe; as fechadas carregam ao tocar na linha.
        "open_deliveries": db.list_courier_deliveries(open_shift["id"]) if open_shift else [],
        "shifts": db.list_closed_courier_shifts(30),
    })


@app.route("/api/admin/entregas/turnos/<int:shift_id>/entregas", methods=["GET"])
@require_admin
def admin_courier_shift_deliveries(shift_id):
    """Detalhe de uma noite do entregador: nome, taxa, endereço e hora de cada
    entrega. Nunca devolve telefone. Noites antigas (sem detalhe) voltam com lista vazia."""
    shift = db.get_courier_shift(shift_id)
    if not shift:
        return jsonify({"ok": False, "error": "Noite não encontrada."}), 404
    deliveries = [
        {
            "customer_name": d["customer_name"],
            "delivery_fee": d["delivery_fee"],
            "address": d["address"],
            "delivered_at": d["delivered_at"],
        }
        for d in db.list_courier_deliveries(shift_id)
    ]
    return jsonify({"ok": True, "shift": shift, "deliveries": deliveries})


@app.route("/api/admin/entregas/turnos/fechar", methods=["POST"])
@require_admin
def admin_close_courier_shift():
    """Fecha à força a noite aberta (ex.: o entregador esqueceu de fechar)."""
    closed = db.close_courier_shift(db.datetime_now_iso())
    if not closed:
        return jsonify({"ok": False, "error": "Não há noite aberta."}), 409
    return jsonify({"ok": True, "shift": closed})


# ---------- avisos push para o entregador ----------

def _vapid_keys():
    """Par de chaves do push: gerado uma vez e guardado no banco (assim não
    precisa configurar nada no Render). Devolve (privada, pública) em base64url."""
    raw = db.get_meta("vapid_keys")
    if not raw:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        key = ec.generate_private_key(ec.SECP256R1())
        b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
        priv = b64(key.private_numbers().private_value.to_bytes(32, "big"))
        pub = b64(key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        raw = db.set_meta_if_absent("vapid_keys", json.dumps({"private": priv, "public": pub}))
    keys = json.loads(raw)
    return keys["private"], keys["public"]


def _vapid_subject():
    explicit = os.environ.get("VAPID_SUBJECT")
    if explicit:
        return explicit
    host = os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "reypizzaria.onrender.com"
    return f"mailto:admin@{host}"


PUSH_REPEAT_EVERY_S = 45   # enquanto o pedido continuar "pronto", repete o aviso
PUSH_REPEAT_MAX = 6        # no máximo 6 lembretes (~4,5 min)
PUSH_TEST_DELAY_S = 12     # tempo para o entregador fechar o app antes do aviso de teste


def _send_push_now(payload, private_key, subject):
    """Envia agora o aviso para todos os aparelhos salvos (a lista é lida a cada
    envio, então aparelhos que deixaram de valer somem sozinhos)."""
    for sub_json in db.list_push_subs():
        try:
            sub = json.loads(sub_json)
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject},
                ttl=900,
                headers={"Urgency": "high"},
                timeout=10,
            )
        except WebPushException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            if status in (404, 410):   # aparelho não recebe mais: esquece
                try:
                    db.remove_push_sub(json.loads(sub_json).get("endpoint", ""))
                except Exception:
                    pass
            else:
                print("push: falha ao enviar:", error)
        except Exception as error:
            print("push: falha ao enviar:", error)


def _notify_courier_ready(order):
    """Manda o aviso "pedido pronto" para o celular do entregador. Roda numa
    thread à parte para o clique da cozinha não esperar o serviço de push, e
    só envia se o entregador tem uma noite aberta (ou seja, está trabalhando).
    Enquanto o pedido continuar "pronto", repete o aviso (o toque do celular é
    curto: o lembrete faz o alarme insistir até ele pegar o pedido)."""
    if webpush is None:
        return
    try:
        if not db.get_open_courier_shift():
            return
        if not db.list_push_subs():
            return
        private_key, _ = _vapid_keys()
    except Exception as error:
        print("push: não foi possível preparar o aviso:", error)
        return

    name = (order.get("customer_name") or "").strip()
    address = (order.get("address") or "").strip()
    payload = json.dumps({
        "title": f"🍕 Pedido #{order['id']} PRONTO!",
        "body": " · ".join(part for part in (name, address) if part) or "Pode retirar na cozinha.",
        "order_id": order["id"],
    }, ensure_ascii=False)
    subject = _vapid_subject()
    order_id = order["id"]

    def send_all():
        _send_push_now(payload, private_key, subject)
        for _ in range(PUSH_REPEAT_MAX):
            time.sleep(PUSH_REPEAT_EVERY_S)
            try:
                # Para de insistir quando ele pegou o pedido, a noite fechou ou não há aparelhos.
                if db.get_order_stage(order_id) != "pronto":
                    return
                if not db.get_open_courier_shift() or not db.list_push_subs():
                    return
            except Exception as error:
                print("push: lembrete cancelado:", error)
                return
            _send_push_now(payload, private_key, subject)

    threading.Thread(target=send_all, daemon=True).start()


# ---------- avisos de status para o CLIENTE (push por pedido) ----------

FINAL_STAGES = ("entregue", "cancelado")
_customer_push_executor = None
_customer_push_lock = threading.Lock()


def _customer_push_text(stage, is_delivery):
    """Texto do aviso. Sem nome nem endereço: aparece na tela bloqueada."""
    if stage == "pronto":
        return ("Seu pedido está pronto e já vai sair para entrega." if is_delivery
                else "Seu pedido está pronto. Pode vir retirar!")
    return {
        "preparando": "Seu pedido está em preparação.",
        "em_rota": "Seu pedido saiu para entrega.",
        "entregue": "Pedido entregue. Bom apetite!",
        "cancelado": "Seu pedido foi cancelado. Se tiver dúvida, fale com a pizzaria.",
    }.get(stage)


def _send_customer_push(order_id, stage):
    """Roda na fila de avisos: manda a etapa para os aparelhos daquele pedido."""
    try:
        subs = db.list_order_push_subs(order_id)
        if not subs:
            return
        info = db.get_order_push_info(order_id)
        if not info or info["stage"] != stage:
            return   # o pedido já mudou de novo: o aviso da etapa nova vem atrás
        body = _customer_push_text(stage, info["delivery_type"] == db.DELIVERY_TYPE_VALUE)
        if not body:
            return
        private_key, _ = _vapid_keys()
        payload = json.dumps({
            "title": f"Rei Pizzaria · Pedido #{order_id}",
            "body": body,
            "order_id": order_id,
            "stage": stage,
            "url": f"/pedido/{info['track_token']}",
        }, ensure_ascii=False)
        subject = _vapid_subject()
        for sub_json in subs:
            endpoint = ""
            try:
                sub = json.loads(sub_json)
                endpoint = sub.get("endpoint", "")
                webpush(
                    subscription_info=sub,
                    data=payload,
                    vapid_private_key=private_key,
                    vapid_claims={"sub": subject},   # dict novo: a biblioteca o altera
                    ttl=3600,
                    headers={"Urgency": "high", "Topic": f"pedido-{order_id}"},
                    timeout=10,
                )
            except Exception as error:
                # O texto do erro pode trazer o endereço do aparelho: só o código.
                status = getattr(getattr(error, "response", None), "status_code", None)
                if status in (404, 410):
                    db.remove_push_endpoint_from_orders(endpoint)
                else:
                    app.logger.warning("push cliente: falha ao enviar (status %s, %s)", status, type(error).__name__)
        if stage in FINAL_STAGES:
            db.delete_order_push_subs(order_id)
    except Exception as error:
        app.logger.warning("push cliente: erro: %s", type(error).__name__)


def _notify_customer_stage(order):
    """Coloca o aviso na fila. Nunca falha nem atrasa o clique de quem avançou.
    Um só trabalhador: os avisos saem na ordem das etapas."""
    global _customer_push_executor
    if webpush is None:
        return
    try:
        with _customer_push_lock:
            if _customer_push_executor is None:
                _customer_push_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="push-cliente")
        _customer_push_executor.submit(_send_customer_push, order["id"], order["stage"])
    except Exception as error:
        app.logger.warning("push cliente: não foi possível agendar: %s", type(error).__name__)


@app.route("/cliente-sw.js")
def customer_service_worker():
    response = send_from_directory(os.path.join(BASE_PATH, "static"), "cliente-sw.js", mimetype="application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/api/push/key", methods=["GET"])
def customer_push_key():
    if webpush is None:
        return jsonify({"ok": True, "enabled": False})
    try:
        return jsonify({"ok": True, "enabled": True, "key": _vapid_keys()[1]})
    except Exception as error:
        app.logger.warning("push cliente: erro nas chaves: %s", type(error).__name__)
        return jsonify({"ok": True, "enabled": False})


def _b64url_length(value):
    if not isinstance(value, str) or len(value) > 200 or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        return None
    try:
        raw = value.rstrip("=")
        return len(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except ValueError:
        return None


@app.route("/api/pedido/<token>/push/subscribe", methods=["POST"])
@rate_limit("order_push_subscribe", max_hits=20, window_seconds=600)
def order_push_subscribe(token):
    order = db.get_order_by_token(token)
    if not order:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    if order["stage"] in FINAL_STAGES:
        return jsonify({"ok": False, "error": "Este pedido já foi encerrado."}), 409
    if webpush is None:
        return jsonify({"ok": False, "error": "Os avisos não estão disponíveis agora."}), 503
    sub = request.get_json(silent=True)
    sub = sub if isinstance(sub, dict) else {}
    endpoint = sub.get("endpoint")
    keys = sub.get("keys")
    if (not isinstance(endpoint, str) or len(endpoint) > 1000 or not _is_push_endpoint_allowed(endpoint)
            or not isinstance(keys, dict)
            or _b64url_length(keys.get("p256dh")) != 65 or _b64url_length(keys.get("auth")) != 16):
        return jsonify({"ok": False, "error": "Inscrição inválida."}), 400
    clean = {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}
    db.save_order_push_sub(order["id"], endpoint, json.dumps(clean))
    return jsonify({"ok": True})


@app.route("/api/pedido/<token>/push/unsubscribe", methods=["POST"])
@rate_limit("order_push_unsubscribe", max_hits=20, window_seconds=600)
def order_push_unsubscribe(token):
    order = db.get_order_by_token(token)
    if not order:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    body = request.get_json(silent=True)
    endpoint = body.get("endpoint") if isinstance(body, dict) else None
    if isinstance(endpoint, str) and endpoint:
        db.remove_order_push_sub(order["id"], endpoint)
    return jsonify({"ok": True})


@app.route("/entregador-sw.js")
def courier_service_worker():
    """O service worker precisa ser servido da raiz do site para poder
    receber os avisos mesmo com a página fechada."""
    response = send_from_directory(os.path.join(BASE_PATH, "static"), "entregador-sw.js", mimetype="application/javascript")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@app.route("/api/entregador/push/key", methods=["GET"])
@require_courier
def courier_push_key():
    if webpush is None:
        return jsonify({"ok": True, "enabled": False})
    try:
        return jsonify({"ok": True, "enabled": True, "key": _vapid_keys()[1]})
    except Exception as error:
        print("push: erro nas chaves:", error)
        return jsonify({"ok": True, "enabled": False})


# O servidor faz POST no endpoint da inscrição: só aceita os serviços de push
# dos navegadores (evita SSRF contra hosts internos ou arbitrários).
_PUSH_HOSTS_EXACT = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
_PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com")


def _is_push_endpoint_allowed(endpoint):
    try:
        parts = urlsplit(endpoint)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or parts.username or parts.password or port not in (None, 443):
        return False
    return host in _PUSH_HOSTS_EXACT or host.endswith(_PUSH_HOST_SUFFIXES)


@app.route("/api/entregador/push/subscribe", methods=["POST"])
@require_courier
def courier_push_subscribe():
    sub = request.get_json(silent=True) or {}
    endpoint = str(sub.get("endpoint") or "")
    keys = sub.get("keys") or {}
    if (len(endpoint) > 1000 or not _is_push_endpoint_allowed(endpoint)
            or not keys.get("p256dh") or not keys.get("auth")):
        return jsonify({"ok": False, "error": "Inscrição inválida."}), 400
    clean = {"endpoint": endpoint, "keys": {"p256dh": str(keys["p256dh"]), "auth": str(keys["auth"])}}
    db.save_push_sub(endpoint, json.dumps(clean))
    return jsonify({"ok": True})


@app.route("/api/entregador/push/unsubscribe", methods=["POST"])
@require_courier
def courier_push_unsubscribe():
    endpoint = str((request.get_json(silent=True) or {}).get("endpoint") or "")
    if endpoint:
        db.remove_push_sub(endpoint)
    return jsonify({"ok": True})


@app.route("/api/entregador/push/testar", methods=["POST"])
@require_courier
def courier_push_test():
    """Manda um aviso de teste em alguns segundos, para o entregador fechar o
    app e conferir que o alarme chega com o app fechado."""
    if webpush is None:
        return jsonify({"ok": False, "error": "Os avisos com o app fechado não estão disponíveis neste servidor."}), 503
    if not db.list_push_subs():
        return jsonify({"ok": False, "error": "Este aparelho ainda não ativou os avisos. Toque em \"Ativar avisos\" primeiro."}), 409
    try:
        private_key, _ = _vapid_keys()
    except Exception as error:
        print("push: erro nas chaves:", error)
        return jsonify({"ok": False, "error": "Não foi possível preparar o aviso de teste."}), 500
    payload = json.dumps({
        "title": "🔔 Teste de aviso",
        "body": "Se você recebeu isto com o app fechado, o alarme de pedido pronto vai funcionar.",
        "order_id": "teste",
        "test": True,
    }, ensure_ascii=False)
    subject = _vapid_subject()

    def later():
        time.sleep(PUSH_TEST_DELAY_S)
        _send_push_now(payload, private_key, subject)

    threading.Thread(target=later, daemon=True).start()
    return jsonify({"ok": True, "delay": PUSH_TEST_DELAY_S})


@app.route("/api/cozinha/pedidos/<int:order_id>/cancelar", methods=["POST"])
@require_kitchen
def kitchen_cancel_order(order_id):
    """Cancela um pedido (trote, endereço errado, cliente desistiu...). Ele
    some do painel da cozinha e não entra na contagem de pizzas vendidas."""
    updated = db.cancel_order(order_id)
    if not updated:
        return jsonify({"ok": False, "error": "Não foi possível cancelar (o pedido já saiu da lista ou já foi cancelado)."}), 409
    _notify_customer_stage(updated)
    return jsonify({"ok": True})


def _parse_money(value, allow_none=False):
    """Valor em reais vindo do navegador -> float >= 0 com 2 casas. ValueError se inválido."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if allow_none:
            return None
        raise ValueError("valor obrigatório")
    if isinstance(value, bool):
        raise ValueError("valor inválido")
    number = round(float(str(value).replace(",", ".")), 2)
    if not 0 <= number <= 100000:   # também rejeita NaN e infinito
        raise ValueError("valor fora do limite")
    return number


EDIT_TEXT_LIMITS = (("customer_name", 120), ("customer_phone", 30), ("address", 300), ("payment_method", 60), ("notes", 500))


@app.route("/api/cozinha/pedidos/<int:order_id>/reimprimir", methods=["POST"])
@require_kitchen
def kitchen_reprint_order(order_id):
    """Volta o pedido para a fila do agente de impressão (ele imprime de novo)."""
    if not db.requeue_print(order_id):
        return jsonify({"ok": False, "error": "Não foi possível reimprimir (pedido não encontrado ou cancelado)."}), 409
    return jsonify({"ok": True})


@app.route("/api/cozinha/pedidos/<int:order_id>/editar", methods=["POST"])
@require_kitchen
def kitchen_edit_order(order_id):
    """Edita dados, valores e itens de um pedido ainda em andamento."""
    body = request.get_json(silent=True) or {}
    fields = {key: str(body.get(key) or "").strip()[:limit] for key, limit in EDIT_TEXT_LIMITS if key in body}
    items = None
    try:
        for key in ("delivery_fee", "troco_paid_with"):
            if key in body:
                fields[key] = _parse_money(body[key], allow_none=True)
        if "total" in body:
            fields["total"] = _parse_money(body["total"])
        if "items" in body:
            raw_items = body["items"]
            if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= MAX_ORDER_ITEMS:
                raise ValueError("itens")
            items = []
            for entry in raw_items:
                if not isinstance(entry, dict):
                    raise ValueError("item")
                qty = float(entry.get("qty"))
                name = str(entry.get("name") or "").strip()[:200]
                if not qty.is_integer() or not 1 <= qty <= 500 or not name:
                    raise ValueError("item")
                raw_index = entry.get("index")
                item = {
                    "index": None if raw_index is None else int(raw_index),   # None = item novo
                    "name": name,
                    "qty": int(qty),
                    "unit_price": _parse_money(entry.get("unit_price")),
                }
                if raw_index is None:
                    pizza_count = int(entry.get("pizza_count") or 0)
                    if not 0 <= pizza_count <= 20:
                        raise ValueError("pizza_count")
                    item["pizza_count"] = pizza_count
                items.append(item)
            indexes = [item["index"] for item in items if item["index"] is not None]
            if len(set(indexes)) != len(indexes):
                raise ValueError("itens repetidos")
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Dados inválidos. Confira quantidades, preços e nomes."}), 400

    try:
        updated = db.update_order_fields(order_id, fields, items)
    except ValueError:
        return jsonify({"ok": False, "error": "Item do pedido inválido. Atualize a lista e tente de novo."}), 400
    if not updated:
        return jsonify({"ok": False, "error": "Esse pedido não pode mais ser editado (já foi entregue ou cancelado)."}), 409
    if body.get("reprint"):
        updated = db.requeue_print(order_id) or updated
    updated["is_delivery"] = updated["delivery_type"] == db.DELIVERY_TYPE_VALUE
    updated["is_mesa"] = updated["delivery_type"] == STAFF_MESA_TYPE
    return jsonify({"ok": True, "order": updated})


@app.route("/api/pedidos/pendentes", methods=["GET"])
@require_print_agent
def pending_orders():
    """Usado pelo programinha da impressora, que fica perguntando aqui
    de tempos em tempos se chegou pedido novo."""
    orders = [print_format.pedido_para_impressao(o) for o in db.list_pending_orders()]
    return jsonify({"ok": True, "orders": orders})


@app.route("/api/pedidos/<int:order_id>/impresso", methods=["POST"])
@require_print_agent
def order_printed(order_id):
    """O programinha avisa aqui depois de imprimir com sucesso, para o
    pedido não ser impresso de novo."""
    marked = db.mark_order_printed(order_id)
    if not marked:
        return jsonify({"ok": False, "error": "Pedido não encontrado ou já estava marcado como impresso."}), 404
    return jsonify({"ok": True})


# ---------- API do administrador ----------

def _safe_shifts(shifts):
    """Turnos sem a senha (nem hash): só um marcador de que existe uma."""
    return [
        {
            "id": shift["id"],
            "name": shift.get("name", ""),
            "password": "__unchanged__" if shift.get("password") else "",
            "has_password": bool(shift.get("password")),
        }
        for shift in shifts
    ]


@app.route("/api/admin/data", methods=["GET"])
@require_admin
def get_admin_data():
    data = db.load_data(include_sales=False)
    data["store"]["is_open"] = is_open_now(data["store"])
    sync_store_session_now(data["store"])
    # No devolver hashes ni contraseñas reales al navegador.
    # El admin solo ve un marcador; si no cambia el campo, se conserva la anterior.
    safe_shifts = _safe_shifts(data.get("shifts", []))
    admin_view = {
        "store": data["store"],
        "today_post": data["today_post"],
        "items": data["items"],
        "promotions": data["promotions"],
        "shifts": safe_shifts,
        "pizza_sizes": data["pizza_sizes"],
        "sections": data["sections"],
        # Número de versão do cardápio: o "Salvar" só é aceito se a tela
        # ainda estiver na versão atual (evita sobrescrever com dados velhos).
        "revision": db.get_menu_revision(),
    }
    return jsonify(admin_view)


@app.route("/api/data", methods=["POST"])
@require_admin
def update_data():
    """Recebe o objeto completo enviado pelo administrador e salva no banco."""
    new_data = request.get_json(silent=True)

    if not isinstance(new_data, dict):
        return jsonify({"ok": False, "error": "Dados inválidos."}), 400

    if "store" not in new_data or "today_post" not in new_data or "items" not in new_data:
        return jsonify({"ok": False, "error": "Estrutura de dados incompleta."}), 400

    if "promotions" not in new_data or not isinstance(new_data["promotions"], list):
        new_data["promotions"] = []

    if "shifts" not in new_data or not isinstance(new_data["shifts"], list):
        new_data["shifts"] = []

    if "pizza_sizes" not in new_data or not isinstance(new_data["pizza_sizes"], list):
        new_data["pizza_sizes"] = []

    # Seções extras: se vier algo que não é lista, ignora (não apaga as atuais).
    if "sections" in new_data and not isinstance(new_data["sections"], list):
        del new_data["sections"]

    for size in new_data["pizza_sizes"]:
        if not isinstance(size, dict) or not str(size.get("name") or "").strip():
            return jsonify({"ok": False, "error": "Existe um tamanho de pizza sem nome."}), 400
        try:
            float(size.get("price", 0))
            int(size.get("cm", 0) or 0)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": f'O tamanho "{size.get("name")}" tem preço ou centímetros inválidos.'}), 400

    store_in = new_data.get("store", {})
    if not isinstance(store_in, dict):
        store_in = {}
    if "bordas" not in store_in or not isinstance(store_in["bordas"], list):
        store_in["bordas"] = []
    for borda in store_in["bordas"]:
        if not isinstance(borda, dict) or not str(borda.get("name") or "").strip():
            return jsonify({"ok": False, "error": "Existe uma borda sem nome."}), 400
        try:
            float(borda.get("price", 0))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": f'A borda "{borda.get("name")}" tem preço inválido.'}), 400
    new_data["store"] = store_in

    # Produtos malformados davam 500 / IntegrityError ao gravar: confere antes
    # de tocar no banco (lista de objetos, id inteiro único, preços finitos).
    if not isinstance(new_data["items"], list):
        return jsonify({"ok": False, "error": "Lista de produtos inválida."}), 400
    seen_item_ids = set()
    for item in new_data["items"]:
        if not isinstance(item, dict):
            return jsonify({"ok": False, "error": "Existe um produto inválido."}), 400
        label = str(item.get("name") or item.get("id") or "?")[:60]
        raw_id = item.get("id")
        try:
            if isinstance(raw_id, bool) or (isinstance(raw_id, float) and not raw_id.is_integer()):
                raise ValueError
            item_id = int(raw_id)
        except (TypeError, ValueError, OverflowError):
            return jsonify({"ok": False, "error": f'O produto "{label}" tem um código (id) inválido.'}), 400
        if item_id in seen_item_ids:
            return jsonify({"ok": False, "error": f'O código (id) {item_id} está repetido em dois produtos.'}), 400
        seen_item_ids.add(item_id)
        item["id"] = item_id
        for field in ("price", "promo_extra"):
            try:
                if not math.isfinite(float(item.get(field, 0) or 0)):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                return jsonify({"ok": False, "error": f'O produto "{label}" tem um valor inválido em "{field}".'}), 400
        item.setdefault("promo_extra", 0)

    for promo in new_data["promotions"]:
        if not isinstance(promo, dict) or not promo.get("name"):
            return jsonify({"ok": False, "error": "Existe uma promoção inválida."}), 400
        if not isinstance(promo.get("slots", []), list) or not promo.get("slots"):
            return jsonify({"ok": False, "error": f'A promoção "{promo.get("name", "")}" precisa ter pelo menos uma escolha.'}), 400

    # Turnos de funcionários não existem mais na tela: mantém o que já estava
    # no banco (o navegador não manda nada útil aqui).
    existing_data = db.load_data(include_sales=False)
    new_data["shifts"] = existing_data.get("shifts", [])

    # Sem número de versão (tela velha guardada no navegador) ou com versão
    # diferente da atual: recusa, pra não apagar produtos por engano.
    revision = new_data.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool):
        return jsonify({"ok": False, "error": "Esta tela está desatualizada. Recarregue a página (Ctrl+F5) e faça as alterações de novo."}), 409

    # save_menu_data nunca mexe na tabela de vendas: elas só são gravadas
    # pela rota de funcionários (insert_sale), uma de cada vez.
    try:
        new_revision = db.save_menu_data(new_data, expected_revision=revision)
    except db.StaleMenuError:
        return jsonify({"ok": False, "error": "O cardápio foi alterado em outra aba ou aparelho depois que esta tela abriu. Suas alterações NÃO foram salvas: recarregue a página (Ctrl+F5) e refaça."}), 409
    # O admin pode ter mexido em force_status ou nos horários: registra na hora
    # a abertura/fechamento (sem depender do intervalo de 30 s).
    sync_store_session_now({**existing_data["store"], **store_in}, force=True)
    return jsonify({"ok": True, "revision": new_revision})


@app.route("/api/admin/backups", methods=["GET"])
@require_admin
def list_menu_backups():
    return jsonify({"ok": True, "backups": db.list_menu_backups()})


@app.route("/api/admin/backups/<int:backup_id>/restaurar", methods=["POST"])
@require_admin
def restore_menu_backup(backup_id):
    """Devolve ao cardápio os produtos que existem no backup e sumiram.
    Não apaga nem altera os produtos que já estão lá."""
    result = db.restore_missing_items(backup_id)
    if result is None:
        return jsonify({"ok": False, "error": "Backup não encontrado."}), 404
    restored, revision = result
    return jsonify({"ok": True, "restored": restored, "count": len(restored), "revision": revision})


@app.route("/api/admin/item/<int:item_id>/disponibilidade", methods=["POST"])
@require_admin
def toggle_item_availability(item_id):
    """Liga/desliga a disponibilidade de um produto na hora (botão
    'Esgotado' do admin), sem precisar salvar o cardápio inteiro."""
    body = request.get_json(silent=True) or {}
    available = bool(body.get("available"))
    ok = db.set_item_availability(item_id, available)
    if not ok:
        return jsonify({"ok": False, "error": "Produto não encontrado."}), 404
    return jsonify({"ok": True, "available": available})


@app.route("/api/admin/item/<int:item_id>/destaque", methods=["POST"])
@require_admin
def toggle_item_featured(item_id):
    """Estrela de destaque ("Mais pedidos") do admin: aplica na hora."""
    body = request.get_json(silent=True) or {}
    featured = bool(body.get("featured"))
    if not db.set_item_featured(item_id, featured):
        return jsonify({"ok": False, "error": "Produto não encontrado."}), 404
    return jsonify({"ok": True, "featured": featured})


@app.route("/api/admin/loja/status", methods=["POST"])
@require_admin
def set_store_status():
    """Automático / forçar aberto / forçar fechado, na hora (sem 'Salvar')."""
    body = request.get_json(silent=True) or {}
    value = body.get("force_status")
    if value not in (None, True, False):
        return jsonify({"ok": False, "error": "Status inválido."}), 400
    db.set_store_force_status(value)
    store = db.load_data(include_sales=False)["store"]
    sync_store_session_now(store, force=True)
    return jsonify({"ok": True, "force_status": value, "open": is_open_now(store)})


@app.route("/api/admin/loja/opcoes", methods=["POST"])
@require_admin
def set_order_options():
    """Liga/desliga entrega, retirada ou uma categoria do cardápio, na hora."""
    body = request.get_json(silent=True) or {}
    key = body.get("key")
    enabled = body.get("enabled")
    if not isinstance(key, str) or not 1 <= len(key) <= 60 or not isinstance(enabled, bool):
        return jsonify({"ok": False, "error": "Opção inválida."}), 400
    return jsonify({"ok": True, "order_options": db.set_order_option(key, enabled)})


@app.route("/api/admin/print-token/regenerate", methods=["POST"])
@require_admin
def regenerate_print_token():
    """Gera um novo token para o agente de impressão. Depois de gerar,
    é preciso atualizar esse mesmo valor no arquivo de configuração do
    programinha que roda no computador da pizzaria (imprimir_agent.py)."""
    token = secrets.token_hex(16)
    db.set_print_agent_token(token)
    return jsonify({"ok": True, "token": token})


@app.route("/api/admin/entregador", methods=["GET"])
@require_admin
def admin_courier_status():
    return jsonify({"ok": True, "has_password": bool(db.get_courier_password())})


@app.route("/api/admin/entregador/senha", methods=["POST"])
@require_admin
def admin_set_courier_password():
    """Define ou troca a senha do entregador. Quem estava logado com a senha
    antiga é desconectado na próxima atualização da tela."""
    body = request.get_json(silent=True) or {}
    password = str(body.get("password") or "").strip()
    if len(password) < STAFF_PASSWORD_MIN:
        return jsonify({"ok": False, "error": f"A senha precisa ter pelo menos {STAFF_PASSWORD_MIN} caracteres."}), 400
    if len(password) > 64:
        return jsonify({"ok": False, "error": "Senha muito longa (máximo 64 caracteres)."}), 400
    db.set_courier_password(hash_shift_password(password))
    return jsonify({"ok": True, "has_password": True})


# A "noite" de trabalho vai do meio-dia ao meio-dia seguinte: a loja abre por
# volta das 18h e fecha por volta das 2h, então abrir mais cedo ou mais tarde
# (ou abrir/fechar à mão no meio) nunca divide nem troca a noite.
NIGHT_CUTOFF_HOUR = 12


def _business_date(dt):
    return (dt - timedelta(hours=NIGHT_CUTOFF_HOUR)).date()


def _night_bounds(night):
    start = datetime(night.year, night.month, night.day, NIGHT_CUTOFF_HOUR)
    return start, start + timedelta(days=1)


def _parse_night(value):
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        return None


def _orders_in_period(orders, period, night=None):
    """Filtra pedidos pelo campo created_at. 'today' = a noite de trabalho atual;
    'night' = a noite `night` (date); 'week' = últimos 7 dias; outro valor = tudo."""
    if period not in ("today", "night", "week"):
        return orders
    now = db.now_store()
    upper = None
    if period in ("today", "night"):
        cutoff, upper = _night_bounds(night or _business_date(now))
    else:
        cutoff = now - timedelta(days=7)
    result = []
    for o in orders:
        try:
            ts = datetime.fromisoformat(o.get("created_at", ""))
        except ValueError:
            continue
        if ts >= cutoff and (upper is None or ts < upper):
            result.append(o)
    return result


def _recent_nights(orders, limit=30):
    """Noites com pedidos ou com a loja aberta, mais novas primeiro, + quantos pedidos."""
    counts = {}
    for o in orders:
        try:
            d = _business_date(datetime.fromisoformat(o.get("created_at", "")))
        except ValueError:
            continue
        if o.get("stage") != "cancelado":
            counts[d] = counts.get(d, 0) + 1
    for sess in db.list_store_sessions(60):
        try:
            counts.setdefault(_business_date(datetime.fromisoformat(sess["opened_at"])), 0)
        except (TypeError, ValueError):
            continue
    counts.setdefault(_business_date(db.now_store()), 0)
    return [{"date": d.isoformat(), "orders": counts[d]} for d in sorted(counts, reverse=True)[:limit]]


def _night_info(night):
    """Primeira abertura e último fechamento da loja dentro da noite."""
    start, end = _night_bounds(night)
    sessions = db.list_store_sessions_between(start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"))
    if not sessions:
        return {"date": night.isoformat(), "opened_at": None, "closed_at": None}
    still_open = any(not x["closed_at"] for x in sessions)
    return {
        "date": night.isoformat(),
        "opened_at": min(x["opened_at"] for x in sessions),
        "closed_at": None if still_open else max(x["closed_at"] for x in sessions),
    }


@app.route("/api/admin/pedidos/historico", methods=["GET"])
@require_admin
def admin_pedidos_historico():
    """Histórico dos pedidos feitos pelo site (os mesmos que passam pelo
    painel da cozinha), com o total de pizzas vendidas separado por tipo de
    entrega. period: 'today' (padrão), 'week' ou 'all'."""
    period = request.args.get("period", "today")
    sync_store_session_now()   # limitado a 1x/30 s; garante a noite certa mesmo sem visitas ao site
    night = _parse_night(request.args.get("night")) if period == "night" else None
    if period == "night" and not night:
        period = "today"
    if period == "today":
        night = _business_date(db.now_store())
    all_orders = db.list_all_orders()
    orders = _orders_in_period(all_orders, period, night)
    courier = None
    if night:
        start, end = _night_bounds(night)
        done = db.courier_deliveries_between(start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"))
        courier = {"deliveries": len(done), "fees": round(sum(float(d["delivery_fee"] or 0) for d in done), 2)}

    pizzas_por_entrega = {}
    active_orders = 0
    for o in orders:
        if o.get("stage") == "cancelado":
            continue
        active_orders += 1
        dt_label = o.get("delivery_type") or "Não informado"
        pizzas = sum(int(item.get("pizza_count") or 0) * int(item.get("qty") or 0) for item in o.get("items", []))
        if pizzas:
            pizzas_por_entrega[dt_label] = pizzas_por_entrega.get(dt_label, 0) + pizzas

    return jsonify({
        "ok": True,
        "orders": orders[:200],
        "total_pedidos": active_orders,
        "pizzas_por_entrega": [{"delivery_type": k, "qty": v} for k, v in pizzas_por_entrega.items()],
        # Noite escolhida (abertura/fechamento), noites para escolher e o entregador.
        "night": _night_info(night) if night else None,
        "current_night": _business_date(db.now_store()).isoformat(),
        "nights": _recent_nights(all_orders),
        "courier": courier,
        "sessions": db.list_store_sessions(10),
    })


@app.route("/api/admin/pedidos/historico/limpar-hoje", methods=["POST"])
@require_admin
def admin_limpar_historico_hoje():
    """Apaga do histórico os pedidos DESTA NOITE (o mesmo corte de "hoje" do
    admin) que já terminaram (entregues ou cancelados). Pedidos ainda em
    andamento (confirmado/preparando/pronto/em_rota) nunca são apagados por
    aqui, pra não quebrar o painel da cozinha nem o acompanhamento do cliente."""
    sync_store_session_now(force=True)
    orders = _orders_in_period(db.list_all_orders(), "today")
    ids = [o["id"] for o in orders if o.get("stage") in ("entregue", "cancelado")]
    deleted = db.delete_orders(ids)
    return jsonify({"ok": True, "deleted": deleted})


@app.route("/api/admin/sales", methods=["GET"])
@require_admin
def admin_sales():
    data = db.load_data()
    sales = data["sales"]

    total_geral = round(sum(float(s.get("total", 0)) for s in sales), 2)

    by_shift = {}
    for s in sales:
        key = s.get("shift_name") or "Turno removido"
        by_shift[key] = round(by_shift.get(key, 0) + float(s.get("total", 0)), 2)

    week_ago = db.now_store() - timedelta(days=7)
    total_semana = 0.0
    for s in sales:
        try:
            ts = datetime.fromisoformat(s.get("timestamp", ""))
        except ValueError:
            continue
        if ts >= week_ago:
            total_semana += float(s.get("total", 0))
    total_semana = round(total_semana, 2)

    # Total desta noite (mesmo corte de "Noite" no histórico). None = ainda não há
    # nenhuma abertura registrada: a tela simplesmente não mostra o cartão.
    total_noite = None
    window = _night_window()
    if window:
        start, end = window
        total_noite = 0.0
        for s in sales:
            try:
                ts = datetime.fromisoformat(s.get("timestamp", ""))
            except ValueError:
                continue
            if ts >= start and (end is None or ts <= end):
                total_noite += float(s.get("total", 0))
        total_noite = round(total_noite, 2)

    recent = sorted(sales, key=lambda s: s.get("timestamp", ""), reverse=True)[:80]

    return jsonify({
        "ok": True,
        "shifts": _safe_shifts(data["shifts"]),
        "sales": recent,
        "stats": {
            "total_geral": total_geral,
            "total_semana": total_semana,
            "total_noite": total_noite,
            "by_shift": by_shift,
        },
    })


# ---------- API dos funcionários ----------

@app.route("/api/employee/login", methods=["POST"])
@rate_limit("employee_login", max_hits=8, window_seconds=300)
def employee_login():
    """Login da tela da cozinha (/cozinha)."""
    body = request.get_json(silent=True) or {}
    password = str(body.get("password") or "").strip()
    if not password:
        return jsonify({"ok": False, "error": "Digite a senha da cozinha."}), 400
    if _login_globally_blocked("employee"):
        return jsonify({"ok": False, "error": LOGIN_BLOCKED_MESSAGE}), 429
    if KITCHEN_PASSWORD and hmac.compare_digest(password.encode("utf-8"), KITCHEN_PASSWORD.encode("utf-8")):
        session["kitchen_fp"] = _courier_fingerprint(KITCHEN_PASSWORD)
        return jsonify({"ok": True})
    _record_login_failure("employee")
    return jsonify({"ok": False, "error": "Senha incorreta."}), 401


@app.route("/api/employee/logout", methods=["POST"])
def employee_logout():
    for key in ("kitchen_fp", "shift_id", "shift_name", "shift_pw"):
        session.pop(key, None)
    return jsonify({"ok": True})


# ---------- funcionários: pedidos de mesa/retirada (acesso aprovado pelo admin) ----------

STAFF_MESA_TYPE = "Mesa"
STAFF_RETIRADA_TYPE = "Retirada no local"
STAFF_PAYMENTS = ("Pagar no final", "Dinheiro", "Pix", "Cartão")


STAFF_NAME_MAX = 40


@app.route("/api/funcionarios/solicitar", methods=["POST"])
@rate_limit("staff_request", max_hits=6, window_seconds=300)
def staff_request_access():
    """O funcionário digita o nome e espera o admin aceitar ou recusar."""
    body = request.get_json(silent=True) or {}
    name = " ".join(str(body.get("name") or "").split())[:STAFF_NAME_MAX]
    if len(name) < 2:
        return jsonify({"ok": False, "error": "Digite seu nome."}), 400
    sid = _staff_open_sid()
    if not sid:
        return jsonify({"ok": False, "error": "A loja está fechada. Só dá para pedir acesso com a loja aberta."}), 403
    row, _ = _staff_request_state()
    if row and row["status"] == "pending":
        return jsonify({"ok": True, "status": "pending", "name": row["name"]})
    token = secrets.token_urlsafe(16)
    req_id = db.create_staff_request(sid, name, token)
    if req_id is None:
        return jsonify({"ok": False, "error": "Há pedidos demais esperando. Fale com o gerente."}), 429
    session["staff_req"], session["staff_req_t"] = req_id, token
    session.pop("staff_fp", None)
    return jsonify({"ok": True, "status": "pending", "name": name})


@app.route("/api/funcionarios/login-claiton", methods=["POST"])
@rate_limit("staff_login", max_hits=8, window_seconds=300)
def staff_login_claiton():
    body = request.get_json(silent=True) or {}
    password = str(body.get("password") or "")
    if not password:
        return jsonify({"ok": False, "error": "Digite a senha."}), 400
    if _login_globally_blocked("staff"):
        return jsonify({"ok": False, "error": LOGIN_BLOCKED_MESSAGE}), 429
    sid = _staff_open_sid()
    if not sid:
        return jsonify({"ok": False, "error": "A loja está fechada."}), 403
    stored = db.get_meta(db.CLAITON_KEY)
    if not stored:
        return jsonify({"ok": False, "error": "A senha do Claiton ainda não foi definida no admin."}), 403
    if not check_shift_password(stored, password):
        _record_login_failure("staff")
        return jsonify({"ok": False, "error": "Senha incorreta."}), 401
    session["staff_fp"] = _claiton_fingerprint(sid, stored)
    return jsonify({"ok": True})


@app.route("/api/funcionarios/logout", methods=["POST"])
def staff_logout():
    session.pop("staff_fp", None)
    session.pop("staff_req", None)
    session.pop("staff_req_t", None)
    return jsonify({"ok": True})


@app.route("/api/funcionarios/sessao", methods=["GET"])
def staff_session_status():
    """status: approved | pending | rejected | None (sem pedido)."""
    if _staff_session_valid():
        return jsonify({"ok": True, "status": "approved"})
    row, _ = _staff_request_state()
    status = row["status"] if row else None
    return jsonify({"ok": False, "status": status if status in ("pending", "rejected") else None,
                    "name": row["name"] if row else ""})


def _staff_order_view(o):
    return {
        "id": o["id"],
        "label": o.get("staff_label") or o["customer_name"],
        "delivery_type": o["delivery_type"],
        "is_mesa": o["delivery_type"] == STAFF_MESA_TYPE,
        "is_delivery": o["delivery_type"] == db.DELIVERY_TYPE_VALUE,
        "address": o.get("address") or "",
        "items": o["items"],
        "total": o["total"],
        "payment_method": o["payment_method"],
        "notes": o["notes"],
        "stage": o["stage"],
        "created_at": o["created_at"],
        "stage_updated_at": o["stage_updated_at"],
        "price_alert": o.get("price_alert") or "",
    }


@app.route("/api/funcionarios/pedidos", methods=["GET"])
@require_staff
def staff_list_orders():
    sid, _ = _staff_session_valid()
    return jsonify({"ok": True, "orders": [_staff_order_view(o) for o in db.list_staff_orders(sid)]})


@app.route("/api/funcionarios/pedidos", methods=["POST"])
@rate_limit("staff_order", max_hits=60, window_seconds=600)
@require_staff
def staff_create_order():
    sid, _ = _staff_session_valid()
    body = request.get_json(silent=True) or {}
    mode = body.get("mode")
    name = " ".join(str(body.get("customer_name") or "").split())[:60]
    if mode == "mesa":
        staff = {"delivery_type": STAFF_MESA_TYPE, "label": f"Mesa · {name}" if name else "Mesa",
                 "customer_name": f"Mesa · {name}" if name else "Mesa"}
    elif mode == "retirada":
        if not name:
            return jsonify({"ok": False, "error": "Digite o nome de quem vai retirar."}), 400
        staff = {"delivery_type": STAFF_RETIRADA_TYPE, "label": f"Retirada · {name}", "customer_name": name}
    elif mode == "entrega":
        zone = str(body.get("zone") or "").strip()
        street = " ".join(str(body.get("street") or "").split())[:200]
        if delivery_fee.match_neighborhood_fee(zone) is None:
            return jsonify({"ok": False, "error": "Escolha o bairro da entrega."}), 400
        if not name:
            return jsonify({"ok": False, "error": "Digite o nome do cliente."}), 400
        if len(street) < 3:
            return jsonify({"ok": False, "error": "Digite o endereço da entrega."}), 400
        staff = {"delivery_type": db.DELIVERY_TYPE_VALUE, "label": f"Entrega · {name}",
                 "customer_name": name, "address": f"{zone} - {street}"}
    else:
        return jsonify({"ok": False, "error": "Escolha Mesa, Retirada ou Entrega."}), 400
    staff["sid"] = sid
    payment = body.get("payment_method")
    body = {
        "items": body.get("items"),
        "payment_method": payment if payment in STAFF_PAYMENTS else STAFF_PAYMENTS[0],
        "notes": body.get("notes"),
    }
    return _create_order(body, staff=staff)


@app.route("/api/funcionarios/pedidos/<int:order_id>/entregue", methods=["POST"])
@require_staff
def staff_mark_delivered(order_id):
    """Garçom/balcão marca 'entregue' um pedido PRONTO feito nesta noite."""
    sid, _ = _staff_session_valid()
    if db.staff_order_session(order_id) != sid:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    updated = db.advance_order_stage(order_id, "pronto")
    if not updated or updated["stage"] != "entregue":
        return jsonify({"ok": False, "error": "O pedido ainda não está pronto (ou já foi entregue)."}), 409
    _notify_customer_stage(updated)
    return jsonify({"ok": True})


@app.route("/api/admin/funcionarios/pedidos-acesso", methods=["GET"])
@require_admin
def admin_staff_requests():
    sid = _staff_open_sid()
    reqs = db.list_staff_requests(sid) if sid else []
    return jsonify({
        "ok": True,
        "open": bool(sid),
        "requests": [{"id": r["id"], "name": r["name"], "status": r["status"], "created_at": r["created_at"]} for r in reqs],
        "has_claiton_password": bool(db.get_meta(db.CLAITON_KEY)),
    })


@app.route("/api/admin/funcionarios/pedidos-acesso/<int:req_id>", methods=["POST"])
@require_admin
def admin_staff_request_decide(req_id):
    """action: aceitar | recusar (recusar também remove quem já tinha sido aceito)."""
    action = (request.get_json(silent=True) or {}).get("action")
    status = {"aceitar": "approved", "recusar": "rejected"}.get(action)
    sid = _staff_open_sid()
    if not status or not sid or not db.set_staff_request_status(req_id, sid, status):
        return jsonify({"ok": False, "error": "Pedido não encontrado (a loja pode ter fechado)."}), 404
    return jsonify({"ok": True})


@app.route("/api/admin/funcionarios/claiton-senha", methods=["POST"])
@require_admin
def admin_set_claiton_password():
    """Define ou troca a senha fixa do Claiton (guardada só como hash)."""
    password = str((request.get_json(silent=True) or {}).get("password") or "").strip()
    if len(password) < STAFF_PASSWORD_MIN:
        return jsonify({"ok": False, "error": f"A senha precisa ter pelo menos {STAFF_PASSWORD_MIN} caracteres."}), 400
    if len(password) > 64:
        return jsonify({"ok": False, "error": "Senha muito longa (máximo 64 caracteres)."}), 400
    db.set_meta(db.CLAITON_KEY, hash_shift_password(password))
    return jsonify({"ok": True, "has_claiton_password": True})


# ---------- upload de imagens (somente admin) ----------

@app.route("/api/upload-image", methods=["POST"])
@require_admin
def upload_image():
    """Recebe uma imagem do computador e salva em static/uploads/."""
    if "image" not in request.files:
        return jsonify({"ok": False, "error": "Nenhuma imagem foi enviada."}), 400

    file = request.files["image"]

    if not file or not file.filename:
        return jsonify({"ok": False, "error": "Nenhuma imagem foi selecionada."}), 400

    if not is_allowed_image(file.filename):
        return jsonify({
            "ok": False,
            "error": "Formato não permitido. Use PNG, JPG, JPEG, WEBP ou GIF."
        }), 400

    # A extensão vem do nome original (já validado por is_allowed_image; o
    # secure_filename apagava nomes não-ASCII e rsplit(...)[1] dava IndexError)
    # e o conteúdo precisa ter a assinatura real de uma imagem permitida.
    # Se a assinatura é de outro formato (ex.: .webp salvo como .jpg), vale a
    # assinatura, para o arquivo ser servido com o tipo certo.
    head = file.stream.read(16)
    file.stream.seek(0)
    detected = _detect_image_extension(head)
    if not detected:
        return jsonify({"ok": False, "error": "O arquivo não parece ser uma imagem válida (PNG, JPG, WEBP ou GIF)."}), 400
    extension = file.filename.rsplit(".", 1)[1].lower()
    if _IMAGE_EXTENSION_FAMILY.get(extension) != detected:
        extension = detected
    filename = f"{uuid.uuid4().hex}.{extension}"
    destination = os.path.join(UPLOAD_FOLDER, filename)

    file.save(destination)

    return jsonify({
        "ok": True,
        "url": f"/static/uploads/{filename}",
        "filename": filename
    })


@app.errorhandler(413)
def file_too_large(error):
    return jsonify({
        "ok": False,
        "error": "A imagem é muito grande. O limite é 8 MB."
    }), 413


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
