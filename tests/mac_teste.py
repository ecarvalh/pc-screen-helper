"""Simula o macOS (launchd, screencapture, Tailscale...) para testar a versao de Mac em Linux com Pillow."""
import json, os, plistlib, re, shutil, signal, site, subprocess, sys, tempfile, time, urllib.error, urllib.request, zipfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp(prefix="psh-mac-"); BIN, CASA, PACOTE = T + "/bin", T + "/casa com espaco", T + "/pc-screen-helper-mac"
INST = CASA + "/Library/Application Support/PCScreenHelper"; JOGOS = CASA + "/Library/Application Support/Steam/steamapps"
for d in (BIN, PACOTE, INST + "/python/bin", JOGOS + "/common/Divinity Original Sin 2", T + "/publicado", T + "/agentes"): os.makedirs(d)
def cmd(nome, corpo, pasta=BIN):
    with open(f"{pasta}/{nome}", "w") as f: f.write(corpo)
    os.chmod(f"{pasta}/{nome}", 0o755)
def est(nome, valor=""):
    with open(f"{T}/{nome}", "w") as f: f.write(valor)
def lido(caminho):
    with open(caminho) as f: return f.read()
open(JOGOS + "/appmanifest_435150.acf", "w").write('"name"\t"Divinity: Original Sin 2"\n"installdir"\t"Divinity Original Sin 2"')
# O Python do Mac nao roda aqui: um atalho usa o do sistema e finge ser macOS so no servidor.
cmd("python3.13", f'''#!/bin/bash
case "$*" in *servidor_print.py) exec {sys.executable} -u -c "import subprocess,sys,runpy; sys.platform='darwin'; sys.path.insert(0,'{INST}'); runpy.run_path('{INST}/servidor_print.py', run_name='__main__')";; esac
exec {sys.executable} "$@"''', INST + "/python/bin")
cmd("tailscaled", f"#!/bin/bash\nexec {sys.executable} -c \"import socket,time; s=socket.socket(socket.AF_UNIX); s.bind('{INST}/ts.sock'); time.sleep(999)\"", INST)
cmd("tailscale", f'#!/bin/bash\necho "$*" >> {T}/ts\ncase "$*" in *json*) echo \'{{"Self":{{"DNSName":"pc-screen-helper-mac.exemplo.ts.net."}}}}\';; esac', INST)
cmd("launchctl", f'''#!{sys.executable}
import os, plistlib, signal, subprocess, sys
a = sys.argv[1:]; nome = a[1].split("/")[-1] if a[0] != "bootstrap" else ""
pid = "{T}/agentes/" + nome
if a[0] == "bootstrap":
    p = plistlib.load(open(a[2], "rb")); out = open(p["StandardOutPath"], "a")
    f = subprocess.Popen(p["ProgramArguments"], stdout=out, stderr=out, start_new_session=True) if p.get("RunAtLoad") else None
    open("{T}/agentes/" + p["Label"], "w").write(str(f.pid if f else 0))
elif a[0] == "bootout":
    n = int(open(pid).read()); os.unlink(pid)
    try: n and os.killpg(n, signal.SIGTERM)
    except ProcessLookupError: pass
elif a[0] == "print": sys.exit(not os.path.exists(pid))
''')
cmd("uname", "#!/bin/sh\necho arm64"); cmd("sw_vers", "#!/bin/sh\necho 26.2"); cmd("lsof", "#!/bin/sh\nexit 1"); cmd("open", f'#!/bin/sh\necho "$*" >> {T}/abertos; echo 1 > {T}/permitido')
cmd("shasum", '#!/bin/sh\nsha256sum "$3"'); cmd("afplay", f"#!/bin/sh\necho x >> {T}/sons")
cmd("screencapture", f'''#!{sys.executable}
import sys
from PIL import Image
open("{T}/args", "w").write(" ".join(sys.argv[1:]))
if open("{T}/permitido").read().strip() != "1": sys.exit("could not create image from display")
Image.effect_noise((2408, 1506) if "-l" not in sys.argv else (1200, 750), 60).convert("RGB").save(sys.argv[-1], quality=95)''')
cmd("sips", f'''#!{sys.executable}
import sys
from PIL import Image
a = sys.argv[1:]
if "-g" in a: w, h = Image.open(a[-1]).size; print(f"  pixelWidth: {{w}}\\n  pixelHeight: {{h}}"); sys.exit()
im = Image.open(a[-3])
if "-Z" in a: k = int(a[a.index("-Z") + 1]) / max(im.size); im = im.resize((round(im.width * k), round(im.height * k)))
im.save(a[-1], quality=80)''')
cmd("ps", f'''#!/bin/sh
[ "$*" = "-axww -o pid= -o rss= -o comm=" ] || exit 1
echo "  1 900 /sbin/launchd"
[ -s {T}/jogo ] && printf '%s\\n' " 811 500 {JOGOS}/common/Divinity Original Sin 2/Aux.app/Contents/MacOS/aux" " 812 4100000 {JOGOS}/common/Divinity Original Sin 2/Divinity.app/Contents/MacOS/Divinity"
exit 0''')
cmd("osascript", f'''#!/bin/sh
case "$*" in *thermalState*) echo 1;; *CGWindowList*811,\\ 812*) cat {T}/janelas;; *notification*) echo "$*" >> {T}/notas;; *) exit 1;; esac''')
cmd("vm_stat", "#!/bin/sh\necho '(page size of 16384 bytes)\nPages wired down: 90000.\nPages purgeable: 5000.\nAnonymous pages: 200000.\nPages occupied by compressor: 60000.'")
cmd("sysctl", "#!/bin/sh\ncase \"$*\" in *memsize*) echo 8589934592;; *) echo 'total = 2048.00M  used = 1536.00M  free = 512.00M';; esac")
cmd("pmset", "#!/bin/sh\necho \"Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1) 68%; discharging; 3:10 remaining\"")
cmd("diskutil", "#!/bin/sh\necho '<plist version=\"1.0\"><dict><key>SolidState</key><true/><key>MediaName</key><string>APPLE SSD</string><key>TotalSize</key><integer>251000193024</integer><key>APFSPhysicalStores</key><array><dict><key>APFSPhysicalStore</key><string>disk0s2</string></dict></array></dict></plist>'")
cmd("df", "#!/bin/sh\necho 'Filesystem 512-blocks Used Available Capacity Mounted on\n/dev/disk3s5 1 1 1 1% /System/Volumes/Data'")
cmd("ioreg", f'''#!/bin/sh
case "$*" in *IOAccelerator*) echo '"PerformanceStatistics" = {{"Device Utilization %"=71}}';; *) n=$(cat {T}/n); n=$((n+1)); echo $n > {T}/n
echo "+-o IOBlockStorageDriver  <class>
 \\"Statistics\\" = {{\\"Operations (Read)\\"=$((n*100)),\\"Bytes (Read)\\"=$((n*200000000)),\\"Total Time (Read)\\"=$((n*50000000))}}
 +-o APPLE SSD Media
 \\"BSD Name\\" = \\"disk0\\"";; esac''')
