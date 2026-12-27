"""Camada do PC Screen Helper para macOS: so comandos do sistema, sem instalar bibliotecas."""
import base64
import ctypes
import glob
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import threading
import time

SUBSTITUI = ["capturar", "modo_jogo_ativo", "temperatura_cpu", "ler_gpu", "ler_memoria", "tempos_cpu",
             "jogo_aberto", "medir_fps", "motivo_sem_fps", "frequencia_cpu", "ler_ventoinhas",
             "ler_baterias", "dica_sensores", "pasta_steam", "iniciar_amostra_discos",
             "descrever_disco", "temperatura_disco", "conexao_disco", "disco_da_pasta",
             "abrir_sem_cache", "tocar_alerta", "avisar"]
PASTA = os.path.dirname(os.path.abspath(__file__))
LARGURA = 1600
trava = threading.Lock()
PERMISSAO = ("Falta a permissao de gravacao de tela. No Mac, abra Ajustes do Sistema > Privacidade e "
             "Seguranca > Gravacao de Tela e Audio do Sistema, ligue 'python3.13' e rode: print.sh reiniciar")


def rodar(*comando, tempo=15):
    """(deu certo, saida, erro); nunca levanta excecao."""
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=tempo, errors="replace",
                           env=dict(os.environ, LC_ALL="C"))
        return r.returncode == 0, r.stdout, r.stderr.strip()[-300:]
    except (OSError, subprocess.SubprocessError) as e:
        return False, "", str(e)[-300:]


def jxa(codigo):
    return rodar("osascript", "-l", "JavaScript", "-e", codigo, tempo=8)


# ------------------------------------------------------------------- captura

def permissao(pedir=False):
    """True, False ou None (nao deu para saber)."""
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        f = cg.CGRequestScreenCaptureAccess if pedir else cg.CGPreflightScreenCaptureAccess
        f.restype = ctypes.c_bool
        return f()
    except (OSError, AttributeError):
        return None


def janela_do_jogo(pids):
    """(numero da janela, None) ou (None, motivo)."""
    ok, saida, erro = jxa(f"""ObjC.import("Foundation");
        ObjC.bindFunction("CGWindowListCopyWindowInfo", ["id", ["unsigned int", "unsigned int"]]);
        var pids = {json.dumps(pids)}, l = ObjC.deepUnwrap($.CGWindowListCopyWindowInfo(16, 0)) || [];
        JSON.stringify(l.filter(function (j) {{ return pids.indexOf(Number(j.kCGWindowOwnerPID)) >= 0; }})
          .map(function (j) {{ return [Number(j.kCGWindowNumber),
             Number(j.kCGWindowBounds.Width) * Number(j.kCGWindowBounds.Height)]; }}))""")
    if not ok:
        return None, "lista de janelas: " + erro
    try:
        numero, area = max(json.loads(saida), key=lambda j: j[1])
    except (ValueError, TypeError):
        return None, "o jogo nao tem janela"
    return (int(numero), None) if area > 90000 else (None, "janela do jogo pequena demais")


def fotografar(destino, *opcoes):
    """None se deu certo, ou o motivo."""
    _, _, erro = rodar("screencapture", "-x", "-t", "jpg", *opcoes, destino)
    try:
        if os.path.getsize(destino) > 1000:
            return None
    except OSError:
        pass
    return erro or "o macOS nao gerou a imagem"


def medidas(arquivo):
    _, saida, _ = rodar("sips", "-g", "pixelWidth", "-g", "pixelHeight", arquivo)
    achados = [re.search(rf"pixel{x}: (\d+)", saida) for x in ("Width", "Height")]
    if not all(achados):
        raise RuntimeError("Nao consegui ler o print.")
    return tuple(int(a[1]) for a in achados)


def capturar():
    """Janela do jogo da Steam, mesmo atras de outras; senao, a tela principal."""
    if permissao() is False:
        raise RuntimeError(PERMISSAO)
    with trava, tempfile.TemporaryDirectory() as pasta:
        original, menor = os.path.join(pasta, "tela.jpg"), os.path.join(pasta, "menor.jpg")
        erro, pids = "sem jogo aberto", processos_do_jogo()[1]
        if pids:
            numero, erro = janela_do_jogo(pids)
            if numero:
                erro = fotografar(original, "-o", "-l", str(numero))
        if erro:
            if pids:
                print("tela inteira no lugar da janela do jogo:", erro, flush=True)
            erro = fotografar(original, "-m")
        if erro:
            raise RuntimeError(f"{erro}. {PERMISSAO}")
        # -Z tambem ampliaria imagens pequenas
        reduzir = ["-Z", str(LARGURA)] if max(medidas(original)) > LARGURA else []
        ok, _, _ = rodar("sips", "-s", "format", "jpeg", "-s", "formatOptions", "80", *reduzir,
                         original, "--out", menor)
        arquivo = menor if ok and os.path.exists(menor) else original
        larg, alt = medidas(arquivo)
        with open(arquivo, "rb") as f:
            return base64.b64encode(f.read()).decode(), "image/jpeg", larg, alt


