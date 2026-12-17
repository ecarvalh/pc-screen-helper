"""Camada do PC Screen Helper para Windows 10 e 11: so ctypes, sem instalar bibliotecas."""
import ctypes
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import winreg
import winsound
from base64 import b64encode
from ctypes import POINTER, byref, c_double, c_int, c_uint32, c_uint64, c_void_p, c_wchar_p, sizeof
from ctypes import wintypes as w

SUBSTITUI = ["capturar", "modo_jogo_ativo", "temperatura_cpu", "ler_gpu", "ler_memoria", "tempos_cpu",
             "jogo_aberto", "medir_fps", "motivo_sem_fps", "frequencia_cpu", "ler_ventoinhas",
             "ler_baterias", "dica_sensores", "pasta_steam", "iniciar_amostra_discos",
             "descrever_disco", "temperatura_disco", "conexao_disco", "disco_da_pasta",
             "abrir_sem_cache", "tocar_alerta"]
PASTA = os.path.dirname(os.path.abspath(__file__))
SEM_JANELA = 0x08000000

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdiplus = ctypes.WinDLL("gdiplus")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
pdh = ctypes.WinDLL("pdh")


def declarar(dll, nome, retorno, *args):
    f = getattr(dll, nome)
    f.restype, f.argtypes = retorno, args
    return f


