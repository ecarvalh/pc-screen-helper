"""Roda no Windows, com o Python instalado pelo instalar.ps1."""
import base64, ctypes, io, json, mmap, os, struct, sys, time, urllib.request, urllib.error, zipfile
PASTA = os.path.join(os.environ["LOCALAPPDATA"], "PCScreenHelper")
sys.path.insert(0, PASTA)
import gerenciar as g

def pedir(metodo, chave=None, **params):
    corpo = json.dumps({"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}).encode()
    r = urllib.request.Request("http://127.0.0.1:8765/mcp", corpo, {"Authorization": "Bearer " + (chave or g.ler("chave.env").partition("=")[2])})
    return json.load(urllib.request.urlopen(r, timeout=60))["result"]

def usar(nome, **args):
    r = pedir("tools/call", name=nome, arguments=args)
    print(f"\n=== {nome} {args} erro={r.get('isError', False)}")
    for c in r["content"]:
        print(c.get("text", f"[{c['type']} {len(c.get('data', ''))}]"))
    return r

try:
    pedir("ping", chave="errada"); raise SystemExit("aceitou chave errada")
except urllib.error.HTTPError as e:
    assert e.code == 401
print(pedir("initialize")["serverInfo"], [t["name"] for t in pedir("tools/list")["tools"]])
usar("iniciar_sessao")
r = usar("tirar_print")
if not r.get("isError"):
    jpg = base64.b64decode(r["content"][0]["data"]); assert jpg[:2] == b"\xff\xd8" and len(jpg) > 2000
    open("print.jpg", "wb").write(jpg)
else:
    assert "preto" in r["content"][0]["text"], "falha inesperada no print"
t = usar("ver_desempenho")["content"][0]["text"]
assert "Memoria RAM" in t and "uso nao disponivel" not in t.split("CPU:")[1].split("\n")[0] and "Afterburner" in t
# biblioteca Steam de mentira, para o teste de leitura
import winreg
raiz = os.path.join(os.environ["RUNNER_TEMP"], "steam"); jogo = os.path.join(raiz, "steamapps", "common", "Jogo")
os.makedirs(jogo); open(os.path.join(jogo, "d.bin"), "wb").write(os.urandom(100_000_000))
open(os.path.join(raiz, "steamapps", "appmanifest_77.acf"), "w").write('"name"\t"Jogo Teste"\n"installdir"\t"Jogo"')
with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
    winreg.SetValueEx(k, "SteamPath", 0, winreg.REG_SZ, raiz.replace("\\", "/")); winreg.SetValueEx(k, "RunningAppID", 0, winreg.REG_DWORD, 77)
t = usar("ver_armazenamento", segundos=2, testar_leitura=True)["content"][0]["text"]
assert "Jogo Teste, instalado em Disco" in t and "MB/s em ordem" in t and "(disco do jogo)" in t
t = usar("definir_limites", cpu=85, ram=99)["content"][0]["text"]; assert "nao informa" in t
# Afterburner de mentira, com o mesmo nome e formato
tam = 1324; m = mmap.mmap(-1, 4096 * 4, "MAHMSharedMemory"); itens = [("CPU temperature", 91.0), ("Framerate", 58.5), ("CPU clock", 4500.0), ("Framerate Max", 3.4e38)]
m.write(struct.pack("<8I", 0x4D41484D, 0x20000, 32, len(itens), tam, 0, 0, 0))
for nome, valor in itens:
    m.write(nome.encode().ljust(1300, b"\0") + struct.pack("<f", valor) + bytes(tam - 1304))
t = usar("ver_desempenho")["content"][0]["text"]; assert "temperatura 91 C" in t and "FPS: 58" in t and "4.5 GHz" in t
time.sleep(40)
t = usar("encerrar_sessao"); assert any("Temperatura da CPU em 91 C" in c["text"] for c in t["content"])
usar("definir_limites", cpu=0, ram=0); m.close()

# atualizacao: normal, defeituosa (volta atras), pacote com caminho malicioso
base = {n: open(os.path.join(PASTA, n), "rb").read() for n in os.listdir(PASTA) if g.NOME_VALIDO.fullmatch(n)}
atual = g.ler("VERSAO"); chave = g.ler("chave.env"); g.gravar("repo.txt", "dono/jogo")
def publicar(v, **troca):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, c in {**base, "VERSAO": v.encode(), **troca}.items(): z.writestr(g.INTERNO + n, c)
    g.baixar = lambda url, lim: v.encode() if url.endswith("VERSAO") else b.getvalue()
publicar("99.1"); g.atualizar(); assert g.versao_no_ar() == "99.1"
g.atualizar()
for v, troca in (("99.2", {"servidor_print.py": b"raise SystemExit(1)"}), ("99.3", {"../fora.py": b""}), ("99.4", {"servidor_print.py": b"def ("})):
    publicar(v, **troca)
    try: g.atualizar(); raise SystemExit("aceitou " + v)
    except (g.Falha, SyntaxError) as e: print("recusada:", e)
    assert g.versao_no_ar() == "99.1" and g.ler("VERSAO") == "99.1"
assert g.ler("chave.env") == chave
publicar(atual); g.trocar({"VERSAO": atual.encode()})
# duas copias nao dividem a porta
import subprocess
p = subprocess.run([os.path.join(PASTA, "python", "python.exe"), os.path.join(PASTA, "servidor_print.py")], timeout=20)
assert p.returncode != 0
# funnel: nao mexe em quem ja publica outra coisa
assert g.destinos_publicados({"Web": {"a:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}) == ["http://127.0.0.1:3000"]
print("\nTUDO CERTO")
