#!/usr/bin/env python3
"""PC Screen Helper. Servidor MCP minimo: print da tela, desempenho e resumo de uso (SteamOS, Windows e Mac).

Usa apenas a biblioteca padrao do Python. Escuta so em 127.0.0.1; o acesso
externo passa pelo tunel e exige a chave no cabecalho Authorization.
"""
import base64
import glob
import hmac
import json
import math
import mmap
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORTA = int(os.environ.get("PRINT_PORTA", "8765"))
CHAVE = os.environ.get("PRINT_CHAVE", "")
VERSOES = ("2025-06-18", "2025-03-26", "2024-11-05")
LIMITE_CORPO = 1_000_000
trava = threading.Lock()

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_EXEC = (PASTA if WINDOWS or MAC else
              os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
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
    "encerrar_sessao e informe o uso e o desempenho do PC. Para temperatura, FPS, memoria "
    "ou travamentos, use ver_desempenho; para loading demorado, ver_armazenamento; para avisos de limite, definir_limites. Se ela disser que nao quer a medicao, nao a faca."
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
        "name": "ver_desempenho",
        "description": "Mostra o desempenho do PC agora: FPS do jogo, temperatura e uso de CPU e "
                       "GPU, memoria RAM e de video, ventoinhas, disco e bateria, com media e "
                       "maximo da sessao. Use quando a pessoa perguntar do PC ou reclamar de "
                       "lentidao, travamento ou aquecimento. Leva cerca de 3 segundos.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"title": "Ver desempenho do PC", "readOnlyHint": True},
    },
    {
        "name": "ver_armazenamento",
        "description": "Mede os discos do PC: ocupacao, velocidade, tempo de espera, temperatura, "
                       "espaco livre e em qual disco o jogo esta. Use para carregamento (loading) "
                       "demorado, de preferencia enquanto o jogo esta carregando. Com testar_leitura, "
                       "mede tambem a velocidade do disco lendo um arquivo do jogo, sem gravar nada; "
                       "prefira esse teste fora do carregamento.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "segundos": {"type": "number", "description": "Tempo de medicao, 1 a 20 (padrao 5)"},
                "testar_leitura": {"type": "boolean", "description": "Faz o teste de 5 segundos"},
            },
            "additionalProperties": False,
        },
        "annotations": {"title": "Ver armazenamento", "readOnlyHint": True},
    },
    {
        "name": "definir_limites",
        "description": "Define limites para o PC avisar com bipes quando forem atingidos. Envie so "
                       "o que a pessoa pediu; os demais ficam como estao. 0 remove um limite. Sem "
                       "argumentos, mostra os limites ativos. Os limites continuam valendo depois "
                       "da conversa.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cpu": {"type": "number", "description": "Temperatura maxima da CPU em C (40 a 110)"},
                "gpu": {"type": "number", "description": "Temperatura maxima da GPU em C (40 a 110)"},
                "gpu_ponto_quente": {"type": "number",
                                     "description": "Ponto mais quente da GPU em C (40 a 120)"},
                "ram": {"type": "number", "description": "Uso maximo da RAM em % (10 a 100)"},
                "fps_minimo": {"type": "number", "description": "Avisa abaixo deste FPS (5 a 500)"},
                "testar_som": {"type": "boolean", "description": "Toca o alerta agora no PC"},
            },
            "additionalProperties": False,
        },
        "annotations": {"title": "Definir limites e alertas", "readOnlyHint": False,
                        "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "encerrar_sessao",
        "description": "Fecha a sessao de jogo: devolve o desempenho medio do PC, os prints e os "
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
    historico.clear()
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
        desempenho = resumo_historico(historico)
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
    if desempenho:
        resumo += "\n\nDesempenho do PC na sessao:\n" + desempenho
    return resumo + "\n\n" + ORIENTACAO


def rodar(comando, ambiente=None):
    return subprocess.run(comando, capture_output=True, text=True, timeout=25, env=ambiente,
                          creationflags=0x08000000 if WINDOWS else 0)  # sem janela preta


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


# ---------------------------------------------------------------- desempenho

SYS = os.environ.get("PSH_SYS", "/sys")
PROC = os.environ.get("PSH_PROC", "/proc")
INTERVALO = float(os.environ.get("PSH_INTERVALO", "15"))


def ler(caminho):
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def ler_num(caminho, divisor=1):
    try:
        return float(ler(caminho)) / divisor
    except (TypeError, ValueError):
        return None


def temperaturas(hwmon):
    """{rotulo: graus} de um sensor; o kernel informa em milesimos de grau."""
    saida = {}
    for entrada in sorted(glob.glob(hwmon + "/temp*_input")):
        valor = ler_num(entrada, 1000)
        if valor is not None and 0 < valor < 150:
            rotulo = ler(entrada.replace("_input", "_label")) or os.path.basename(entrada)[:-6]
            saida[rotulo] = valor
    return saida


def temperatura_cpu():
    for hwmon in sorted(glob.glob(SYS + "/class/hwmon/hwmon*")):
        if ler(hwmon + "/name") in ("k10temp", "zenpower", "coretemp"):
            temps = temperaturas(hwmon)
            for rotulo in ("Tdie", "Tctl", "Package id 0"):
                if rotulo in temps:
                    return temps[rotulo]
            if temps:
                return max(temps.values())
    return None


def ler_gpu():
    """Placa com mais memoria de video: com chip integrado e dedicada, a dedicada."""
    placas = []
    for disp in glob.glob(SYS + "/class/drm/card[0-9]/device"):
        if ler_num(disp + "/gpu_busy_percent") is None:
            continue
        g = {"uso": ler_num(disp + "/gpu_busy_percent"),
             "vram": ler_num(disp + "/mem_info_vram_used", 2**30),
             "vram_total": ler_num(disp + "/mem_info_vram_total", 2**30)}
        for hwmon in glob.glob(disp + "/hwmon/hwmon*"):
            temps = temperaturas(hwmon)
            g["temp"] = temps.get("edge", max(temps.values()) if temps else None)
            g["quente"] = temps.get("junction")
            g["watts"] = (ler_num(hwmon + "/power1_average", 1e6)
                          or ler_num(hwmon + "/power1_input", 1e6))
            g["mhz"] = ler_num(hwmon + "/freq1_input", 1e6)
        placas.append(g)
    if placas:
        return max(placas, key=lambda g: g["vram_total"] or 0)
    if shutil.which("nvidia-smi"):
        try:
            r = rodar(["nvidia-smi", "--format=csv,noheader,nounits", "--query-gpu="
                       "utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,"
                       "clocks.gr"])
            v = []
            for campo in r.stdout.splitlines()[0].split(","):
                try:
                    v.append(float(campo))
                except ValueError:
                    v.append(None)
            return {"uso": v[0], "vram": v[1] and v[1] / 1024, "vram_total": v[2] and v[2] / 1024,
                    "temp": v[3], "watts": v[4], "mhz": v[5]}
        except (OSError, IndexError, subprocess.SubprocessError):
            pass
    return {}


def ler_memoria():
    m = {}
    for linha in (ler(PROC + "/meminfo") or "").splitlines():
        nome, _, resto = linha.partition(":")
        if resto.split():
            m[nome] = int(resto.split()[0]) / 2**20
    if "MemTotal" not in m or "MemAvailable" not in m:
        return {}
    return {"usada": m["MemTotal"] - m["MemAvailable"], "total": m["MemTotal"],
            "swap": m.get("SwapTotal", 0) - m.get("SwapFree", 0), "swap_total": m.get("SwapTotal", 0)}


def tempos_cpu():
    campos = [int(x) for x in (ler(PROC + "/stat") or "cpu 0 0 0 0 0").splitlines()[0].split()[1:9]]
    return sum(campos), campos[3] + (campos[4] if len(campos) > 4 else 0)


def jogo_aberto():
    """AppID do jogo em primeiro plano, pelo gamescope ou pelo processo da Steam."""
    try:
        r = rodar(["xprop", "-display", ":0", "-root", "GAMESCOPE_FOCUSED_APP_GFX"])
        achado = re.search(r"= (\d+)", r.stdout)
        if achado and int(achado[1]) not in (0, 769):  # 769 e a propria Steam
            return int(achado[1])
    except (OSError, subprocess.SubprocessError):
        pass
    for caminho in glob.glob(PROC + "/[0-9]*/cmdline"):
        achado = re.search(r"SteamLaunch\0AppId=(\d+)", ler(caminho) or "")
        if achado and int(achado[1]):
            return int(achado[1])
    return None


def pasta_steam():
    return os.path.expanduser("~/.local/share/Steam")


def bibliotecas():
    """Pastas steamapps de todas as bibliotecas da Steam (interna, cartao, outros discos)."""
    raiz = pasta_steam() + "/steamapps"
    pastas = [raiz] + [p.replace("\\\\", "\\") + "/steamapps" for p in
                       re.findall(r'"path"\s+"([^"]+)"', ler(raiz + "/libraryfolders.vdf") or "")]
    unicas = {}
    for p in pastas:
        if os.path.isdir(p):
            unicas.setdefault(os.path.realpath(p), None)
    return list(unicas)


def achar_jogo(appid):
    """(nome, pasta do jogo) ou (None, None)."""
    for pasta in bibliotecas():
        manifesto = ler(f"{pasta}/appmanifest_{appid}.acf") or ""
        nome = re.search(r'"name"\s+"([^"]+)"', manifesto)
        if nome:
            local = re.search(r'"installdir"\s+"([^"/]+)"', manifesto)
            return nome[1], f"{pasta}/common/{local[1]}" if local else pasta
    return None, None


# ------------------------------------------------------------- armazenamento

def ler_discos():
    """{disco: contadores} do kernel; ignora discos virtuais."""
    discos = {}
    for caminho in glob.glob(SYS + "/block/*"):
        nome = os.path.basename(caminho)
        campos = (ler(caminho + "/stat") or "").split()
        if re.match(r"(loop|ram|zram|dm-|md|sr|fd)", nome) or len(campos) < 10:
            continue
        c = [int(x) for x in campos]
        if not ler_num(caminho + "/size"):
            continue
        discos[nome] = {"leituras": c[0], "lidos": c[2] * 512, "ms_leitura": c[3],
                        "escritas": c[4], "gravados": c[6] * 512, "ms_escrita": c[7],
                        "ocupado_ms": c[9]}
    return discos


def atividade_discos(antes, depois, segundos):
    saida = {}
    for nome, d in depois.items():
        if nome not in antes or segundos <= 0:
            continue
        x = {k: max(0, d[k] - antes[nome][k]) for k in d}
        saida[nome] = {
            "leitura": x["lidos"] / segundos / 1e6, "escrita": x["gravados"] / segundos / 1e6,
            "ocupado": min(100, x["ocupado_ms"] / segundos / 10),
            "espera_leitura": x["ms_leitura"] / x["leituras"] if x["leituras"] else None,
            "espera_escrita": x["ms_escrita"] / x["escritas"] if x["escritas"] else None}
    return saida


def iniciar_amostra_discos():
    """Comeca a medir agora; chamar o resultado devolve a atividade desde entao."""
    antes, inicio = ler_discos(), time.monotonic()
    return lambda: atividade_discos(antes, ler_discos(), time.monotonic() - inicio)


def descrever_disco(nome):
    base = f"{SYS}/block/{nome}"
    if nome.startswith("mmcblk"):
        tipo = "cartao SD ou eMMC"
    elif nome.startswith("nvme"):
        tipo = "SSD NVMe"
    else:
        tipo = "HD" if ler(base + "/queue/rotational") == "1" else "SSD ou pendrive"
        if "/usb" in os.path.realpath(base):
            tipo += " via USB"
    modelo = ler(base + "/device/model") or ler(base + "/device/name") or ""
    tamanho = (ler_num(base + "/size") or 0) * 512 / 1e9
    return f"{nome}: {tipo}{', ' + modelo if modelo else ''}, {tamanho:.0f} GB"


def temperatura_disco(nome):
    base = f"{SYS}/block/{nome}/device"
    for hwmon in glob.glob(base + "/hwmon*") + glob.glob(base + "/hwmon/hwmon*"):
        temps = temperaturas(hwmon)
        if temps:
            return temps.get("Composite", max(temps.values()))
    return None


def conexao_disco(nome):
    """Velocidade do barramento PCIe do NVMe, se estiver abaixo do maximo."""
    base = f"{SYS}/block/{nome}/device/device"
    atual = [ler(base + "/current_link_" + x) for x in ("speed", "width")]
    maximo = [ler(base + "/max_link_" + x) for x in ("speed", "width")]
    if None in atual + maximo or atual == maximo:
        return None
    return f"conexao PCIe em {atual[0]} x{atual[1]}, maximo {maximo[0]} x{maximo[1]}"


def disco_da_pasta(pasta):
    """Nome do disco fisico que guarda a pasta, pela tabela de montagens."""
    melhor, origem = "", None
    real = os.path.realpath(pasta)
    for linha in (ler(PROC + "/self/mountinfo") or "").splitlines():
        esq, _, dir_ = linha.partition(" - ")
        if len(dir_.split()) < 2:
            continue
        ponto = esq.split()[4].replace("\\040", " ")
        if (real == ponto or real.startswith(ponto.rstrip("/") + "/")) and len(ponto) >= len(melhor):
            melhor, origem = ponto, dir_.split()[1]
    if not origem or not origem.startswith("/dev/"):
        return None
    particao = os.path.basename(os.path.realpath(origem))
    for caminho in glob.glob(SYS + "/block/*"):
        nome = os.path.basename(caminho)
        if particao == nome or os.path.isdir(f"{caminho}/{particao}"):
            return nome
    return None


def pressao(recurso):
    """% do tempo, nos ultimos 10 s, em que algo ficou parado esperando o recurso."""
    achado = re.search(r"some avg10=([\d.]+)", ler(f"{PROC}/pressure/{recurso}") or "")
    return float(achado[1]) if achado else None


def maior_arquivo(pasta):
    maior, escolhido, vistos = 0, None, 0
    for raiz, _, nomes in os.walk(pasta):
        for nome in nomes:
            vistos += 1
            caminho = os.path.join(raiz, nome)
            try:
                tam = os.lstat(caminho).st_size if not os.path.islink(caminho) else 0
            except OSError:
                continue
            if tam > maior:
                maior, escolhido = tam, caminho
        if vistos > 50000:
            break
    return escolhido, maior


def abrir_sem_cache(arquivo):
    f = os.open(arquivo, os.O_RDONLY | os.O_DIRECT)
    return (lambda visao, pos: os.preadv(f, [visao], pos)), (lambda: os.close(f))


def testar_leitura(pasta):
    """Le um arquivo que ja existe, sem cache e sem gravar nada: 3 s em ordem e 2 s aleatorio."""
    arquivo, tamanho = maior_arquivo(pasta)
    if not arquivo or tamanho < 64 * 2**20:
        return "Teste de leitura: nao achei um arquivo grande o bastante."
    bloco, pequeno = 2**20, 4096
    memoria = mmap.mmap(-1, bloco)  # O_DIRECT exige memoria alinhada
    try:
        ler_em, fechar = abrir_sem_cache(arquivo)
    except OSError as e:
        return f"Teste de leitura: nao foi possivel neste disco ({e.strerror})."
    visao = memoryview(memoria)
    try:
        lido, pos, inicio = 0, 0, time.monotonic()
        while (gasto := time.monotonic() - inicio) < 3:
            if pos + bloco > tamanho:
                pos = 0
            lido += ler_em(visao, pos)
            pos += bloco
        sequencial = lido / gasto / 1e6
        esperas, inicio = [], time.monotonic()
        while time.monotonic() - inicio < 2:
            um = time.monotonic()
            ler_em(visao[:pequeno], random.randrange(tamanho // pequeno) * pequeno)
            esperas.append(time.monotonic() - um)
    except OSError as e:
        return f"Teste de leitura: falhou ({e.strerror}). Erros de leitura podem indicar defeito."
    finally:
        fechar()
        visao.release()
        memoria.close()
    esperas.sort()
    return (f"Teste de leitura: {sequencial:.0f} MB/s em ordem; blocos pequenos aleatorios em "
            f"{1000 * sum(esperas) / len(esperas):.2f} ms em media "
            f"(1% mais lentos acima de {1000 * esperas[int(len(esperas) * .99)]:.2f} ms)")


def linha_atividade(a):
    partes = [f"ocupado {a['ocupado']:.0f}%", f"lendo {a['leitura']:.1f} MB/s",
              f"gravando {a['escrita']:.1f} MB/s"]
    if a["espera_leitura"] is not None:
        partes.append(f"espera por leitura {a['espera_leitura']:.1f} ms")
    if a["espera_escrita"] is not None:
        partes.append(f"espera por gravacao {a['espera_escrita']:.1f} ms")
    return ", ".join(partes)


def ver_armazenamento(args):
    segundos = args.get("segundos", 5)
    if isinstance(segundos, bool) or not isinstance(segundos, (int, float)) or not 1 <= segundos <= 20:
        raise ValueError("segundos deve ficar entre 1 e 20")
    amostra, cpu_antes, inicio = iniciar_amostra_discos(), tempos_cpu(), time.monotonic()
    time.sleep(segundos)
    atividade, cpu_depois, gasto = amostra(), tempos_cpu(), time.monotonic() - inicio
    appid = jogo_aberto()
    nome, pasta = achar_jogo(appid) if appid else (None, None)
    disco_jogo = disco_da_pasta(pasta) if pasta else None
    linhas = [f"Medido durante {gasto:.0f} s."]
    if nome:
        linhas.append(f"Jogo aberto: {nome}, instalado em {disco_jogo or 'disco nao identificado'}")
    for disco in sorted(atividade):
        extra = [x for x in (conexao_disco(disco),) if x]
        graus = temperatura_disco(disco)
        if graus is not None:
            extra.insert(0, f"temperatura {graus:.0f} C")
        linhas.append(f"\n{descrever_disco(disco)}{' (disco do jogo)' if disco == disco_jogo else ''}")
        linhas.append("  " + linha_atividade(atividade[disco]))
        if extra:
            linhas.append("  " + "; ".join(extra))
    if not atividade:
        linhas.append("Nenhum disco fisico encontrado.")
    linhas.append("")
    for local in bibliotecas() or [os.path.expanduser("~")]:
        try:
            uso = shutil.disk_usage(local)
        except OSError:
            continue
        linhas.append(f"Biblioteca em {disco_da_pasta(local) or 'disco nao identificado'}: "
                      f"{uso.free / 1e9:.0f} GB livres de {uso.total / 1e9:.0f} "
                      f"({100 * uso.free / uso.total:.0f}%)")
    total, parado = (b - a for a, b in zip(cpu_antes, cpu_depois))
    if total > 0:
        linhas.append(f"Uso da CPU no periodo: {100 * (1 - parado / total):.0f}%")
    for recurso, rotulo in (("io", "disco"), ("memory", "memoria"), ("cpu", "CPU")):
        p = pressao(recurso)
        if p is not None:
            linhas.append(f"Tempo com programas parados esperando {rotulo} (ultimos 10 s): {p:.0f}%")
    if args.get("testar_leitura") is True:
        alvo = pasta if pasta and os.path.isdir(pasta) else next(iter(bibliotecas()), None)
        linhas.append("\n" + (f"Disco testado: {disco_da_pasta(alvo) or 'nao identificado'}\n"
                              + testar_leitura(alvo) if alvo else "Teste de leitura: nenhuma biblioteca."))
    linhas.append("\nComo interpretar: carregamento lento por causa do disco costuma mostrar o disco do "
                  "jogo perto de 100% ocupado e espera alta por disco. Disco folgado com CPU alta aponta "
                  "para processamento, como descompactacao ou shaders; tudo folgado aponta para o jogo ou "
                  "a rede. So vale se medido durante o carregamento. A saude (SMART) nao e lida.")
    return "\n".join(linhas)


def medir_quadros(appid, segundos):
    """Tempos de quadro (ms) pelo protocolo Wayland do gamescope, sem afetar o jogo."""
    def texto(valor):
        dados = valor.encode() + b"\0"
        return struct.pack("=I", len(dados)) + dados + b"\0" * (-len(dados) % 4)

    quadros, controle, buffer = [], False, b""
    with socket.socket(socket.AF_UNIX) as s:
        def enviar(objeto, codigo, corpo=b""):
            s.sendall(struct.pack("=II", objeto, (len(corpo) + 8) << 16 | codigo) + corpo)

        s.settimeout(1)
        s.connect(os.path.join(PASTA_EXEC, "gamescope-0"))
        enviar(1, 1, struct.pack("=I", 2))  # wl_display.get_registry -> objeto 2
        fim = time.monotonic() + segundos
        while (resta := fim - time.monotonic()) > 0:
            s.settimeout(resta)
            try:
                dados = s.recv(65536)
            except TimeoutError:
                break
            if not dados:
                break
            buffer += dados
            while len(buffer) >= 8:
                objeto, cabeca = struct.unpack_from("=II", buffer)
                tamanho, codigo = cabeca >> 16, cabeca & 0xFFFF
                if tamanho < 8 or len(buffer) < tamanho:
                    break
                corpo, buffer = buffer[8:tamanho], buffer[tamanho:]
                if objeto == 1 and codigo == 0:
                    return quadros  # erro de protocolo
                if objeto == 2 and codigo == 0 and not controle:
                    numero, n = struct.unpack_from("=II", corpo)
                    nome = corpo[8:8 + n - 1]
                    versao = struct.unpack_from("=I", corpo, 8 + n + (-n % 4))[0]
                    if nome == b"gamescope_control":
                        if versao < 6:
                            return quadros
                        enviar(2, 0, struct.pack("=I", numero) + texto("gamescope_control")
                               + struct.pack("=II", 6, 3))
                        enviar(3, 6, struct.pack("=I", appid))
                        controle = True
                elif objeto == 3 and codigo == 3:  # app_performance_stats
                    _, baixo, alto = struct.unpack("=III", corpo)
                    ms = (alto << 32 | baixo) / 1e6
                    if 0 < ms < 5000:
                        quadros.append(ms)
                    enviar(3, 6, struct.pack("=I", appid))
    return quadros


def medir_fps(segundos):
    """(appid, fps medio, quadro mais lento em ms); None no que nao der para medir."""
    if not modo_jogo_ativo():
        return None, None, None
    appid = jogo_aberto()
    if not appid:
        return None, None, None
    try:
        quadros = medir_quadros(appid, segundos)
    except (OSError, struct.error):
        quadros = []
    if len(quadros) < 2:
        return appid, None, None
    return appid, 1000 * len(quadros) / sum(quadros), max(quadros)


historico = {}


def anotar(**valores):
    """Guarda soma, quantidade, minimo e maximo de cada medida da sessao."""
    with trava_sessao:
        if not sessao["aberta"]:
            return
        for nome, v in valores.items():
            if v is not None:
                soma, n, menor, maior = historico.get(nome, (0, 0, v, v))
                historico[nome] = (soma + v, n + 1, min(menor, v), max(maior, v))


# Limites: chave -> (rotulo, unidade, menor aceito, maior aceito, alerta quando passa de)
LIMITES = {
    "cpu": ("Temperatura da CPU", " C", 40, 110, True),
    "gpu": ("Temperatura da GPU", " C", 40, 110, True),
    "gpu_ponto_quente": ("Ponto mais quente da GPU", " C", 40, 120, True),
    "ram": ("Uso da memoria RAM", "%", 10, 100, True),
    "fps_minimo": ("FPS", "", 5, 500, False),
}
ARQ_LIMITES = os.environ.get("PSH_LIMITES") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "limites.json")
REPETIR = 300       # segundos entre avisos enquanto continuar fora do limite
CONFIRMACOES = 2    # medidas seguidas, para ignorar picos rapidos
trava_limites = threading.Lock()
limites, estado, avisos = {}, {}, []


def numero_valido(chave, valor):
    _, _, menor, maior, _ = LIMITES[chave]
    return (isinstance(valor, (int, float)) and not isinstance(valor, bool)
            and menor <= valor <= maior)


def carregar_limites():
    try:
        with open(ARQ_LIMITES) as f:
            lidos = json.load(f)
        limites.update({k: v for k, v in lidos.items() if k in LIMITES and numero_valido(k, v)})
    except (OSError, ValueError, AttributeError):
        pass


def tocar_alerta():
    """Tres bipes pelo PipeWire, audiveis tambem no modo jogo."""
    tocador = next((p for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
    if not tocador:
        return False
    taxa = 44100
    amostras = bytearray()
    for _ in range(3):
        n = int(taxa * 0.18)
        for k in range(n):
            borda = min(1, k / 400, (n - k) / 400)
            amostras += struct.pack("<h", int(13000 * borda * math.sin(2 * math.pi * 880 * k / taxa)))
        amostras += bytes(2 * int(taxa * 0.12))
    with tempfile.TemporaryDirectory() as pasta:
        arquivo = os.path.join(pasta, "alerta.wav")
        with wave.open(arquivo, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(taxa)
            w.writeframes(bytes(amostras))
        try:
            return rodar([tocador, arquivo]).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def avisar(texto):
    print(time.strftime("%H:%M:%S"), "alerta:", texto, flush=True)
    tocar_alerta()
    if not modo_jogo_ativo() and shutil.which("notify-send"):
        try:
            rodar(["notify-send", "-u", "critical", "PC Screen Helper", texto], ambiente_desktop())
        except (OSError, subprocess.SubprocessError):
            pass


def verificar_limites(medidas):
    novos, agora = [], time.time()
    with trava_limites:
        for chave, limite in limites.items():
            valor = medidas.get(chave)
            if valor is None:
                continue
            rotulo, un, _, _, acima = LIMITES[chave]
            e = estado.setdefault(chave, {"seguidas": 0, "aviso": 0})
            if (valor >= limite) if acima else (valor < limite):
                e["seguidas"] += 1
                if e["seguidas"] >= CONFIRMACOES and agora - e["aviso"] >= REPETIR:
                    e["aviso"] = agora
                    texto = f"{rotulo} em {valor:.0f}{un} (limite {limite:g}{un})"
                    novos.append(texto)
                    avisos.append(time.strftime("%H:%M ") + texto)
                    del avisos[:-10]
            else:
                e["seguidas"] = 0
                # So rearma com folga, para nao avisar a cada oscilacao no limite.
                if (valor <= limite - 3) if acima else (valor >= limite + 3):
                    e["aviso"] = 0
    if novos:
        avisar("; ".join(novos))


def texto_limites():
    ativos = [f"{LIMITES[k][0]}: avisa {'a partir de' if LIMITES[k][4] else 'abaixo de'} "
              f"{v:g}{LIMITES[k][1]}" for k, v in limites.items()]
    return "Limites ativos:\n" + "\n".join(ativos) if ativos else "Nenhum limite ativo."


def definir_limites(args):
    testar = args.get("testar_som") is True
    pedidos = {k: v for k, v in args.items() if k != "testar_som" and v is not None}
    for chave, valor in pedidos.items():
        if chave not in LIMITES:
            raise ValueError(f"Limite desconhecido: {chave}")
        if valor != 0 and not numero_valido(chave, valor):
            raise ValueError(f"{chave} deve ficar entre {LIMITES[chave][2]} e {LIMITES[chave][3]}, "
                             "ou 0 para remover")
    with trava_limites:
        for chave, valor in pedidos.items():
            estado.pop(chave, None)
            if valor == 0:
                limites.pop(chave, None)
            else:
                limites[chave] = valor
        texto = texto_limites()
        if pedidos:
            try:
                with open(ARQ_LIMITES + ".novo", "w") as f:
                    json.dump(limites, f)
                os.replace(ARQ_LIMITES + ".novo", ARQ_LIMITES)
            except OSError as e:
                texto += f"\nAtencao: nao consegui salvar ({e}); valem so ate o servico reiniciar."
    gpu = ler_gpu() if {"gpu", "gpu_ponto_quente"} & pedidos.keys() else {}
    leituras = {"cpu": temperatura_cpu() if "cpu" in pedidos else 0, "gpu": gpu.get("temp"),
                "gpu_ponto_quente": gpu.get("quente")}
    for chave, valor in pedidos.items():
        if valor and chave in leituras and leituras[chave] is None:
            texto += (f"\nAtencao: este PC nao informa {LIMITES[chave][0].lower()} agora, entao esse "
                      "aviso nao vai tocar enquanto o sensor nao aparecer.")
    if testar:
        texto += "\nSom de teste: " + ("tocado no PC." if tocar_alerta() else "nao foi possivel tocar.")
    return texto + ("\n\nAo passar do limite por 2 medidas seguidas (cerca de 30 s), o PC toca tres "
                    "bipes. O aviso tambem aparece aqui na proxima vez que o servico for usado; ele "
                    "nao consegue mandar mensagem sozinho para a conversa.")


def retirar_avisos():
    with trava_limites:
        pendentes = avisos[:]
        avisos.clear()
    return pendentes


def acompanhar():
    """Mede a cada 15 s, com sessao em uso nas ultimas 2 horas ou com limites ativos."""
    amostra = iniciar_amostra_discos()
    while True:
        time.sleep(INTERVALO)
        em_sessao = sessao["aberta"] and time.time() - sessao["ultimo"] <= 7200
        if not em_sessao and not limites:
            continue
        try:
            ativos = amostra().values()
            amostra = iniciar_amostra_discos()
            gpu, mem, cpu = ler_gpu(), ler_memoria(), temperatura_cpu()
            fps = medir_fps(1)[1] if em_sessao or "fps_minimo" in limites else None
            if em_sessao:
                anotar(cpu=cpu, gpu=gpu.get("temp"), ram=mem.get("usada"), fps=fps,
                       disco=max((a["ocupado"] for a in ativos), default=None),
                       leitura=max((a["leitura"] for a in ativos), default=None))
            verificar_limites({"cpu": cpu, "gpu": gpu.get("temp"),
                               "gpu_ponto_quente": gpu.get("quente"), "fps_minimo": fps,
                               "ram": 100 * mem["usada"] / mem["total"] if mem else None})
        except Exception as e:  # uma leitura ruim nao pode parar o acompanhamento
            print("falha ao acompanhar:", e, flush=True)


def resumo_historico(dados):
    linhas = []
    for nome, rotulo, un in (("fps", "FPS", ""), ("cpu", "Temperatura da CPU", " C"),
                             ("gpu", "Temperatura da GPU", " C"), ("ram", "Memoria usada", " GB"),
                             ("disco", "Disco mais ocupado", "%"),
                             ("leitura", "Leitura do disco", " MB/s")):
        if nome in dados:
            soma, n, menor, maior = dados[nome]
            casas = 1 if nome == "ram" else 0
            linhas.append(f"{rotulo}: media {soma / n:.{casas}f}{un}, minimo {menor:.{casas}f}{un}, "
                          f"maximo {maior:.{casas}f}{un} ({n} medidas)")
    return "\n".join(linhas)


def motivo_sem_fps():
    if not modo_jogo_ativo():
        return "so e medido no modo jogo"
    return "nao disponivel (nenhum jogo desenhando na tela agora)"


def frequencia_cpu():
    freqs = [f for c in glob.glob(SYS + "/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")
             if (f := ler_num(c, 1e6))]
    return max(freqs, default=None)


def ler_ventoinhas():
    return [r for e in glob.glob(SYS + "/class/hwmon/hwmon*/fan*_input") if (r := ler_num(e))]


def ler_baterias():
    return [(ler_num(b + "/capacity"), ler(b + "/status") or "estado desconhecido")
            for b in glob.glob(SYS + "/class/power_supply/BAT*")]


def dica_sensores():
    return None


def ver_desempenho():
    antes, amostra = tempos_cpu(), iniciar_amostra_discos()
    inicio = time.monotonic()
    appid, fps, lento = medir_fps(2.5)
    time.sleep(max(0, 1 - (time.monotonic() - inicio)))
    total, parado = (b - a for a, b in zip(antes, tempos_cpu()))
    atividade = amostra()
    cpu, gpu, mem = temperatura_cpu(), ler_gpu(), ler_memoria()
    anotar(cpu=cpu, gpu=gpu.get("temp"), ram=mem.get("usada"), fps=fps)

    def v(valor, formato):
        return formato.format(valor) if valor is not None else "nao disponivel"

    linhas = []
    if appid:
        linhas.append(f"Jogo: {achar_jogo(appid)[0] or 'sem nome na Steam'} (AppID {appid})")
    if fps:
        linhas.append(f"FPS: {fps:.0f} em media nos ultimos 2,5 s"
                      + (f"; quadro mais lento {lento:.1f} ms" if lento else ""))
    else:
        linhas.append("FPS: " + motivo_sem_fps())
    linhas.append(f"CPU: temperatura {v(cpu, '{:.0f} C')}, "
                  f"uso {v(100 * (1 - parado / total) if total > 0 else None, '{:.0f}%')}, "
                  f"frequencia maxima agora {v(frequencia_cpu(), '{:.1f} GHz')}")
    linhas.append(f"GPU: temperatura {v(gpu.get('temp'), '{:.0f} C')}, ponto mais quente "
                  f"{v(gpu.get('quente'), '{:.0f} C')}, uso {v(gpu.get('uso'), '{:.0f}%')}, "
                  f"consumo {v(gpu.get('watts'), '{:.0f} W')}, "
                  f"frequencia {v(gpu.get('mhz'), '{:.0f} MHz')}")
    linhas.append(f"Memoria de video: {v(gpu.get('vram'), '{:.1f}')} de "
                  f"{v(gpu.get('vram_total'), '{:.1f} GB')}")
    if mem:
        linhas.append(f"Memoria RAM: {mem['usada']:.1f} de {mem['total']:.1f} GB"
                      + (f"; swap {mem['swap']:.1f} de {mem['swap_total']:.1f} GB" if "swap" in mem
                         else ""))
    ventoinhas = ler_ventoinhas()
    if ventoinhas:
        linhas.append("Ventoinhas: " + ", ".join(f"{r:.0f} rpm" for r in ventoinhas))
    disco = shutil.disk_usage(os.path.expanduser("~"))
    linhas.append(f"Disco (pasta pessoal): {disco.free / 2**30:.0f} GB livres de {disco.total / 2**30:.0f}")
    for nome in sorted(atividade):
        linhas.append(f"Atividade do disco {nome}: {linha_atividade(atividade[nome])}")
    for carga, situacao in ler_baterias():
        linhas.append(f"Bateria: {v(carga, '{:.0f}%')} ({situacao})")
    if dica_sensores():
        linhas.append(dica_sensores())
    with trava_sessao:
        acumulado = resumo_historico(historico)
    if limites:
        linhas.append("\n" + texto_limites())
    if acumulado:
        linhas.append("\nNesta sessao:\n" + acumulado)
    return "\n".join(linhas)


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


def chamar(params):
    if params.get("name") == "iniciar_sessao":
        return {"content": [{"type": "text", "text": iniciar_sessao()}]}
    if params.get("name") == "ver_desempenho":
        with trava_sessao:
            if sessao["aberta"]:
                sessao["ultimo"] = time.time()
        return {"content": [{"type": "text", "text": ver_desempenho()}]}
    if params.get("name") in ("definir_limites", "ver_armazenamento"):
        funcao = definir_limites if params["name"] == "definir_limites" else ver_armazenamento
        try:
            return {"content": [{"type": "text", "text": funcao(params.get("arguments") or {})}]}
        except ValueError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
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
        resultado = chamar(params)
        pendentes = retirar_avisos()
        if pendentes:
            resultado["content"].append({"type": "text", "text":
                "Alertas de limite desde o ultimo uso (informe a pessoa):\n" + "\n".join(pendentes)})
        return resultado
    raise LookupError("Metodo nao suportado")


if WINDOWS or MAC:
    sys.path.insert(0, PASTA)  # o Python portatil nao inclui a pasta do script
    if WINDOWS:
        import plataforma_windows as _so
    else:
        import plataforma_mac as _so
    globals().update({nome: getattr(_so, nome) for nome in _so.SUBSTITUI})


class ServidorHTTP(ThreadingHTTPServer):
    allow_reuse_address = not WINDOWS  # no Windows, permitiria duas copias na mesma porta
    daemon_threads = True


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
    if WINDOWS or MAC:
        CHAVE = CHAVE or _so.preparar()
    if len(CHAVE) < 32:
        sys.exit("Defina PRINT_CHAVE com pelo menos 32 caracteres (use o print.sh).")
    servidor = ServidorHTTP(("127.0.0.1", PORTA), Servidor)
    if WINDOWS or MAC:
        _so.ao_iniciar(MARCA)
    carregar_limites()
    threading.Thread(target=acompanhar, daemon=True).start()
    servidor.serve_forever()