# Sem estas declaracoes o ctypes cortaria ponteiros de 64 bits.
GetForegroundWindow = declarar(user32, "GetForegroundWindow", w.HWND)
MonitorFromWindow = declarar(user32, "MonitorFromWindow", w.HANDLE, w.HWND, w.DWORD)
GetDC = declarar(user32, "GetDC", w.HDC, w.HWND)
ReleaseDC = declarar(user32, "ReleaseDC", c_int, w.HWND, w.HDC)
CreateCompatibleDC = declarar(gdi32, "CreateCompatibleDC", w.HDC, w.HDC)
CreateCompatibleBitmap = declarar(gdi32, "CreateCompatibleBitmap", w.HBITMAP, w.HDC, c_int, c_int)
SelectObject = declarar(gdi32, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
DeleteObject = declarar(gdi32, "DeleteObject", w.BOOL, w.HGDIOBJ)
DeleteDC = declarar(gdi32, "DeleteDC", w.BOOL, w.HDC)
SetStretchBltMode = declarar(gdi32, "SetStretchBltMode", c_int, w.HDC, c_int)
StretchBlt = declarar(gdi32, "StretchBlt", w.BOOL, w.HDC, c_int, c_int, c_int, c_int,
                      w.HDC, c_int, c_int, c_int, c_int, w.DWORD)
GetPixel = declarar(gdi32, "GetPixel", w.DWORD, w.HDC, c_int, c_int)
CreateFileW = declarar(kernel32, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD, c_void_p,
                       w.DWORD, w.DWORD, w.HANDLE)
CloseHandle = declarar(kernel32, "CloseHandle", w.BOOL, w.HANDLE)
DeviceIoControl = declarar(kernel32, "DeviceIoControl", w.BOOL, w.HANDLE, w.DWORD, c_void_p, w.DWORD,
                           c_void_p, w.DWORD, POINTER(w.DWORD), c_void_p)
ReadFile = declarar(kernel32, "ReadFile", w.BOOL, w.HANDLE, c_void_p, w.DWORD, POINTER(w.DWORD), c_void_p)
OpenFileMappingW = declarar(kernel32, "OpenFileMappingW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR)
MapViewOfFile = declarar(kernel32, "MapViewOfFile", c_void_p, w.HANDLE, w.DWORD, w.DWORD, w.DWORD,
                         ctypes.c_size_t)
UnmapViewOfFile = declarar(kernel32, "UnmapViewOfFile", w.BOOL, c_void_p)
INVALIDO = w.HANDLE(-1).value

try:  # coordenadas reais em telas com escala
    declarar(user32, "SetProcessDpiAwarenessContext", w.BOOL, c_void_p)(c_void_p(-4))
except AttributeError:
    user32.SetProcessDPIAware()


# ------------------------------------------------------------------- captura

class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


class GUID(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]


class EncoderParameters(ctypes.Structure):
    _fields_ = [("Count", w.UINT), ("Guid", GUID), ("NumberOfValues", w.ULONG), ("Type", w.ULONG),
                ("Value", c_void_p)]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", c_uint32), ("DebugEventCallback", c_void_p),
                ("SuppressBackgroundThread", w.BOOL), ("SuppressExternalCodecs", w.BOOL)]


def guid(texto):
    return GUID((ctypes.c_ubyte * 16)(*uuid.UUID(texto).bytes_le))


declarar(gdiplus, "GdipCreateBitmapFromHBITMAP", c_int, w.HBITMAP, w.HANDLE, POINTER(c_void_p))
declarar(gdiplus, "GdipSaveImageToFile", c_int, c_void_p, w.LPCWSTR, POINTER(GUID),
         POINTER(EncoderParameters))
declarar(gdiplus, "GdipDisposeImage", c_int, c_void_p)
_gdi = ctypes.c_size_t()
trava = threading.Lock()


def salvar_jpeg(bitmap, caminho):
    if not _gdi.value:
        if gdiplus.GdiplusStartup(byref(_gdi), byref(GdiplusStartupInput(1, None, False, False)), None):
            raise RuntimeError("O Windows nao iniciou o codificador de imagem.")
    imagem, qualidade = c_void_p(), w.ULONG(88)
    if gdiplus.GdipCreateBitmapFromHBITMAP(bitmap, None, byref(imagem)):
        raise RuntimeError("Nao consegui converter o print.")
    try:
        params = EncoderParameters(1, guid("1d5be4b5-fa4a-452d-9cdd-5db35105e7eb"), 1, 4,
                                   ctypes.cast(byref(qualidade), c_void_p))
        jpeg = guid("557cf401-1a04-11d3-9a73-0000f81ef32e")
        if gdiplus.GdipSaveImageToFile(imagem, caminho, byref(jpeg), byref(params)):
            raise RuntimeError("Nao consegui salvar o print.")
    finally:
        gdiplus.GdipDisposeImage(imagem)


def capturar():
    """Monitor onde esta a janela em uso, reduzido para ate 1600 pixels de largura."""
    with trava, tempfile.TemporaryDirectory() as pasta:
        info = MONITORINFO(cbSize=sizeof(MONITORINFO))
        monitor = MonitorFromWindow(GetForegroundWindow(), 1)
        if not user32.GetMonitorInfoW(w.HANDLE(monitor), byref(info)):
            raise RuntimeError("Nenhum monitor encontrado.")
        r = info.rcMonitor
        larg, alt = r.right - r.left, r.bottom - r.top
        l2 = min(1600, larg)
        a2 = max(1, round(alt * l2 / larg))
        tela = GetDC(None)
        memoria = CreateCompatibleDC(tela)
        bitmap = CreateCompatibleBitmap(tela, l2, a2)
        antigo = SelectObject(memoria, bitmap)
        try:
            SetStretchBltMode(memoria, 4)  # HALFTONE: reducao com boa qualidade
            ok = StretchBlt(memoria, 0, 0, l2, a2, tela, r.left, r.top, larg, alt, 0x00CC0020 | 0x40000000)
            if not ok:
                raise RuntimeError("O Windows nao permitiu o print. A tela pode estar bloqueada.")
            preto = all(GetPixel(memoria, x * l2 // 24, y * a2 // 14) == 0
                        for x in range(1, 24) for y in range(1, 14))
            SelectObject(memoria, antigo)
            if preto:
                raise RuntimeError("O print saiu todo preto. Se a tela nao estiver preta, mude o jogo "
                                   "para 'janela sem borda' nas opcoes de video.")
            caminho = os.path.join(pasta, "tela.jpg")
            salvar_jpeg(bitmap, caminho)
        finally:
            SelectObject(memoria, antigo)
            DeleteObject(bitmap)
            DeleteDC(memoria)
            ReleaseDC(None, tela)
        with open(caminho, "rb") as f:
            return b64encode(f.read()).decode(), "image/jpeg", l2, a2


def modo_jogo_ativo():
    return False


# ------------------------------------------------------------ contadores PDH

class PDH_VALOR(ctypes.Structure):
    _fields_ = [("CStatus", w.DWORD), ("doubleValue", c_double)]


class PDH_ITEM(ctypes.Structure):
    _fields_ = [("szName", c_wchar_p), ("valor", PDH_VALOR)]


declarar(pdh, "PdhOpenQueryW", w.DWORD, w.LPCWSTR, c_void_p, POINTER(w.HANDLE))
declarar(pdh, "PdhAddEnglishCounterW", w.DWORD, w.HANDLE, w.LPCWSTR, c_void_p, POINTER(w.HANDLE))
declarar(pdh, "PdhCollectQueryData", w.DWORD, w.HANDLE)
declarar(pdh, "PdhCloseQuery", w.DWORD, w.HANDLE)
declarar(pdh, "PdhGetFormattedCounterArrayW", w.DWORD, w.HANDLE, w.DWORD, POINTER(w.DWORD),
         POINTER(w.DWORD), c_void_p)


class Contadores:
    """Contadores do Windows; os de taxa precisam de duas coletas."""

    def __init__(self, **caminhos):
        self.consulta, self.itens = w.HANDLE(), {}
        if pdh.PdhOpenQueryW(None, None, byref(self.consulta)):
            return
        for nome, caminho in caminhos.items():
            contador = w.HANDLE()
            if not pdh.PdhAddEnglishCounterW(self.consulta, caminho, None, byref(contador)):
                self.itens[nome] = contador
        pdh.PdhCollectQueryData(self.consulta)

    def fechar(self):
        """{contador: {instancia: valor}} desde a abertura."""
        saida = {}
        if self.consulta:
            pdh.PdhCollectQueryData(self.consulta)
            for nome, contador in self.itens.items():
                saida[nome] = self._ler(contador)
            pdh.PdhCloseQuery(self.consulta)
        return saida

    @staticmethod
    def _ler(contador):
        tamanho, n = w.DWORD(0), w.DWORD(0)
        formato = 0x200 | 0x8000  # double, sem limitar a 100
        if pdh.PdhGetFormattedCounterArrayW(contador, formato, byref(tamanho), byref(n),
                                            None) != 0x800007D2:
            return {}
        buffer = ctypes.create_string_buffer(tamanho.value)
        if pdh.PdhGetFormattedCounterArrayW(contador, formato, byref(tamanho), byref(n), buffer):
            return {}
        itens = ctypes.cast(buffer, POINTER(PDH_ITEM))
        return {itens[i].szName: itens[i].valor.doubleValue for i in range(n.value)
                if itens[i].valor.CStatus in (0, 1)}


# ------------------------------------------------- MSI Afterburner (opcional)

def afterburner():
    """{sensor: valor} da memoria compartilhada do MSI Afterburner, se estiver aberto."""
    mapa = OpenFileMappingW(4, False, "MAHMSharedMemory")
    if not mapa:
        return {}
    base = MapViewOfFile(mapa, 4, 0, 0, 0)
    try:
        if not base:
            return {}
        sinal, _, cabeca, n, tam = struct.unpack("<5I", ctypes.string_at(base, 20))
        if sinal != 0x4D41484D or n > 1024 or not 1312 <= tam <= 65536:
            return {}
        saida = {}
        for i in range(n):
            item = ctypes.string_at(base + cabeca + i * tam, 1304)
            nome = item[:260].split(b"\0")[0].decode("latin-1")
            valor = struct.unpack_from("<f", item, 1300)[0]
            if nome and math.isfinite(valor) and abs(valor) < 1e30:
                saida[nome] = valor
        return saida
    finally:
        if base:
            UnmapViewOfFile(base)
        CloseHandle(mapa)


def temperatura_cpu():
    valor = afterburner().get("CPU temperature")
    return valor if valor and 0 < valor < 150 else None


def frequencia_cpu():
    valor = afterburner().get("CPU clock")
    return valor / 1000 if valor else None


def dica_sensores():
    if afterburner():
        return None
    return ("Dica: o Windows nao informa a temperatura da CPU nem o FPS. Com o MSI Afterburner e o "
            "RivaTuner abertos, e esses dois itens ativos no monitoramento, eles aparecem aqui.")


def motivo_sem_fps():
    if not afterburner():
        return "nao disponivel sem o MSI Afterburner aberto"
    return "nao disponivel (nenhum jogo na tela ou item Framerate desativado no Afterburner)"


def medir_fps(segundos):
    valores, fim = [], time.monotonic() + segundos
    while True:
        valor = afterburner().get("Framerate")
        if valor:
            valores.append(valor)
        if time.monotonic() >= fim or not valores:
            break
        time.sleep(0.5)
    return jogo_aberto(), (sum(valores) / len(valores) if valores else None), None


# ----------------------------------------------------------------------- GPU

class LUID(ctypes.Structure):
    _fields_ = [("baixo", w.DWORD), ("alto", w.LONG)]


class ADAPTADOR(ctypes.Structure):
    _fields_ = [("hAdapter", w.UINT), ("luid", LUID), ("fontes", w.ULONG), ("regioes", w.BOOL)]


class ENUMERAR(ctypes.Structure):
    _fields_ = [("n", w.ULONG), ("adaptadores", POINTER(ADAPTADOR))]


class CONSULTA(ctypes.Structure):
    _fields_ = [("hAdapter", w.UINT), ("tipo", w.UINT), ("dados", c_void_p), ("tamanho", w.UINT)]


class PERFDATA(ctypes.Structure):
    _fields_ = [("indice", c_uint32), ("mem_freq", c_uint64), ("mem_freq_max", c_uint64),
                ("mem_freq_oc", c_uint64), ("mem_banda", c_uint64), ("pcie_banda", c_uint64),
                ("ventoinha", w.ULONG), ("energia", w.ULONG), ("temperatura", w.ULONG),
                ("estado", ctypes.c_ubyte)]


class SEGMENTOS(ctypes.Structure):
    _fields_ = [("video", c_uint64), ("sistema", c_uint64), ("compartilhada", c_uint64)]


def adaptadores():
    """{luid: (temperatura, rpm, vram total)} pela mesma interface do Gerenciador de Tarefas."""
    saida = {}
    try:
        pedido = ENUMERAR(0, None)
        if gdi32.D3DKMTEnumAdapters2(byref(pedido)) or not pedido.n:
            return saida
        lista = (ADAPTADOR * pedido.n)()
        pedido.adaptadores = lista
        if gdi32.D3DKMTEnumAdapters2(byref(pedido)):
            return saida
    except AttributeError:
        return saida
    for i in range(pedido.n):
        a = lista[i]
        perf, seg = PERFDATA(), SEGMENTOS()
        ok_perf = not gdi32.D3DKMTQueryAdapterInfo(
            byref(CONSULTA(a.hAdapter, 62, ctypes.cast(byref(perf), c_void_p), sizeof(perf))))
        ok_seg = not gdi32.D3DKMTQueryAdapterInfo(
            byref(CONSULTA(a.hAdapter, 3, ctypes.cast(byref(seg), c_void_p), sizeof(seg))))
        graus = perf.temperatura / 10 if ok_perf and 0 < perf.temperatura < 1500 else None
        chave = f"luid_0x{a.luid.alto & 0xFFFFFFFF:08x}_0x{a.luid.baixo:08x}"
        saida[chave] = (graus, perf.ventoinha if ok_perf else 0,
                        seg.video / 2**30 if ok_seg and seg.video else None)
        gdi32.D3DKMTCloseAdapter(byref(w.UINT(a.hAdapter)))
    return saida


_ventoinhas = []


def ler_gpu():
    placas = adaptadores()
    c = Contadores(uso="\\GPU Engine(*)\\Utilization Percentage",
                   vram="\\GPU Adapter Memory(*)\\Dedicated Usage")
    time.sleep(0.5)
    lidos = c.fechar()
    vram, motores = {}, {}
    for nome, valor in lidos.get("vram", {}).items():
        achado = re.match(r"luid_0x\w+_0x[0-9a-f]+", nome.lower())
        if achado:
            vram[achado[0]] = vram.get(achado[0], 0) + valor
    for nome, valor in lidos.get("uso", {}).items():
        # "pid_1_luid_0x.._0x.._phys_0_eng_3_engtype_3D": soma os programas de cada motor
        achado = re.search(r"(luid_0x\w+?_0x[0-9a-f]+)_phys_\d+_eng_(\d+)", nome.lower())
        if achado:
            chave = achado[1], achado[2]
            motores[chave] = motores.get(chave, 0) + valor
    g = {}
    # Placa com mais memoria propria: a dedicada, quando ha tambem um chip integrado.
    alvo = max(placas, key=lambda k: (placas[k][2] or 0, vram.get(k, 0)), default=None)
    if alvo:
        graus, rpm, total = placas[alvo]
        usos = [v for (luid, _), v in motores.items() if luid == alvo]
        g = {"temp": graus, "vram_total": total, "uso": min(100, max(usos)) if usos else None,
             "vram": vram[alvo] / 2**30 if alvo in vram else None}
        _ventoinhas[:] = [rpm] if rpm else []
    if shutil.which("nvidia-smi"):
        try:
            r = subprocess.run(
                ["nvidia-smi", "--format=csv,noheader,nounits", "--query-gpu=utilization.gpu,"
                 "memory.used,memory.total,temperature.gpu,power.draw,clocks.gr"],
                capture_output=True, text=True, timeout=10, creationflags=SEM_JANELA)
            campos = r.stdout.splitlines()[0].split(",") if r.returncode == 0 else []
            for nome, campo, div in zip(("uso", "vram", "vram_total", "temp", "watts", "mhz"), campos,
                                        (1, 1024, 1024, 1, 1, 1)):
                try:
                    g[nome] = float(campo) / div
                except ValueError:
                    pass
        except (OSError, IndexError, subprocess.SubprocessError):
            pass
    return g


def ler_ventoinhas():
    return list(_ventoinhas)


# ------------------------------------------------------- CPU, memoria, bateria

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", w.DWORD), ("dwMemoryLoad", w.DWORD), ("total", c_uint64),
                ("livre", c_uint64), ("pag_total", c_uint64), ("pag_livre", c_uint64),
                ("virt_total", c_uint64), ("virt_livre", c_uint64), ("ext", c_uint64)]


class POWERSTATUS(ctypes.Structure):
    _fields_ = [("tomada", ctypes.c_ubyte), ("situacao", ctypes.c_ubyte), ("carga", ctypes.c_ubyte),
                ("economia", ctypes.c_ubyte), ("resta", w.DWORD), ("cheia", w.DWORD)]


def ler_memoria():
    m = MEMORYSTATUSEX(dwLength=sizeof(MEMORYSTATUSEX))
    if not kernel32.GlobalMemoryStatusEx(byref(m)):
        return {}
    return {"usada": (m.total - m.livre) / 2**30, "total": m.total / 2**30}


def tempos_cpu():
    ocioso, nucleo, usuario = (w.FILETIME() for _ in range(3))
    if not kernel32.GetSystemTimes(byref(ocioso), byref(nucleo), byref(usuario)):
        return 0, 0
    o, n, u = ((t.dwHighDateTime << 32) + t.dwLowDateTime for t in (ocioso, nucleo, usuario))
    return n + u, o  # o tempo do nucleo ja inclui o ocioso


def ler_baterias():
    p = POWERSTATUS()
    if not kernel32.GetSystemPowerStatus(byref(p)) or p.situacao in (128, 255) or p.carga > 100:
        return []
    return [(p.carga, "carregando" if p.situacao & 8 else
             "na tomada" if p.tomada == 1 else "descarregando")]


# ------------------------------------------------------------ Steam e discos

def registro_steam(nome):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as chave:
            return winreg.QueryValueEx(chave, nome)[0]
    except OSError:
        return None


def pasta_steam():
    return registro_steam("SteamPath") or r"C:\Program Files (x86)\Steam"


def jogo_aberto():
    return registro_steam("RunningAppID") or None


_letras = {}  # numero do disco -> nome mostrado


def iniciar_amostra_discos():
    d = "\\PhysicalDisk(*)\\"
    c = Contadores(livre=d + "% Idle Time", leitura=d + "Disk Read Bytes/sec",
                   escrita=d + "Disk Write Bytes/sec", espera_leitura=d + "Avg. Disk sec/Read",
                   espera_escrita=d + "Avg. Disk sec/Write")

    def terminar():
        lidos, saida = c.fechar(), {}
        for instancia in lidos.get("leitura", {}):
            achado = re.match(r"(\d+)\s*(.*)", instancia)
            if not achado:
                continue  # "_Total"
            nome = f"Disco {achado[1]}" + (f" ({achado[2].strip()})" if achado[2].strip() else "")
            _letras[int(achado[1])] = nome
            v = {k: lidos.get(k, {}).get(instancia) for k in
                 ("livre", "leitura", "escrita", "espera_leitura", "espera_escrita")}
            saida[nome] = {
                "ocupado": min(100, max(0, 100 - v["livre"])) if v["livre"] is not None else 0,
                "leitura": (v["leitura"] or 0) / 1e6, "escrita": (v["escrita"] or 0) / 1e6,
                "espera_leitura": v["espera_leitura"] * 1000 if v["espera_leitura"] else None,
                "espera_escrita": v["espera_escrita"] * 1000 if v["espera_escrita"] else None}
        return saida
    return terminar


def consultar_disco(caminho, codigo, entrada=b"", saida=1024):
    """Consulta sem pedir acesso de leitura, que exigiria administrador."""
    h = CreateFileW(caminho, 0, 3, None, 3, 0, None)
    if h == INVALIDO:
        return None
    try:
        buffer, n = ctypes.create_string_buffer(saida), w.DWORD()
        if DeviceIoControl(h, codigo, entrada or None, len(entrada), buffer, saida, byref(n), None):
            return buffer.raw[:n.value]
        return None
    finally:
        CloseHandle(h)


def propriedade_disco(nome, propriedade):
    numero = re.match(r"Disco (\d+)", nome)
    return numero and consultar_disco(rf"\\.\PhysicalDrive{numero[1]}", 0x2D1400,
                                      struct.pack("<III", propriedade, 0, 0))


def descrever_disco(nome):
    dados = propriedade_disco(nome, 0)  # StorageDeviceProperty
    modelo, barramento = "", 0
    if dados and len(dados) >= 32:
        produto, barramento = struct.unpack_from("<I", dados, 16)[0], struct.unpack_from("<I", dados, 28)[0]
        if 0 < produto < len(dados):
            modelo = dados[produto:].split(b"\0")[0].decode("latin-1").strip()
    busca = propriedade_disco(nome, 7)  # StorageDeviceSeekPenaltyProperty
    if barramento == 17:
        tipo = "SSD NVMe"
    elif barramento == 12:
        tipo = "cartao SD"
    elif busca and len(busca) >= 9:
        tipo = "HD" if busca[8] else "SSD"
    else:
        tipo = "tipo nao informado"
    if barramento == 7:
        tipo += " via USB"
    return f"{nome}: {tipo}" + (f", {modelo}" if modelo else "")


def temperatura_disco(nome):
    dados = propriedade_disco(nome, 52)  # StorageDeviceTemperatureProperty
    if not dados or len(dados) < 28 or not struct.unpack_from("<H", dados, 12)[0]:
        return None
    graus = struct.unpack_from("<h", dados, 26)[0]
    return graus if 0 < graus < 120 else None


def conexao_disco(_nome):
    return None


def disco_da_pasta(pasta):
    letra = os.path.splitdrive(os.path.realpath(pasta))[0]
    if not re.fullmatch(r"[A-Za-z]:", letra):
        return None
    dados = consultar_disco(rf"\\.\{letra}", 0x2D1080)  # IOCTL_STORAGE_GET_DEVICE_NUMBER
    if not dados or len(dados) < 8:
        return None
    numero = struct.unpack_from("<I", dados, 4)[0]
    return _letras.get(numero, f"Disco {numero}")


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("interno", c_void_p), ("interno_alto", c_void_p), ("baixo", w.DWORD),
                ("alto", w.DWORD), ("evento", w.HANDLE)]


