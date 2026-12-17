"""Comandos do PC Screen Helper no Windows."""
import ctypes
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import winreg
import zipfile

PASTA = os.path.dirname(os.path.abspath(__file__))
PACOTE = "pc-screen-helper-windows.zip"
INTERNO = "pc-screen-helper-windows/"
OBRIGATORIOS = {"servidor_print.py", "plataforma_windows.py", "gerenciar.py", "VERSAO"}
NOME_VALIDO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,60}\.(py|ps1|cmd|md)|VERSAO")
REPO_VALIDO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
CHAVE_INICIO = r"Software\Microsoft\Windows\CurrentVersion\Run"
PORTA = 8765
SAIDA_LOG = os.path.join(PASTA, "atualizacao.log")


class Falha(Exception):
    pass


def arq(nome):
    return os.path.join(PASTA, nome)


def ler(nome, padrao=""):
    try:
        with open(arq(nome), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return padrao


def gravar(nome, texto):
    with open(arq(nome), "w", encoding="utf-8") as f:
        f.write(texto)


# ---------------------------------------------------------------- servidor

def comando_servidor():
    return [arq(r"python\pythonw.exe"), arq("servidor_print.py")]


def pid_do_servidor():
    """O pid so vale se ainda for o nosso pythonw; o Windows reaproveita numeros."""
    texto = ler("servidor.pid")
    if not texto.isdigit():
        return None
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, int(texto))
    if not h:
        return None
    h = ctypes.c_void_p(h)
    try:
        nome, n = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
        codigo = ctypes.c_uint32()
        k.GetExitCodeProcess(h, ctypes.byref(codigo))
        if codigo.value != 259 or not k.QueryFullProcessImageNameW(h, 0, nome, ctypes.byref(n)):
            return None
        return int(texto) if os.path.normcase(nome.value) == os.path.normcase(comando_servidor()[0]) else None
    finally:
        k.CloseHandle(h)


def parar():
    pid = pid_do_servidor()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(50):
            if not pid_do_servidor():
                break
            time.sleep(0.1)
    if os.path.exists(arq("servidor.pid")):
        os.unlink(arq("servidor.pid"))


def iniciar():
    if not pid_do_servidor():
        subprocess.Popen(comando_servidor(), creationflags=0x8 | 0x200, close_fds=True, cwd=PASTA)


def versao_no_ar():
    corpo = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode()
    pedido = urllib.request.Request(f"http://127.0.0.1:{PORTA}/mcp", corpo,
                                    {"Authorization": "Bearer " + ler("chave.env").partition("=")[2]})
    try:
        abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        with abrir(pedido, timeout=3) as r:
            return json.load(r)["result"]["serverInfo"]["version"]
    except (OSError, ValueError, KeyError):
        return None


def esperar_versao(versao):
    for _ in range(20):
        if versao_no_ar() == versao:
            return True
        time.sleep(0.5)
    return False


def inicio_automatico(ligar):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, CHAVE_INICIO) as chave:
        if ligar:
            winreg.SetValueEx(chave, "PC Screen Helper", 0, winreg.REG_SZ,
                              subprocess.list2cmdline(comando_servidor()))
        else:
            try:
                winreg.DeleteValue(chave, "PC Screen Helper")
            except FileNotFoundError:
                pass


# --------------------------------------------------------------- Tailscale

def tailscale():
    return shutil.which("tailscale") or next(
        (p for p in (os.path.expandvars(r"%ProgramFiles%\Tailscale\tailscale.exe"),)
         if os.path.exists(p)), None)


def ts_json(*args):
    r = subprocess.run([tailscale(), *args, "--json"], capture_output=True, text=True,
                       encoding="utf-8", timeout=30)
    try:
        return json.loads(r.stdout or "{}") or {}
    except ValueError:
        return {}