cmd("curl", f'''#!/bin/bash
for u; do :; done; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; cp "{T}/publicado/$(basename "$u")" "$o" 2>/dev/null || exit 22''')
for n, v in (("jogo", "1"), ("permitido", "0"), ("n", "0"), ("janelas", "[[7,6000],[4242,900000]]"), ("abertos", ""), ("ts", "")): est(n, v)
AMB = dict(os.environ, HOME=CASA, PATH=BIN + ":" + os.environ["PATH"], PSH_INTERVALO="1", PYTHONUSERBASE=site.getuserbase())  # o HOME falso esconderia o Pillow
for f in ("servidor_print.py", "VERSAO", "repo.txt", *("mac/" + x for x in os.listdir(RAIZ + "/mac") if not x.startswith("__"))): shutil.copy(f"{RAIZ}/{f}", PACOTE)
def sh(*args, falha=False, onde=None):
    r = subprocess.run(["bash", (onde or INST) + "/print.sh", *args], env=AMB, input="\n", capture_output=True, text=True, timeout=120)
    print(f"\n$ print.sh {' '.join(args)} -> {r.returncode}\n{re.sub('Bearer .*', 'Bearer ***', r.stdout)}{r.stderr[-1500:]}"); assert (r.returncode != 0) == falha; return r.stdout
def pedir(metodo, chave=None, **params):
    chave = chave or lido(INST + "/chave.env").strip().partition("=")[2]
    r = urllib.request.Request("http://127.0.0.1:8765/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}).encode(), {"Authorization": "Bearer " + chave})
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=60))["result"]
def usar(nome, **args):
    r = pedir("tools/call", name=nome, arguments=args); t = "\n".join(c.get("text", "[imagem]") for c in r["content"]); print(f"\n=== {nome} {args}\n{t[:1500]}"); return t
