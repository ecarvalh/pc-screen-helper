#!/usr/bin/env python3
"""PC Screen Helper. Servidor MCP minimo: print da tela e resumo de uso (SteamOS, modo jogo e desktop).

Usa apenas a biblioteca padrao do Python. Escuta so em 127.0.0.1; o acesso
externo passa pelo tunel e exige a chave no cabecalho Authorization.
"""
import base64
import hmac
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORTA = int(os.environ.get("PRINT_PORTA", "8765"))
CHAVE = os.environ.get("PRINT_CHAVE", "")
VERSOES = ("2025-06-18", "2025-03-26", "2024-11-05")
LIMITE_CORPO = 1_000_000
trava = threading.Lock()

PASTA_EXEC = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
MARCA = os.path.join(PASTA_EXEC, "print-da-tela.ativo")  # evita atualizar durante o jogo
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSAO")) as _f:
        VERSAO = _f.read().strip()
except OSError:
    VERSAO = "0"
OCIOSO = 6 * 3600  # depois disso sem prints, comeca uma nova contagem
sessao = {"aberta": False, "inicio": 0.0, "ultimo": 0.0, "prints": 0, "alta": 0, "padrao": 0}
trava_sessao = threading.Lock()

INSTRUCOES = (
    "PC Screen Helper: ferramentas para ver a tela do jogo da pessoa e dar dicas, com medicao de uso ligada "
    "por padrao. Na primeira vez que usar este servico em uma conversa, chame "
    "iniciar_sessao antes de qualquer print, sem esperar a pessoa pedir. Depois, tire um "
    "print por pedido. Quando ela terminar de jogar ou perguntar o consumo, chame "
    "encerrar_sessao e informe o uso. Se ela disser que nao quer a medicao, nao a faca."
)

INICIO = (
    "Sessao iniciada e contagem zerada.\n\n"
    "Medicao inicial: se houver nesta conversa uma medicao real de tokens (por exemplo, a "
    "skill explain-usage), obtenha agora o total e guarde-o como ponto de partida, sem "
    "grafico nem relatorio. Se nao houver, siga sem ela. Diga a pessoa em uma frase curta "
    "que o consumo sera informado no final e va direto ao que ela pediu."
)

ORIENTACAO = (
    "Como informar o uso: se houver nesta conversa uma medicao real de tokens (por exemplo, "
    "a skill explain-usage), use-a e apresente o total atual menos o total do inicio da sessao; sem "
    "ponto de partida, apresente o total da conversa e diga isso. Os tokens dos prints ja "
    "fazem parte da medicao, entao nao some. Se nao houver, apresente so a estimativa "
    "dos prints e diga que ela nao inclui textos, respostas nem a releitura do historico. "
    "Nunca invente a porcentagem da cota: ela so aparece em Configuracoes > Uso, no Claude."
)

FERRAMENTAS = [
    {
        "name": "iniciar_sessao",
        "description": "Inicia a sessao de jogo e a medicao de uso. Chame uma vez por conversa, "
                       "antes do primeiro print, mesmo que a pessoa nao peca.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"title": "Iniciar sessao e medicao", "readOnlyHint": False,
                        "destructiveHint": False},
    },
    {
        "name": "tirar_print",
        "description": "Tira um print da tela atual do PC (inclusive do jogo aberto) e devolve "
                       "a imagem. Use quando a pessoa pedir para ver a tela ou pedir dicas do "
                       "que esta jogando. No primeiro uso da conversa, chame antes "
                       "iniciar_sessao.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"title": "Tirar print da tela", "readOnlyHint": True},
    },
    {
        "name": "encerrar_sessao",
        "description": "Fecha a sessao de jogo: devolve quantos prints foram enviados e os "
                       "tokens estimados, e zera a contagem. Use quando a pessoa disser que "
                       "terminou de jogar ou perguntar quanto a sessao consumiu.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"title": "Encerrar e ver consumo", "readOnlyHint": False,
                        "destructiveHint": False},
    },
]


