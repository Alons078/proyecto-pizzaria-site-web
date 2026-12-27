# -*- coding: utf-8 -*-
"""
Agente de impressão da Rei Pizzaria (v3 - número da noite, mesa/retirada/entrega).

O que este programa faz:
1. Pergunta ao site, a cada poucos segundos, se chegou pedido novo.
2. Formata o ticket (número do pedido NA NOITE, tipo MESA / RETIRADA /
   ENTREGA, cliente, itens com sabores / borda / OBS, resumo
   financeiro) e manda direto para a impressora térmica pela fila RAW do
   Windows (ESC/POS).
3. Depois de imprimir, avisa ao site que o pedido foi impresso.

Modos de uso:
    python imprimir_agent.py             -> roda o agente normalmente
    python imprimir_agent.py --preview   -> mostra os tickets de exemplo na tela
    python imprimir_agent.py --teste     -> imprime o ticket de exemplo na impressora

Robustez: se a impressora estiver sem papel, desligada ou desconectada, o
agente NÃO fecha e NÃO marca o pedido como impresso: espera e tenta de novo.
"""

import os
import sys
import time
import json
import re
import textwrap
from datetime import datetime, timedelta

try:
    import requests
except ImportError:
    print("Falta instalar a biblioteca 'requests'. Rode: pip install requests")
    sys.exit(1)

# pywin32 só é obrigatório para imprimir de verdade (não para --preview).
try:
    import win32print
except ImportError:
    win32print = None


# ======================= CONFIGURAÇÃO =======================

# Endereço do site no Render, SEM barra no final.
SERVER_URL = "https://rei-pizzaria.onrender.com"

# Token do painel admin (Loja > "Agente de impressão"). Prefira definir a
# variável de ambiente PRINT_TOKEN em vez de escrever o token neste arquivo.
PRINT_TOKEN = os.environ.get("PRINT_TOKEN", "COLE_AQUI_O_TOKEN")

# Nome EXATO da impressora (rode listar_impressoras.py para descobrir).
PRINTER_NAME = "POS-58(copy of 1)"

# De quantos em quantos segundos verificar pedidos novos.
POLL_SECONDS = 5

# Se a impressora der erro (sem papel, offline...), espera isto antes de tentar.
PAUSA_ERRO_IMPRESSORA = 15

# Fonte do ticket: "B" = letra menor (um pouco menor que a "A"), "A" = letra
# normal. O título, o número do pedido e o tipo continuam grandes.
# Papel 80mm (Tomate MDK-082).
FONTE_CORPO = "A"

# Caracteres por linha (papel 80mm): fonte A = 48 | fonte B = 64.
# Se o texto sair quebrado no meio das palavras, diminua; se sobrar espaço
# à direita, aumente.
LINE_WIDTH = 64 if FONTE_CORPO == "B" else 48

# Textos longos quebram 1 caractere antes do fim da linha. Se o texto
# chegar exatamente na borda, a impressora quebra sozinha E o agente manda
# outra quebra: sai uma linha em branco e o papel fica maior.
LARGURA_QUEBRA = LINE_WIDTH - 1

# Nome no topo do ticket, em letra gigante.
NOME_LOJA = "REI PIZZARIA"

# Letras normais que cabem na largura física do papel (só para o título).
TITULO_COLUNAS = 48

# Separador decimal dos preços: "." (igual ao exemplo pedido) ou ",".
SEPARADOR_DECIMAL = "."

# Desenha "└─" nas escolhas. Se sua impressora imprimir símbolos estranhos,
# ponha False e será usado "|-" (ASCII puro).
USAR_ARVORE = True

# Tabela de caracteres da impressora (ESC t n). 3 = PC860 (português).
# Use None para não enviar o comando.
CODEPAGE_ESCPOS = 3

# Número no ticket: 1, 2, 3... recomeça a cada noite. O site manda esse
# número pronto (campo "numero_noite"); se o site ainda for a versão antiga,
# o agente conta sozinho, neste computador. O número do pedido NO SISTEMA
# (o da tela da cozinha) não muda.
# A "noite" vira nesta hora da manhã: um pedido da 0h30 ainda conta na
# noite anterior. Use a mesma hora do site (PRINT_DAY_START_HOUR, padrão 6).
HORA_VIRADA_NOITE = 6

# Linha pequena "Sistema: #1550" embaixo do número, para achar o pedido na
# tela da cozinha. Ponha False para não imprimir.
MOSTRAR_NUMERO_SISTEMA = True

# Observações (OBS) em letra branca com fundo preto, para a cozinha não
# deixar passar. Se sua impressora imprimir lixo no lugar, ponha False.
DESTACAR_OBS = True