def publicar(v, **troca):
    with zipfile.ZipFile(T + "/publicado/pc-screen-helper-mac.zip", "w") as z:
        for n in os.listdir(PACOTE): z.writestr("pc-screen-helper-mac/" + n, troca.get(n, v if n == "VERSAO" else lido(f"{PACOTE}/{n}")))
    est("publicado/VERSAO", v)
try:
    s = sh("instalar", onde=PACOTE)
    assert "Print: ERRO" in s and "Print: funcionando" in s and "Privacy_ScreenCapture" in lido(T + "/abertos") and "https://pc-screen-helper-mac.exemplo.ts.net/mcp" in s
    ts = lido(T + "/ts"); assert "funnel --bg 8765" in ts and "--accept-dns=false" in ts
    chave = lido(INST + "/chave.env"); assert re.fullmatch(r"PRINT_CHAVE=[0-9a-f]{64}\n", chave) and os.stat(INST + "/chave.env").st_mode & 0o77 == 0
    for p in os.listdir(CASA + "/Library/LaunchAgents"): assert chave.strip()[12:] not in lido(f"{CASA}/Library/LaunchAgents/{p}")
    p = plistlib.load(open(CASA + "/Library/LaunchAgents/com.pcscreenhelper.tela.plist", "rb")); assert p["RunAtLoad"] and p["ProgramArguments"][0] == INST + "/python/bin/python3.13"
    try: pedir("ping", chave="errada"); sys.exit("aceitou chave errada")
    except urllib.error.HTTPError as e: assert e.code == 401
    usar("iniciar_sessao"); assert "[imagem]" in usar("tirar_print") and "-l 4242" in lido(T + "/args")
    est("janelas", "[]"); assert "[imagem]" in usar("tirar_print") and "-m" in lido(T + "/args"); assert "nao tem janela" in lido(INST + "/servidor.log")
    t = usar("ver_desempenho")
    for x in ("Divinity: Original Sin 2 (AppID 435150)", "uso 71%", "Memoria RAM: 5.3 de 8.0 GB; swap 1.5 de 2.0 GB", "Aquecimento do Mac: um pouco quente", "Bateria: 68% (descarregando)"): assert x in t, x
    t = usar("ver_armazenamento", segundos=1); assert "instalado em disk0" in t and "disk0: SSD, APPLE SSD, 251 GB (disco do jogo)" in t and "espera por leitura 0.5 ms" in t
    usar("definir_limites", ram=60); time.sleep(6); assert "Uso da memoria RAM em 66%" in usar("definir_limites", ram=0)
    assert "Uso da memoria" in lido(T + "/notas"); assert "Prints enviados: 2" in usar("encerrar_sessao")
    sh("status"); sh("desligar"); sh("ligar"); sh("reiniciar"); sh("autoupdate", "desligar"); sh("autoupdate", "ligar")
    sh("atualizar", falha=True); atual = lido(INST + "/VERSAO").strip()
    publicar("99.1"); sh("atualizar"); assert pedir("initialize")["serverInfo"]["version"] == "99.1"; sh("atualizar")
    publicar("99.2", **{"servidor_print.py": "raise SystemExit(1)"}); sh("atualizar", falha=True); assert pedir("initialize")["serverInfo"]["version"] == "99.1"
    publicar("99.3", **{"servidor_print.py": "def ("}); sh("atualizar", falha=True); est("publicado/VERSAO", "99.4"); os.unlink(T + "/publicado/pc-screen-helper-mac.zip"); assert "ainda nao tem pacote para Mac" in sh("atualizar", falha=True)
    assert lido(INST + "/VERSAO") == "99.1" and lido(INST + "/chave.env") == chave
    sh("instalar", onde=PACOTE); assert lido(INST + "/chave.env") == chave and lido(INST + "/VERSAO").strip() == atual
    sh("remover"); assert not os.path.exists(INST) and not os.listdir(CASA + "/Library/LaunchAgents") and not os.listdir(T + "/agentes")
    print("\nTUDO CERTO")
finally:
    for a in os.listdir(T + "/agentes"):
        try: int(lido(f"{T}/agentes/{a}")) and os.killpg(int(lido(f"{T}/agentes/{a}")), signal.SIGTERM)
        except ProcessLookupError: pass
    shutil.rmtree(T)