def modo_jogo_ativo():
    return False


# --------------------------------------------------------------------- Steam

def pasta_steam():
    return os.path.expanduser("~/Library/Application Support/Steam")


def processos_do_jogo():
    """((biblioteca, pasta do jogo), [pids]); o programa fica em steamapps/common/<pasta>."""
    # No macOS, "-o pid=,comm=" viraria um cabecalho so.
    _, saida, _ = rodar("ps", "-axww", "-o", "pid=", "-o", "rss=", "-o", "comm=")
    achados = re.findall(r"^\s*(\d+)\s+(\d+)\s+(.*/steamapps)/common/([^/\n]+)/", saida, re.M)
    if not achados:
        return None, []
    _, _, biblioteca, pasta = max(achados, key=lambda a: int(a[1]))
    return (biblioteca, pasta), [int(a[0]) for a in achados if a[2:] == (biblioteca, pasta)]


def jogo_aberto():
    local, _ = processos_do_jogo()
    if not local:
        return None
    for manifesto in glob.glob(glob.escape(local[0]) + "/appmanifest_*.acf"):
        with open(manifesto, encoding="utf-8", errors="replace") as f:
            pasta = re.search(r'"installdir"\s+"([^"]+)"', f.read())
        numero = re.search(r"_(\d+)\.acf$", manifesto)
        if pasta and numero and pasta[1] == local[1]:
            return int(numero[1])
    return None


def medir_fps(_segundos):
    return jogo_aberto(), None, None


def motivo_sem_fps():
    return "o macOS nao informa; com o contador da Steam ligado, ele aparece no print"


# ------------------------------------------------------- CPU, memoria, bateria

def temperatura_cpu():
    return None


def frequencia_cpu():
    return None


def ler_ventoinhas():
    return []


def dica_sensores():
    ok, saida, _ = jxa('ObjC.import("Foundation"); String($.NSProcessInfo.processInfo.thermalState)')
    niveis = {"0": "normal", "1": "um pouco quente", "2": "quente, com desempenho reduzido",
              "3": "critico, com desempenho muito reduzido"}
    return (f"Aquecimento do Mac: {niveis.get(saida.strip() if ok else '', 'nao disponivel')} "
            "(o macOS nao informa graus)")


def tempos_cpu():
    try:
        lib = ctypes.CDLL(None)
        lib.mach_host_self.restype = ctypes.c_uint
        valores, n = (ctypes.c_uint * 4)(), ctypes.c_uint(4)
        if lib.host_statistics(ctypes.c_uint(lib.mach_host_self()), 3, valores, ctypes.byref(n)):
            return 0, 0
        return sum(valores), valores[2]  # usuario, sistema, ocioso, nice
    except (OSError, AttributeError):
        return 0, 0


def ler_gpu():
    _, saida, _ = rodar("ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator")
    usos = [int(x) for x in re.findall(r'"Device Utilization %"=(\d+)', saida)]
    return {"uso": max(usos)} if usos else {}


def ler_memoria():
    _, saida, _ = rodar("vm_stat")
    pagina = re.search(r"page size of (\d+)", saida)
    _, total, _ = rodar("sysctl", "-n", "hw.memsize")
    if not pagina or not total.strip().isdigit():
        return {}

    def gb(nome):
        achado = re.search(rf"{nome}:\s+(\d+)", saida)
        return int(achado[1]) * int(pagina[1]) / 2**30 if achado else 0

    # Mesma conta do Monitor de Atividade: programas + reservada + comprimida.
    m = {"usada": max(0, gb("Anonymous pages") - gb("Pages purgeable")) + gb("Pages wired down")
         + gb("Pages occupied by compressor"), "total": int(total) / 2**30}
    _, troca, _ = rodar("sysctl", "-n", "vm.swapusage")
    achado = re.search(r"total = ([\d.]+)M\s+used = ([\d.]+)M", troca)
    if achado:
        m.update(swap=float(achado[2]) / 1024, swap_total=float(achado[1]) / 1024)
    return m