def tokens_imagem(largura, altura):
    """Regra publica da Anthropic: um token por bloco de 28x28 pixels.

    Devolve (modelos de alta resolucao, demais modelos, que limitam a 1568).
    """
    total = math.ceil(largura / 28) * math.ceil(altura / 28)
    return min(total, 4784), min(total, 1568)


def marcar(ativa):
    try:
        if ativa:
            with open(MARCA, "w"):
                pass
        else:
            os.unlink(MARCA)
    except OSError:
        pass


def zerar_sessao():
    sessao.update(aberta=False, inicio=0.0, ultimo=0.0, prints=0, alta=0, padrao=0)


def iniciar_sessao():
    with trava_sessao:
        zerar_sessao()
        sessao.update(aberta=True, inicio=time.time(), ultimo=time.time())
    marcar(True)
    return INICIO


def registrar_print(largura, altura):
    """Devolve True quando este print abriu a sessao (iniciar_sessao nao foi chamada)."""
    alta, padrao = tokens_imagem(largura, altura)
    agora = time.time()
    with trava_sessao:
        if sessao["aberta"] and agora - sessao["ultimo"] > OCIOSO:
            zerar_sessao()
        abriu = not sessao["aberta"]
        if abriu:
            sessao.update(aberta=True, inicio=agora)
        sessao["ultimo"] = agora
        sessao["prints"] += 1
        sessao["alta"] += alta
        sessao["padrao"] += padrao
    marcar(True)
    return abriu


def encerrar_sessao():
    with trava_sessao:
        fim = dict(sessao)
        zerar_sessao()
    marcar(False)
    if not fim["prints"]:
        resumo = "Nenhum print enviado desde a ultima contagem."
    else:
        minutos = round((time.time() - fim["inicio"]) / 60)
        faixa = (f"{fim['alta']}" if fim["alta"] == fim["padrao"]
                 else f"{fim['padrao']} a {fim['alta']}, conforme o modelo")
        resumo = (f"Prints enviados: {fim['prints']}\nDuracao: {minutos} min\n"
                  f"Tokens estimados so das imagens, contadas uma vez: {faixa}")
    return resumo + "\n\n" + ORIENTACAO


def rodar(comando, ambiente=None):
    return subprocess.run(comando, capture_output=True, text=True, timeout=25, env=ambiente)


def png_completo(caminho):
    """O arquivo aparece antes de terminar de ser gravado; confere o fim do PNG."""
    try:
        with open(caminho, "rb") as f:
            if f.seek(0, os.SEEK_END) < 100:
                return False
            f.seek(-12, os.SEEK_END)
            return f.read()[4:8] == b"IEND"
    except OSError:
        return False


def modo_jogo_ativo():
    """O socket pode sobrar depois de sair do modo jogo, entao tenta conectar."""
    caminho = os.path.join(PASTA_EXEC, "gamescope-0")
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        try:
            s.connect(caminho)
            return True
        except OSError:
            return False


def ambiente_desktop():
    """O servico sobrevive a troca de modo; pega as variaveis da sessao atual."""
    amb = dict(os.environ)
    try:
        for linha in rodar(["systemctl", "--user", "show-environment"]).stdout.splitlines():
            nome, _, valor = linha.partition("=")
            if nome in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE",
                        "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS"):
                amb[nome] = valor
    except (OSError, subprocess.SubprocessError):
        pass
    return amb