def abrir_sem_cache(arquivo):
    h = CreateFileW(arquivo, 0x80000000, 7, None, 3, 0x20000000, None)  # FILE_FLAG_NO_BUFFERING
    if h == INVALIDO:
        raise ctypes.WinError(ctypes.get_last_error())

    def ler(visao, pos):
        n, onde = w.DWORD(), OVERLAPPED(baixo=pos & 0xFFFFFFFF, alto=pos >> 32)
        destino = (ctypes.c_char * len(visao)).from_buffer(visao)
        try:
            if not ReadFile(h, destino, len(visao), byref(n), byref(onde)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            del destino
        return n.value
    return ler, lambda: CloseHandle(h)


# ------------------------------------------------------------ alerta e inicio

def tocar_alerta():
    try:
        for _ in range(3):
            winsound.Beep(880, 200)
            time.sleep(0.1)
        return True
    except RuntimeError:
        return False


def preparar():
    """O pythonw nao tem terminal: manda mensagens para um arquivo e le a chave."""
    sys.stdout = sys.stderr = open(os.path.join(PASTA, "servidor.log"), "w", buffering=1,
                                   encoding="utf-8")
    with open(os.path.join(PASTA, "chave.env"), encoding="ascii") as f:
        return f.read().strip().partition("=")[2]


def ao_iniciar(marca):
    with open(os.path.join(PASTA, "servidor.pid"), "w") as f:
        f.write(str(os.getpid()))
    threading.Thread(target=procurar_atualizacao, args=(marca,), daemon=True).start()


def procurar_atualizacao(marca):
    """Uma vez por dia, fora de sessao de jogo, e so com a opcao ligada."""
    controle = os.path.join(PASTA, "ultima-busca")
    while True:
        time.sleep(600)
        try:
            if os.path.exists(os.path.join(PASTA, "autoupdate.desligado")):
                continue
            agora = time.time()
            if os.path.exists(controle) and agora - os.path.getmtime(controle) < 86400:
                continue
            if os.path.exists(marca) and agora - os.path.getmtime(marca) < 7200:
                continue
            with open(controle, "w"):
                pass
            subprocess.Popen([sys.executable, os.path.join(PASTA, "gerenciar.py"), "atualizar-auto"],
                             creationflags=0x8 | 0x200, close_fds=True, cwd=PASTA)
        except OSError as e:
            print("falha ao procurar atualizacao:", e, flush=True)