def ler_baterias():
    _, saida, _ = rodar("pmset", "-g", "batt")
    achado = re.search(r"(\d+)%;", saida)
    if not achado:
        return []
    return [(int(achado[1]), "na tomada" if "AC Power" in saida else "descarregando")]


# -------------------------------------------------------------------- discos

def ler_discos():
    _, saida, _ = rodar("ioreg", "-r", "-l", "-d", "2", "-w", "0", "-c", "IOBlockStorageDriver")
    discos = {}
    for bloco in saida.split("+-o IOBlockStorageDriver")[1:]:
        dados = re.search(r'"Statistics" = \{([^}]*)\}', bloco)
        nome = re.search(r'"BSD Name" = "(disk\d+)"', bloco)
        if dados and nome:
            discos[nome[1]] = {k: int(v) for k, v in re.findall(r'"([^"]+)"=(\d+)', dados[1])}
    return discos


def iniciar_amostra_discos():
    antes, inicio = ler_discos(), time.monotonic()

    def terminar():
        depois, s, saida = ler_discos(), time.monotonic() - inicio, {}
        for nome in antes.keys() & depois.keys():
            def dif(chave):
                return max(0, depois[nome].get(chave, 0) - antes[nome].get(chave, 0))
            leituras, escritas = dif("Operations (Read)"), dif("Operations (Write)")
            tl, tg = dif("Total Time (Read)") / 1e6, dif("Total Time (Write)") / 1e6  # ns -> ms
            saida[nome] = {"leitura": dif("Bytes (Read)") / s / 1e6, "escrita": dif("Bytes (Write)") / s / 1e6,
                           "ocupado": min(100, (tl + tg) / s / 10),
                           "espera_leitura": tl / leituras if leituras else None,
                           "espera_escrita": tg / escritas if escritas else None}
        return saida
    return terminar


def diskutil(alvo):
    ok, saida, _ = rodar("diskutil", "info", "-plist", alvo)
    try:
        return plistlib.loads(saida.encode()) if ok else {}
    except (plistlib.InvalidFileException, ValueError):
        return {}


def descrever_disco(nome):
    d = diskutil(nome)
    tipo = {True: "SSD", False: "HD"}.get(d.get("SolidState"), "tipo nao informado")
    if d.get("BusProtocol") == "Disk Image":
        tipo = "imagem de disco (.dmg) aberta"
    modelo = f", {d['MediaName']}" if d.get("MediaName") else ""
    tamanho = f", {d['TotalSize'] / 1e9:.0f} GB" if d.get("TotalSize") else ""
    return f"{nome}: {tipo}{modelo}{tamanho}"


def temperatura_disco(_nome):
    return None


def conexao_disco(_nome):
    return None


def disco_da_pasta(pasta):
    _, saida, _ = rodar("df", "-P", pasta)
    origem = re.search(r"^/dev/(disk\d+\w*)", saida, re.M)
    if not origem:
        return None
    fisicos = diskutil(origem[1]).get("APFSPhysicalStores") or [{}]
    fisico = fisicos[0].get("APFSPhysicalStore") or origem[1]
    return re.match(r"disk\d+", fisico)[0]


def abrir_sem_cache(arquivo):
    import fcntl
    f = os.open(arquivo, os.O_RDONLY)
    fcntl.fcntl(f, 48, 1)  # F_NOCACHE
    return (lambda visao, pos: os.preadv(f, [visao], pos)), (lambda: os.close(f))


# ------------------------------------------------------------ alerta e inicio

def tocar_alerta():
    som = next((s for s in ("Sosumi", "Submarine", "Glass", "Ping")
                if os.path.exists(f"/System/Library/Sounds/{s}.aiff")), "Ping")
    if all(rodar("afplay", f"/System/Library/Sounds/{som}.aiff")[0] for _ in range(3)):
        return True
    return rodar("osascript", "-e", "beep 3")[0]


def avisar(texto):
    print(time.strftime("%H:%M:%S"), "alerta:", texto, flush=True)
    rodar("osascript", "-e", f'display notification {json.dumps(texto, ensure_ascii=False)} with title "PC Screen Helper"')
    tocar_alerta()


def preparar():
    """O launchd nao le arquivos de ambiente: a chave vem do arquivo, nunca do plist."""
    with open(os.path.join(PASTA, "chave.env"), encoding="ascii") as f:
        return f.read().strip().partition("=")[2]


def ao_iniciar(_marca):
    if permissao() is False:
        print("sem permissao de gravacao de tela; pedindo ao macOS", flush=True)
        permissao(pedir=True)