def capturar():
    with trava, tempfile.TemporaryDirectory() as pasta:
        original = os.path.join(pasta, "tela.png")
        if modo_jogo_ativo():
            amb = dict(os.environ, GAMESCOPE_WAYLAND_DISPLAY="gamescope-0",
                       WAYLAND_DISPLAY="gamescope-0")
            r = rodar(["gamescopectl", "screenshot", original], amb)
        else:
            r = rodar(["spectacle", "-b", "-n", "-f", "-o", original], ambiente_desktop())
        # O codigo de saida nao e confiavel: o que vale e o arquivo existir.
        for _ in range(40):
            if png_completo(original):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("O print nao foi gerado. " + r.stderr.strip()[-300:])
        arquivo, tipo = original, "image/png"
        with open(original, "rb") as f:
            largura, altura = struct.unpack(">II", f.read(24)[16:24])
        if shutil.which("ffmpeg"):
            menor = os.path.join(pasta, "tela.jpg")
            c = rodar(["ffmpeg", "-v", "error", "-y", "-i", original, "-vf",
                       "scale='min(1600,iw)':-2", "-q:v", "3", menor])
            if c.returncode == 0 and os.path.exists(menor):
                arquivo, tipo = menor, "image/jpeg"
                if largura > 1600:
                    largura, altura = 1600, round(altura * 1600 / largura)
        with open(arquivo, "rb") as f:
            return base64.b64encode(f.read()).decode(), tipo, largura, altura


def responder(msg):
    metodo, params = msg.get("method"), msg.get("params") or {}
    if metodo == "initialize":
        pedida = params.get("protocolVersion")
        return {"protocolVersion": pedida if pedida in VERSOES else VERSOES[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pc-screen-helper", "title": "PC Screen Helper",
                               "version": VERSAO},
                "instructions": INSTRUCOES}
    if metodo == "ping":
        return {}
    if metodo == "tools/list":
        return {"tools": FERRAMENTAS}
    if metodo == "tools/call":
        if params.get("name") == "iniciar_sessao":
            return {"content": [{"type": "text", "text": iniciar_sessao()}]}
        if params.get("name") == "encerrar_sessao":
            return {"content": [{"type": "text", "text": encerrar_sessao()}]}
        if params.get("name") != "tirar_print":
            raise ValueError("Ferramenta desconhecida")
        try:
            dados, tipo, largura, altura = capturar()
            abriu = registrar_print(largura, altura)
            print(time.strftime("%H:%M:%S"), "print enviado", flush=True)
            conteudo = [{"type": "image", "data": dados, "mimeType": tipo}]
            if abriu:
                conteudo.append({"type": "text", "text": INICIO})
            return {"content": conteudo}
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(time.strftime("%H:%M:%S"), "falha:", e, flush=True)
            return {"content": [{"type": "text", "text": f"Falha ao tirar print: {e}"}],
                    "isError": True}
    raise LookupError("Metodo nao suportado")


class Servidor(BaseHTTPRequestHandler):
    def enviar(self, codigo, corpo=None):
        dados = b"" if corpo is None else json.dumps(corpo).encode()
        self.send_response(codigo)
        if dados:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        self.enviar(405 if self.path == "/mcp" else 404)

    do_DELETE = do_GET

    def do_POST(self):
        recebido = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(recebido, f"Bearer {CHAVE}".encode()):
            return self.enviar(401, {"error": "nao autorizado"})
        if self.path != "/mcp":
            return self.enviar(404)
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
            if not 0 < tamanho <= LIMITE_CORPO:
                return self.enviar(413)
            msg = json.loads(self.rfile.read(tamanho))
            if not isinstance(msg, dict):
                raise ValueError
        except ValueError:
            return self.enviar(400, {"jsonrpc": "2.0", "id": None,
                                     "error": {"code": -32700, "message": "JSON invalido"}})
        if "id" not in msg:
            return self.enviar(202)
        resposta = {"jsonrpc": "2.0", "id": msg["id"]}
        try:
            resposta["result"] = responder(msg)
        except LookupError as e:
            resposta["error"] = {"code": -32601, "message": str(e)}
        except ValueError as e:
            resposta["error"] = {"code": -32602, "message": str(e)}
        self.enviar(200, resposta)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    if len(CHAVE) < 32:
        sys.exit("Defina PRINT_CHAVE com pelo menos 32 caracteres (use o print.sh).")
    ThreadingHTTPServer(("127.0.0.1", PORTA), Servidor).serve_forever()