def destinos_publicados(config):
    """Tudo o que o Tailscale ja publica neste PC."""
    destinos = [h.get("Proxy") or h.get("Path") or "texto" for web in (config.get("Web") or {}).values()
                for h in (web.get("Handlers") or {}).values()]
    destinos += [t["TCPForward"] for t in (config.get("TCP") or {}).values() if t.get("TCPForward")]
    return destinos


def conectar():
    if not tailscale():
        raise Falha("O Tailscale nao esta instalado. Baixe em https://tailscale.com/download e rode "
                    "a instalacao de novo.")
    if ts_json("status").get("BackendState") != "Running":
        print("Entre na sua conta Tailscale na pagina que vai abrir.")
        subprocess.run([tailscale(), "up"], check=True)
    outros = [d for d in destinos_publicados(ts_json("serve", "status"))
              if d != f"http://127.0.0.1:{PORTA}"]
    if outros:
        raise Falha("Este PC ja publica outro servico pelo Tailscale: " + ", ".join(outros) + ". "
                    "Parei para nao deixa-lo aberto na internet.")
    print("Se aparecer um link, abra para autorizar o Funnel (endereco publico).")
    subprocess.run([tailscale(), "funnel", "--bg", str(PORTA)], check=True)


def dados():
    nome = ts_json("status").get("Self", {}).get("DNSName", "").rstrip(".") if tailscale() else ""
    print("\nNome do conector: PC Screen Helper")
    print("URL do conector:  " + (f"https://{nome}/mcp" if nome else "conecte o Tailscale primeiro"))
    print("Cabecalho:        Authorization")
    print("Valor:            Bearer " + ler("chave.env").partition("=")[2] + "\n")


# ------------------------------------------------------------- atualizacao

def baixar(url, limite):
    if not url.startswith("https://"):
        raise Falha("Endereco de atualizacao invalido.")
    with urllib.request.urlopen(url, timeout=60) as r:
        dados_ = r.read(limite + 1)
    if len(dados_) > limite:
        raise Falha("Arquivo de atualizacao grande demais.")
    return dados_


def numero(versao):
    return tuple(int(x) for x in versao.split("."))


def abrir_pacote(conteudo, versao):
    """{nome: bytes}; recusa caminhos, nomes estranhos e codigo com erro de sintaxe."""
    arquivos = {}
    with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
        for info in z.infolist():
            nome = info.filename.removeprefix(INTERNO)
            if info.is_dir() or nome == "repo.txt":
                continue  # o repositorio escolhido pela pessoa nunca muda sozinho
            if not NOME_VALIDO.fullmatch(nome) or info.file_size > 2_000_000:
                raise Falha("Pacote com arquivo inesperado: " + info.filename)
            arquivos[nome] = z.read(info)
    if not OBRIGATORIOS <= arquivos.keys():
        raise Falha("Pacote incompleto.")
    if arquivos["VERSAO"].decode().strip() != versao:
        raise Falha("Pacote nao confere com a versao.")
    for nome, texto in arquivos.items():
        if nome.endswith(".py"):
            compile(texto, nome, "exec")
    return arquivos


def trocar(arquivos):
    for nome, conteudo in arquivos.items():
        with open(arq(nome + ".novo"), "wb") as f:
            f.write(conteudo)
        os.replace(arq(nome + ".novo"), arq(nome))