# Tipo do pedido (MESA / RETIRADA / ENTREGA) em faixa preta. Mesmo aviso.
DESTACAR_TIPO = True

# Arquivo local que lembra quais pedidos já saíram no papel (evita imprimir
# duas vezes se o aviso ao site falhar).
ARQUIVO_IMPRESSOS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "pedidos_impressos.json")

# Arquivo local com a numeração da noite (só usado se o site não mandar).
ARQUIVO_NUMEROS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "numeros_noite.json")

# ================================================================


# ------------------------ comandos ESC/POS ------------------------
ESC = b"\x1b"
GS = b"\x1d"
INIT = ESC + b"@"
BOLD_ON = ESC + b"E\x01"
BOLD_OFF = ESC + b"E\x00"
ALIGN_CENTER = ESC + b"a\x01"
ALIGN_LEFT = ESC + b"a\x00"
DOUBLE_OFF = GS + b"!\x00"
CUT = GS + b"V\x01"
FEED = b"\n"
FONT_A = ESC + b"M\x00"
FONT_B = ESC + b"M\x01"
FONT_CORPO = FONT_B if FONTE_CORPO == "B" else FONT_A
INVERT_ON = GS + b"B\x01"    # branco sobre preto
INVERT_OFF = GS + b"B\x00"


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class ErroImpressora(Exception):
    """Problema físico/de configuração da impressora (sem papel, offline...)."""


# ------------------------ utilidades de texto ------------------------
def hora_legivel(valor):
    """'2026-09-30T19:42:10' -> '30/09 19:42' (se não der, devolve como veio)."""
    try:
        return datetime.fromisoformat(str(valor)).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return limpar(valor)


def limpar(valor):
    """Texto seguro para o ticket: uma linha, sem caracteres de controle.
    (Impede que um cliente escreva códigos ESC/POS nas observações.)"""
    if valor is None:
        return ""
    s = str(valor).replace("\r", " ").replace("\n", " ").replace("\t", " ")
    s = "".join(ch for ch in s if ch >= " " and ch != "\x7f")
    return " ".join(s.split())


def texto(s):
    """Converte para bytes na tabela cp860 (acentos do português)."""
    try:
        return s.encode("cp860", errors="replace")
    except Exception:
        return s.encode("ascii", errors="replace")


def tamanho_letra(largura, altura):
    largura = max(1, min(8, largura))
    altura = max(1, min(8, altura))
    return GS + b"!" + bytes([((largura - 1) << 4) | (altura - 1)])


def numero(valor, padrao=0.0):
    """Converte 12, '12.5' ou '12,50' em float, sem estourar erro."""
    if valor is None or valor == "":
        return padrao
    try:
        if isinstance(valor, str):
            valor = valor.replace("R$", "").strip().replace(",", ".")
        return float(valor)
    except (TypeError, ValueError):
        return padrao


def dinheiro(valor):
    s = f"R$ {valor:.2f}"
    return s if SEPARADOR_DECIMAL == "." else s.replace(".", SEPARADOR_DECIMAL)


def pega(dic, *chaves):
    """Primeiro valor não vazio entre várias chaves possíveis."""
    for c in chaves:
        v = dic.get(c)
        if v not in (None, ""):
            return v
    return None


def envolver(prefixo, conteudo, recuo=None):
    """Quebra em linhas da largura do papel, com recuo nas linhas seguintes."""
    if recuo is None:
        recuo = " " * len(prefixo)
    linhas = textwrap.wrap(conteudo, width=LARGURA_QUEBRA, initial_indent=prefixo,
                           subsequent_indent=recuo, break_long_words=True,
                           break_on_hyphens=False)
    return linhas or [prefixo.rstrip()]


def linha_dupla(rotulo, valor):
    """'Rotulo ........ R$ 10.00' na largura do papel."""
    espaco = max(1, LARGURA_QUEBRA - len(rotulo) - len(valor))
    return rotulo + " " * espaco + valor


# ------------------------ número da noite, tipo e nome ------------------------
def chave_noite(created_at):
    """Data da "noite" do pedido ('2026-12-14'): antes da HORA_VIRADA_NOITE
    ainda é a noite anterior."""
    try:
        t = datetime.fromisoformat(str(created_at))
    except (TypeError, ValueError):
        t = datetime.now()
    if t.hour < HORA_VIRADA_NOITE:
        t -= timedelta(days=1)
    return t.strftime("%Y-%m-%d")