def atualizar():
    repo = ler("repo.txt")
    if not REPO_VALIDO.fullmatch(repo):
        raise Falha("Nenhum repositorio de atualizacao definido.")
    base = f"https://github.com/{repo}/releases/latest/download/"
    atual, nova = ler("VERSAO"), baixar(base + "VERSAO", 100).decode("ascii", "replace").strip()
    if not re.fullmatch(r"\d+(\.\d+){1,2}", nova):
        raise Falha("Versao publicada invalida.")
    if numero(nova) <= numero(atual):
        print(f"Voce ja esta na versao mais recente ({atual}).")
        return
    print(f"Atualizando de {atual} para {nova}...")
    novos = abrir_pacote(baixar(base + PACOTE, 20_000_000), nova)
    antigos = {}
    for nome in novos:
        if os.path.exists(arq(nome)):
            with open(arq(nome), "rb") as f:
                antigos[nome] = f.read()
    parar()
    trocar(novos)
    iniciar()
    if esperar_versao(nova):
        print(f"Atualizado para {nova}.")
        return
    parar()
    trocar(antigos)
    for nome in novos.keys() - antigos.keys():
        os.unlink(arq(nome))
    iniciar()
    esperar_versao(atual)
    raise Falha(f"A versao {nova} falhou; voltei para {atual}.")


# ---------------------------------------------------------------- comandos

def configurar():
    if not ler("chave.env"):
        gravar("chave.env", "PRINT_CHAVE=" + secrets.token_hex(32))
    inicio_automatico(True)
    iniciar()
    if not esperar_versao(ler("VERSAO")):
        raise Falha("O servico nao iniciou. Veja " + arq("servidor.log"))
    print("Servico no ar.")


def remover():
    if os.path.basename(PASTA) != "PCScreenHelper":
        raise Falha("Pasta de instalacao inesperada; nada foi apagado.")
    parar()
    inicio_automatico(False)
    if tailscale() and f"http://127.0.0.1:{PORTA}" in destinos_publicados(ts_json("serve", "status")):
        subprocess.run([tailscale(), "funnel", "--https=443", "off"])
    subprocess.Popen(f'cmd /d /c "ping -n 4 127.0.0.1 >nul & rmdir /s /q "{PASTA}""',
                     creationflags=0x08000000, cwd=tempfile.gettempdir())
    print("Removido. O Tailscale continua instalado; se nao usar, remova em Configuracoes do Windows.")


def status():
    print("Versao instalada:", ler("VERSAO"))
    print("Servico:", "funcionando" if versao_no_ar() else "parado")
    print("Atualizacao automatica:", "desligada" if os.path.exists(arq("autoupdate.desligado")) else "ligada")
    for nome in ("servidor.log", "atualizacao.log"):
        if ler(nome):
            print(f"\n{nome}:\n" + "\n".join(ler(nome).splitlines()[-15:]))


def principal(args):
    comando, extra = (args + ["", ""])[:2]
    if comando == "atualizar-auto":
        sys.stdout = sys.stderr = open(SAIDA_LOG, "w", buffering=1, encoding="utf-8")
        print(time.strftime("%Y-%m-%d %H:%M"))
        atualizar()
    elif comando == "autoupdate" and extra in ("ligar", "desligar"):
        if extra == "desligar":
            gravar("autoupdate.desligado", "")
        elif os.path.exists(arq("autoupdate.desligado")):
            os.unlink(arq("autoupdate.desligado"))
        print("Atualizacao automatica", "ligada." if extra == "ligar" else "desligada.")
    elif comando == "ligar":
        inicio_automatico(True)
        iniciar()
        print("Ligado." if esperar_versao(ler("VERSAO")) else "Nao iniciou. Rode: status")
    elif comando == "desligar":
        inicio_automatico(False)
        parar()
        print("Desligado.")
    elif comando in ("atualizar", "configurar", "conectar", "dados", "status", "remover", "parar"):
        {"atualizar": atualizar, "configurar": configurar, "conectar": conectar, "dados": dados,
         "status": status, "remover": remover, "parar": parar}[comando]()
    else:
        raise Falha("Uso: pc-screen-helper atualizar | dados | status | ligar | desligar | "
                    "autoupdate ligar/desligar | remover")


if __name__ == "__main__":
    try:
        principal(sys.argv[1:])
    except (Falha, OSError, ValueError, SyntaxError, zipfile.BadZipFile,
            subprocess.SubprocessError) as erro:
        print("Erro:", erro)
        sys.exit(1)