def numero_local(pedido):
    """Conta 1, 2, 3... neste computador (só se o site não mandou o número).
    O mesmo pedido sempre recebe o mesmo número, mesmo reimpresso."""
    pid = str(pedido.get("id"))
    noite = chave_noite(pedido.get("created_at"))
    try:
        with open(ARQUIVO_NUMEROS, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception:
        dados = {}
    if dados.get("noite") != noite or not isinstance(dados.get("ids"), dict):
        dados = {"noite": noite, "ids": {}}
    n = dados["ids"].get(pid)
    if not n:
        n = len(dados["ids"]) + 1
        dados["ids"][pid] = n
        try:
            with open(ARQUIVO_NUMEROS, "w", encoding="utf-8") as f:
                json.dump(dados, f)
        except Exception as erro:
            log(f"Aviso: não consegui salvar {ARQUIVO_NUMEROS} ({erro}).")
    return n


def numero_do_ticket(pedido):
    n = pedido.get("numero_noite")
    if isinstance(n, int) and n > 0:
        return n
    return numero_local(pedido)


def tipo_do_pedido(pedido):
    """'MESA', 'RETIRADA' ou 'ENTREGA' (o site manda pronto em 'tipo_pedido')."""
    tipo = limpar(pedido.get("tipo_pedido")).upper()
    if tipo:
        return tipo
    d = limpar(pega(pedido, "delivery_type", "tipo_entrega")).lower()
    if "mesa" in d:
        return "MESA"
    if any(p in d for p in ("retir", "pickup", "balc", "local")):
        return "RETIRADA"
    return "ENTREGA"


def nome_do_cliente(pedido):
    """Nome sem o 'Mesa · ' que os pedidos de mesa levam na frente."""
    nome = pedido.get("nome_cliente")
    if nome is None:
        nome = pega(pedido, "customer_name", "cliente", "nome") or ""
        nome = re.sub(r"^Mesa(?:\s+[^\s\u00b7]+)?\s*\u00b7\s*", "", str(nome)).strip()
        if re.fullmatch(r"Mesa(?:\s+\S+)?", nome):
            nome = ""
    return limpar(nome)


# ------------------------ formatação do ticket ------------------------
# formatear_ticket devolve uma lista de (estilo, texto):
#   "n" normal | "b" negrito | "g" negrito + altura dobrada
#   "c" centralizado | "cb" centralizado negrito | "titulo" nome da loja
#   "pedido" número grande centralizado | "tipo" faixa MESA/RETIRADA/ENTREGA
#   "obs" observação (destacada)

# Categoria de cada produto do cardápio, para trocar "ESCOLHA n" por
# "PIZZA n" ou "BEBIDA" nas promoções.
_categorias = {}


def categorias_do_cardapio(nomes):
    """{nome: categoria}. Só consulta o site se aparecer um nome desconhecido."""
    if any(n not in _categorias for n in nomes):
        try:
            r = requests.get(f"{SERVER_URL}/api/data", timeout=10)
            r.raise_for_status()
            for i in r.json().get("items", []):
                _categorias[limpar(i.get("name")).upper()] = i.get("category")
        except Exception as erro:
            log(f"Aviso: não consegui ler o cardápio ({erro}).")
    return _categorias


def rotulos_da_promo(pizzas):
    """Rótulo de cada posição e o mapa {número da ESCOLHA: novo rótulo}.
    Rótulos com nome próprio (dado no admin) ficam como estão."""
    rotulos, mapa, n_pizza = [], {}, 0
    for pz in pizzas:
        rotulo = limpar(pz.get("rotulo")).upper()
        m = re.match(r"^ESCOLHA (\d+)\b(.*)$", rotulo)
        if m:
            sabores = [limpar(x).upper() for x in pz.get("sabores") or []]
            cats = categorias_do_cardapio(sabores)
            cat = next((cats[x] for x in sabores if x in cats), None)
            if cat is None and m.group(2).strip():  # tem tamanho: é pizza
                cat = "pizza"
            if cat == "pizza":
                n_pizza += 1
                mapa[m.group(1)] = f"PIZZA {n_pizza}"
                rotulo = mapa[m.group(1)] + m.group(2)
            elif cat == "bebida":
                mapa[m.group(1)] = rotulo = "BEBIDA"
        rotulos.append(rotulo)
    return rotulos, mapa


def linhas_obs(add, prefixo, conteudo):
    """OBS em linhas de largura total, para o fundo preto formar um bloco."""
    for l in envolver(prefixo, conteudo, recuo=""):
        add("obs", l.ljust(LARGURA_QUEBRA))


def escolhas(add, ramo, recuo_ramo, sabores, borda, item, mapa=None):
    """Linhas '└─ SABOR / SABOR', '└─ BORDA: ...' e o bloco 'OBS: ...'."""
    sabores = sabores or []
    if isinstance(sabores, str):
        sabores = [sabores]
    sabores = [x for x in (limpar(v).upper() for v in sabores) if x]
    if sabores:
        juntos = ramo + " / ".join(sabores)
        if len(juntos) <= LARGURA_QUEBRA:
            add("g", juntos)
        else:
            for s in sabores:
                for l in envolver(ramo, s, recuo=recuo_ramo):
                    add("g", l)
    borda = limpar(borda)
    if borda:
        for l in envolver(f"{ramo}BORDA: ", borda.upper(), recuo=recuo_ramo):
            add("g", l)
    if item is not None:
        obs = limpar(pega(item, "obs", "notes", "observacao")).upper()
        if obs:
            if mapa:
                obs = re.sub(r"\bESCOLHA (\d+)\b",
                             lambda m: mapa.get(m.group(1), m.group(0)), obs)
            linhas_obs(add, "OBS: ", obs)


def formatear_ticket(pedido):
    L = []
    add = lambda estilo, txt="": L.append((estilo, txt))
    sep = "-" * LARGURA_QUEBRA
    sep2 = "=" * LARGURA_QUEBRA

    # ---- cabeçalho ----
    numero_ticket = numero_do_ticket(pedido)
    id_sistema = limpar(pedido.get("id", "?"))
    tipo = tipo_do_pedido(pedido)
    entrega = tipo.startswith("ENTREGA")

    add("titulo", NOME_LOJA)
    add("c", "NOVO PEDIDO")
    add("n", sep2)
    add("pedido", f"PEDIDO {numero_ticket}")
    if MOSTRAR_NUMERO_SISTEMA and str(numero_ticket) != id_sistema:
        add("c", f"Sistema: #{id_sistema}")
    add("tipo", tipo)
    hora = hora_legivel(pedido.get("created_at"))
    if hora:
        add("c", f"Hora: {hora}")
    alerta = limpar(pedido.get("alerta_preco"))
    if alerta:
        add("n", sep)
        for l in envolver("!! ", alerta):
            add("b", l)

    # ---- cliente ----
    add("n", sep)
    nome = nome_do_cliente(pedido)
    fone = limpar(pega(pedido, "customer_phone", "phone", "telefone"))

    if nome:
        for l in envolver("Cliente: ", nome):
            add("g", l)
    elif tipo != "MESA":
        add("b", "Cliente: -")
    if fone:
        for l in envolver("Tel: ", fone):
            add("b", l)
    if entrega:
        endereco = limpar(pega(pedido, "address", "endereco"))
        bairro = limpar(pega(pedido, "bairro", "neighborhood"))
        if endereco:
            for l in envolver("End: ", endereco):
                add("b", l)
        if bairro and bairro.lower() not in endereco.lower():
            for l in envolver("Bairro: ", bairro):
                add("b", l)

    # ---- itens ----
    add("n", sep2)
    add("cb", "ITENS DO PEDIDO")
    add("n", sep2)
    ramo = "   \u2514\u2500 " if USAR_ARVORE else "   |- "
    recuo_ramo = " " * 6

    itens = pedido.get("items") or []
    subtotal_calc = 0.0
    for item in itens:
        qty = int(numero(item.get("qty"), 1)) or 1
        nome_item = limpar(item.get("name")).upper() or "ITEM"
        linha_total = numero(item.get("unit_price")) * qty
        subtotal_calc += linha_total

        preco = dinheiro(linha_total)
        cabecalho = f"[{qty}x] {nome_item} - {preco}"
        if len(cabecalho) <= LARGURA_QUEBRA:
            add("b", cabecalho)
        else:  # não cabe numa linha: nome (quebrado) e o preço à direita embaixo
            for l in envolver(f"[{qty}x] ", nome_item, recuo="     "):
                add("b", l)
            add("b", linha_dupla("", preco))

        pizzas = item.get("pizzas") or []
        if pizzas:  # promoção: cada pizza com seu tamanho, sabores e borda
            rotulos, mapa = rotulos_da_promo(pizzas)
            for pz, rotulo in zip(pizzas, rotulos):
                for l in envolver("   ", rotulo):
                    add("b", l)
                escolhas(add, ramo, recuo_ramo, pz.get("sabores"), pz.get("borda"), None)
            escolhas(add, ramo, recuo_ramo, None, None, item, mapa)
        else:
            escolhas(add, ramo, recuo_ramo, item.get("sabores"), item.get("borda"), item)
        add("n", "")

    if not itens:
        add("b", "(pedido sem itens)")

    # ---- observação geral ----
    obs_geral = limpar(pega(pedido, "notes", "obs", "observacao"))
    if obs_geral:
        add("n", sep)
        linhas_obs(add, "OBS DO PEDIDO: ", obs_geral.upper())

    # ---- resumo financeiro ----
    add("n", sep2)
    subtotal = numero(pedido.get("subtotal"), subtotal_calc)
    total = numero(pedido.get("total"), subtotal)
    a_combinar = (entrega and "delivery_fee" in pedido
                  and pedido.get("delivery_fee") is None)
    taxa = numero(pega(pedido, "delivery_fee", "taxa_entrega"), -1)
    if taxa < 0:  # site não mandou a taxa: deduz pela diferença
        taxa = max(0.0, round(total - subtotal, 2)) if entrega else 0.0

    add("n", linha_dupla("Subtotal", dinheiro(subtotal)))
    if entrega:
        add("b" if a_combinar else "n",
            linha_dupla("Taxa de entrega", "A COMBINAR" if a_combinar else dinheiro(taxa)))
    add("g", linha_dupla("TOTAL", dinheiro(total)))
    pagto = limpar(pega(pedido, "payment_method", "pagamento"))
    for l in envolver("Pagamento: ", pagto or "-"):
        add("b", l)

    paga_com = pedido.get("troco_paid_with")
    if paga_com not in (None, ""):
        paga_com = numero(paga_com)
        troco = pedido.get("troco_amount")
        troco = numero(troco) if troco not in (None, "") else round(paga_com - total, 2)
        add("n", linha_dupla("Troco para", dinheiro(paga_com)))
        if troco > 0:
            add("g", linha_dupla("TROCO", dinheiro(troco)))
        else:
            add("b", "SEM TROCO (valor exato)")

    add("n", sep2)
    return L


def ticket_para_texto(linhas):
    """Versão em texto puro (para --preview e para depurar)."""
    saida = []
    for estilo, txt in linhas:
        if estilo == "titulo":
            saida.append(NOME_LOJA.center(LINE_WIDTH))
        elif estilo in ("c", "cb", "pedido"):
            saida.append(txt.center(LINE_WIDTH))
        elif estilo == "tipo":
            saida.append(f"[ {txt} ]".center(LINE_WIDTH, "#" if DESTACAR_TIPO else " "))
        elif estilo == "obs" and DESTACAR_OBS:
            saida.append(f">> {txt.strip()}")
        else:
            saida.append(txt)
    return "\n".join(saida)


def titulo_loja():
    """Nome da loja o maior possível para a largura do papel."""
    palavras = NOME_LOJA.split() or [NOME_LOJA]
    mais_longa = max(len(p) for p in palavras)
    escala = max(1, min(8, TITULO_COLUNAS // mais_longa))
    partes = [FONT_A, ALIGN_CENTER, BOLD_ON, tamanho_letra(escala, escala)]
    for p in palavras:
        partes.append(texto(p) + FEED)
    partes += [DOUBLE_OFF, BOLD_OFF, ALIGN_LEFT, FONT_CORPO]
    return b"".join(partes)


def linha_para_bytes(estilo, txt):
    if estilo == "titulo":
        return titulo_loja()
    b = texto(txt) + FEED
    if estilo == "b":
        return BOLD_ON + b + BOLD_OFF
    if estilo == "g":
        return BOLD_ON + tamanho_letra(1, 2) + b + DOUBLE_OFF + BOLD_OFF
    if estilo == "c":
        return ALIGN_CENTER + b + ALIGN_LEFT
    if estilo == "cb":
        return ALIGN_CENTER + BOLD_ON + b + BOLD_OFF + ALIGN_LEFT
    if estilo == "pedido":   # "PEDIDO 3" bem grande (fonte A)
        return (FONT_A + ALIGN_CENTER + BOLD_ON + tamanho_letra(2, 2) + b + DOUBLE_OFF + BOLD_OFF
                + ALIGN_LEFT + FONT_CORPO)
    if estilo == "tipo":     # faixa MESA / RETIRADA / ENTREGA
        faixa = texto(f" {txt} ") + FEED
        corpo = BOLD_ON + tamanho_letra(2, 2) + faixa + DOUBLE_OFF + BOLD_OFF
        if DESTACAR_TIPO:
            corpo = INVERT_ON + corpo + INVERT_OFF
        return FONT_A + ALIGN_CENTER + corpo + ALIGN_LEFT + FONT_CORPO
    if estilo == "obs":
        # entrelinha igual à altura da letra (3x): sem riscos brancos no bloco
        altura = 3 * (17 if FONTE_CORPO == "B" else 24)
        corpo = (ESC + b"3" + bytes([altura]) + BOLD_ON + tamanho_letra(1, 3) + b
                 + DOUBLE_OFF + BOLD_OFF + ESC + b"2")
        return (INVERT_ON + corpo + INVERT_OFF) if DESTACAR_OBS else corpo
    return b


def montar_ticket(pedido):
    """Bytes ESC/POS completos do ticket."""
    partes = [INIT, FONT_CORPO, ALIGN_LEFT]
    if CODEPAGE_ESCPOS is not None:
        partes.append(ESC + b"t" + bytes([CODEPAGE_ESCPOS]))
    for estilo, txt in formatear_ticket(pedido):
        partes.append(linha_para_bytes(estilo, txt))
    partes.append(FEED * 4)
    partes.append(CUT)
    return b"".join(partes)


def montar_ticket_seguro(pedido):
    """Se algum dado estranho quebrar o formato bonito, imprime um ticket
    simples em vez de perder o pedido."""
    try:
        return montar_ticket(pedido)
    except Exception as erro:
        log(f"Falha ao formatar o pedido #{pedido.get('id')} ({erro}). "
            "Usando ticket simples.")
        try:
            cab = "PEDIDO %s - %s (sistema #%s)" % (numero_do_ticket(pedido), tipo_do_pedido(pedido),
                                                   limpar(pedido.get("id")))
        except Exception:
            cab = "PEDIDO #%s (FORMATO SIMPLES)" % limpar(pedido.get("id"))
        simples = [INIT, texto(limpar(cab)) + FEED]
        try:
            simples.append(texto(limpar("Cliente: %s" % pedido.get("customer_name", ""))) + FEED)
        except Exception:
            pass
        for item in pedido.get("items") or []:
            try:
                simples.append(texto(limpar(f"{item.get('qty', '?')}x {item.get('name', '')} "
                                            f"{item.get('sabores', '')}")) + FEED)
                if item.get("obs"):
                    simples.append(texto(limpar(f"   OBS: {item.get('obs')}")) + FEED)
            except Exception:
                pass
        simples.append(texto(limpar(f"Total: {pedido.get('total', '?')}")) + FEED)
        simples.append(FEED * 4 + CUT)
        return b"".join(simples)


# ------------------------ impressora (Windows) ------------------------
# Bits de PRINTER_INFO_2.Status que indicam problema.
_STATUS_PROBLEMA = [
    (0x00000001, "impressora PAUSADA"),
    (0x00000002, "erro na impressora"),
    (0x00000008, "papel ATOLADO"),
    (0x00000010, "SEM PAPEL"),
    (0x00000040, "problema com o papel"),
    (0x00000080, "impressora OFFLINE (desligada ou cabo USB solto)"),
    (0x00001000, "impressora indisponível"),
    (0x00100000, "impressora pede intervenção (tampa/papel)"),
    (0x00400000, "TAMPA ABERTA"),
]
_ATTR_TRABALHAR_OFFLINE = 0x00000400

_ERROS_WIN = {
    1801: "Nome da impressora inválido. Confira PRINTER_NAME (rode listar_impressoras.py).",
    5: "Acesso negado à impressora.",
    2: "Impressora não encontrada (desconectada?).",
    1722: "Serviço de impressão do Windows indisponível.",
    1796: "Spooler de impressão parado.",
}


def _exigir_win32():
    if win32print is None:
        raise ErroImpressora("Biblioteca pywin32 não instalada (pip install pywin32).")


def verificar_impressora(printer_name):
    """Levanta ErroImpressora se a impressora claramente não pode imprimir.
    Obs.: nem todo driver USB informa 'sem papel'; por isso, além disto,
    qualquer erro na hora de escrever também é tratado."""
    _exigir_win32()
    try:
        handle = win32print.OpenPrinter(printer_name)
    except Exception as erro:
        codigo = getattr(erro, "winerror", None) or (erro.args[0] if erro.args else None)
        raise ErroImpressora(_ERROS_WIN.get(codigo, f"Não abriu a impressora: {erro}"))
    try:
        info = win32print.GetPrinter(handle, 2)
        status = info.get("Status", 0)
        problemas = [msg for bit, msg in _STATUS_PROBLEMA if status & bit]
        if info.get("Attributes", 0) & _ATTR_TRABALHAR_OFFLINE:
            problemas.append("Windows em modo 'Usar impressora offline'")
        if problemas:
            raise ErroImpressora("; ".join(problemas))
    except ErroImpressora:
        raise
    except Exception:
        pass  # não conseguiu ler o status: tenta imprimir mesmo assim
    finally:
        win32print.ClosePrinter(handle)


def imprimir_raw(printer_name, dados):
    """Envia bytes ESC/POS à fila RAW. Só retorna se o Windows aceitou o job."""
    _exigir_win32()
    verificar_impressora(printer_name)
    try:
        handle = win32print.OpenPrinter(printer_name)
    except Exception as erro:
        codigo = getattr(erro, "winerror", None) or (erro.args[0] if erro.args else None)
        raise ErroImpressora(_ERROS_WIN.get(codigo, f"Não abriu a impressora: {erro}"))
    try:
        win32print.StartDocPrinter(handle, 1, ("Pedido Rei Pizzaria", None, "RAW"))
        try:
            win32print.StartPagePrinter(handle)
            escritos = win32print.WritePrinter(handle, dados)
            win32print.EndPagePrinter(handle)
            if escritos is not None and escritos < len(dados):
                raise ErroImpressora("A impressora recebeu só parte do ticket.")
        finally:
            win32print.EndDocPrinter(handle)
    except ErroImpressora:
        raise
    except Exception as erro:
        codigo = getattr(erro, "winerror", None) or (erro.args[0] if erro.args else None)
        raise ErroImpressora(_ERROS_WIN.get(codigo, f"Erro ao imprimir: {erro}"))
    finally:
        win32print.ClosePrinter(handle)


# ------------------------ controle local de impressos ------------------------
def carregar_impressos():
    try:
        with open(ARQUIVO_IMPRESSOS, "r", encoding="utf-8") as f:
            return set(str(x) for x in json.load(f))
    except Exception:
        return set()


def salvar_impressos(ids):
    try:
        recentes = list(ids)[-500:]
        with open(ARQUIVO_IMPRESSOS, "w", encoding="utf-8") as f:
            json.dump(recentes, f)
    except Exception as erro:
        log(f"Aviso: não consegui salvar {ARQUIVO_IMPRESSOS} ({erro}).")


# ------------------------ comunicação com o site ------------------------
def _headers():
    return {"X-Print-Token": PRINT_TOKEN}


def buscar_pedidos_pendentes():
    url = f"{SERVER_URL}/api/pedidos/pendentes"
    resposta = requests.get(url, headers=_headers(), timeout=15)
    if resposta.status_code == 401:
        raise PermissionError("Token incorreto. Confira PRINT_TOKEN com o painel do admin.")
    resposta.raise_for_status()
    return resposta.json().get("orders", [])


def avisar_impresso(pedido_id, tentativas=3):
    """Avisa o site. Devolve True se conseguiu."""
    url = f"{SERVER_URL}/api/pedidos/{pedido_id}/impresso"
    for n in range(1, tentativas + 1):
        try:
            r = requests.post(url, headers=_headers(), timeout=15)
            if r.status_code == 404:  # o site já tinha marcado como impresso
                return True
            r.raise_for_status()
            return True
        except requests.exceptions.RequestException as erro:
            log(f"Não consegui avisar o site sobre o pedido #{pedido_id} "
                f"(tentativa {n}/{tentativas}): {erro}")
            time.sleep(2)
    return False


# ------------------------ ciclo principal ------------------------
def processar_pedidos(pedidos, impressos):
    """Imprime cada pedido pendente. Levanta ErroImpressora se a impressora
    falhar (o pedido continua pendente para a próxima rodada)."""
    for pedido in pedidos:
        pid = str(pedido.get("id"))
        if pid not in impressos:
            log(f"Imprimindo pedido #{pid}...")
            imprimir_raw(PRINTER_NAME, montar_ticket_seguro(pedido))
            impressos.add(pid)
            salvar_impressos(impressos)
            log(f"Pedido #{pid} impresso.")
        # Já saiu no papel (agora ou antes): só falta avisar o site.
        if avisar_impresso(pid):
            # O site já sabe: esquece o pedido aqui, senão uma REIMPRESSÃO
            # (botão da cozinha) seria ignorada por já estar na lista.
            impressos.discard(pid)
            salvar_impressos(impressos)
            log(f"Pedido #{pid} marcado como impresso no site.")
        else:
            log(f"Pedido #{pid} ficou pendente no site; vou avisar de novo na próxima rodada "
                "(não será impresso duas vezes).")


def main():
    if win32print is None:
        print("Falta instalar a biblioteca 'pywin32'. Rode: pip install pywin32")
        sys.exit(1)
    if PRINT_TOKEN == "COLE_AQUI_O_TOKEN":
        print("Configure o PRINT_TOKEN (no arquivo ou como variável de ambiente).")
        sys.exit(1)

    log("Agente de impressão da Rei Pizzaria iniciado.")
    log(f"Servidor: {SERVER_URL} | Impressora: {PRINTER_NAME}")
    log("Deixe esta janela aberta. Ctrl+C para parar.")

    impressos = carregar_impressos()
    ultimo_erro = None

    while True:
        espera = POLL_SECONDS
        try:
            processar_pedidos(buscar_pedidos_pendentes(), impressos)
            ultimo_erro = None
        except ErroImpressora as erro:
            espera = PAUSA_ERRO_IMPRESSORA
            if str(erro) != ultimo_erro:  # não repete a mesma mensagem sem parar
                log(f"IMPRESSORA COM PROBLEMA: {erro}")
                log(f"Os pedidos ficam na fila; nova tentativa em {espera}s.")
                ultimo_erro = str(erro)
        except PermissionError as erro:
            if str(erro) != ultimo_erro:
                log(str(erro))
                ultimo_erro = str(erro)
        except requests.exceptions.RequestException as erro:
            if str(erro) != ultimo_erro:
                log(f"Sem conexão com o servidor ({erro}). Tentando de novo em breve.")
                ultimo_erro = str(erro)
        except KeyboardInterrupt:
            raise
        except Exception as erro:  # qualquer coisa inesperada: nunca fechar
            log(f"Erro inesperado: {type(erro).__name__}: {erro}")
            espera = PAUSA_ERRO_IMPRESSORA

        try:
            time.sleep(espera)
        except KeyboardInterrupt:
            break
    log("Agente encerrado.")


# ------------------------ pedido de exemplo (teste) ------------------------
PEDIDO_EXEMPLO = {
    "id": 1550,
    "numero_noite": 3,
    "tipo_pedido": "ENTREGA",
    "created_at": "2026-09-30T19:42:10",
    "customer_name": "Joao da Silva",
    "customer_phone": "(21) 99999-9999",
    "delivery_type": "Entrega",
    "address": "Rua das Flores, 45 - apto 2",
    "bairro": "Ramos",
    "payment_method": "Dinheiro",
    "subtotal": 105.0,
    "delivery_fee": 7.0,
    "total": 112.0,
    "troco_paid_with": 150,
    "troco_amount": 38,
    "items": [
        {"qty": 1, "name": "Pizza Meia / Meia", "unit_price": 55.0,
         "sabores": ["Mussarela", "Calabresa"]},
        {"qty": 1, "name": "Pizza Grande", "unit_price": 50.0,
         "sabores": ["Portuguesa"], "obs": "Sem cebola"},
        {"qty": 1, "name": "Promo 2 pizzas", "unit_price": 0.0, "pizzas": [
            {"rotulo": "PIZZA 1 (GRANDE)", "sabores": ["CALABRESA"], "borda": "CHEDDAR"},
            {"rotulo": "PIZZA 2 (BROTO)", "sabores": ["MUSSARELA", "FRANGO"], "borda": ""}],
         "obs": "Pizza 1: sem cebola | As duas: bem assada"},
    ],
}

PEDIDO_MESA = {
    "id": 1551,
    "numero_noite": 4,
    "created_at": "2026-09-30T20:05:00",
    "customer_name": "Mesa \u00b7 Bia",
    "delivery_type": "Mesa",
    "payment_method": "Pagar no final",
    "total": 55.0,
    "notes": "cortar em 8 pedacos",
    "items": [
        {"qty": 1, "name": "Promoção de 2 pizzas", "unit_price": 55.0, "pizzas": [
            {"rotulo": "PIZZA 1", "sabores": ["CALABRESA"], "borda": ""},
            {"rotulo": "PIZZA 2", "sabores": ["MARGUERITA"], "borda": "CATUPIRY"}],
         "obs": "Pizza 1: sem cebola"},
    ],
}

PEDIDO_RETIRADA = {
    "id": 1552,
    "created_at": "2026-09-30T20:10:00",
    "customer_name": "Joao",
    "delivery_type": "Retirada no local",
    "payment_method": "Pix",
    "total": 12.0,
    "items": [{"qty": 2, "name": "Guarana Antarctica", "unit_price": 6.0, "obs": "bem gelado"}],
}


if __name__ == "__main__":
    if "--preview" in sys.argv:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        for exemplo in (PEDIDO_EXEMPLO, PEDIDO_MESA, PEDIDO_RETIRADA):
            print(ticket_para_texto(formatear_ticket(exemplo)))
            print()
    elif "--teste" in sys.argv:
        try:
            imprimir_raw(PRINTER_NAME, montar_ticket(PEDIDO_EXEMPLO))
            print("Ticket de teste enviado.")
        except ErroImpressora as erro:
            print(f"Impressora com problema: {erro}")
    else:
        try:
            main()
        except KeyboardInterrupt:
            print("\nAgente encerrado.")
