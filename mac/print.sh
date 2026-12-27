#!/bin/bash
# PC Screen Helper no Mac. Mesmos comandos do SteamOS; aqui os servicos sao do launchd.
# Uso: bash print.sh instalar | atualizar | autoupdate ligar/desligar | repo dono/nome
#                     ligar | desligar | reiniciar | testar | dados | status | remover
set -euo pipefail
umask 077
AQUI="$(cd "$(dirname "$0")" && pwd)"
PASTA="${HOME:?}/Library/Application Support/PCScreenHelper"
AGENTES="${HOME:?}/Library/LaunchAgents"
DOMINIO="gui/$(id -u)"
TELA=com.pcscreenhelper.tela; TUNEL=com.pcscreenhelper.tunel; ATUALIZA=com.pcscreenhelper.atualiza
ARQUIVOS=(servidor_print.py plataforma_mac.py print.sh VERSAO LEIA-ME.md)
PACOTE=pc-screen-helper-mac.zip; INTERNO=pc-screen-helper-mac
PY="$PASTA/python/bin/python3.13"
# Baixados uma vez, na instalacao, e conferidos por estas impressoes digitais.
PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.13.18%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
PYTHON_SHA=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8
TS_VERSAO=1.106.7   # pacotes do Homebrew, compilados do codigo oficial
TS_SHA_27=4adb294560d845e9885dae9e132056e641f254e2301ada556da110446152c647
TS_SHA_26=95fc034974089609b651537758bde0874a4afe3b397352aaa89cd2c400c3d51b
TS_SHA_15=b52ac0f4713fe7d1c95e6d3528cc366194989803a58f794715c3507650aafec9

ts() { "$PASTA/tailscale" --socket="$PASTA/ts.sock" "$@"; }

pasta_temporaria() { tmp="$(mktemp -d)"; trap 'rm -rf "${tmp:?}"' EXIT; }

baixar() {  # url sha destino [cabecalho]
  curl -fL --proto '=https' --retry 2 -o "$3" ${4:+-H "$4"} "$1"
  [ "$(shasum -a 256 "$3" | cut -d' ' -f1)" = "$2" ] || { echo "O arquivo baixado nao confere com o original."; exit 1; }
}

dados() {
  local nome
  nome="$(ts status --json | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
  echo
  echo "Nome do conector: PC Screen Helper - Mac"
  echo "URL do conector:  https://$nome/mcp"
  echo "Cabecalho:        Authorization"
  echo "Valor:            Bearer $(sed 's/^PRINT_CHAVE=//' "$PASTA/chave.env")"
  echo
}

# Troca por mv: o print.sh pode estar em execucao enquanto e substituido.
copiar() {
  local f
  for f in "${ARQUIVOS[@]}"; do
    cp "$1/$f" "$2/.$f.novo"
    mv -f "$2/.$f.novo" "$2/$f"
  done
}

agente() {  # nome registro chaves-extras argumentos...
  local nome="$1" registro="$2" extras="$3" a; shift 3
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo "<plist version=\"1.0\"><dict><key>Label</key><string>$nome</string><key>ProgramArguments</key><array>"
    for a in "$@"; do echo "<string>$(printf '%s' "$a" | sed 's/&/\&amp;/g;s/</\&lt;/g')</string>"; done
    echo "</array><key>StandardOutPath</key><string>$PASTA/$registro</string>"
    echo "<key>StandardErrorPath</key><string>$PASTA/$registro</string>$extras</dict></plist>"
  } > "$AGENTES/$nome.plist"
}

agentes() {
  mkdir -p "$AGENTES"
  local sempre='<key>RunAtLoad</key><true/><key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict><key>ProcessType</key><string>Interactive</string>'
  agente $TELA servidor.log "$sempre" "$PY" -u "$PASTA/servidor_print.py"
  # Tailscale so para este servico: sem interface de rede, sem administrador e sem mexer em outra VPN.
  agente $TUNEL tunel.log "$sempre" "$PASTA/tailscaled" --tun=userspace-networking \
    "--statedir=$PASTA/ts" "--socket=$PASTA/ts.sock" --port=0
  agente $ATUALIZA atualizacao.log '<key>StartCalendarInterval</key><dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>17</integer></dict>' \
    /bin/bash "$PASTA/print.sh" atualizar-auto
}

carregado() { launchctl print "$DOMINIO/$1" >/dev/null 2>&1; }

parar() {
  carregado "$1" || return 0
  launchctl bootout "$DOMINIO/$1" 2>/dev/null || true
  for _ in $(seq 20); do carregado "$1" || return 0; sleep 0.5; done
}

iniciar() {
  parar "$1"
  launchctl enable "$DOMINIO/$1"
  : > "$PASTA/$2"  # registro novo a cada inicio
  launchctl bootstrap "$DOMINIO" "$AGENTES/$1.plist"
}

aplicar() { agentes; iniciar $TELA servidor.log; }

chamar() {  # metodo parametros-json: imprime a resposta do servico local
  "$PY" - "$PASTA" "$1" "$2" <<'PY'
import json, sys, urllib.request
pasta, metodo, params = sys.argv[1:]
chave = open(pasta + "/chave.env").read().strip().split("=", 1)[1]
corpo = {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": json.loads(params)}
pedido = urllib.request.Request("http://127.0.0.1:8765/mcp", json.dumps(corpo).encode(), {"Authorization": "Bearer " + chave})
r = json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(pedido, timeout=60))["result"]
if metodo == "initialize":
    print(r["serverInfo"]["version"])
else:
    c = r["content"][0]
    print("ERRO: " + c["text"] if r.get("isError") else "ok" if c["type"] == "image" else c["text"])
PY
}

saudavel() {
  for _ in $(seq 20); do
    [ "$(chamar initialize '{}' 2>/dev/null)" = "$1" ] && return 0
    sleep 1
  done
  return 1
}

testar() {
  local r; r="$(chamar tools/call '{"name":"tirar_print"}')"
  chamar tools/call '{"name":"encerrar_sessao"}' >/dev/null  # o teste nao conta como sessao
  if [ "$r" = ok ]; then echo "Print: funcionando."; else echo "Print: $r"; return 1; fi
}

definir_repo() {
  [[ "${1:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "Use: bash print.sh repo dono/nome"; exit 1; }
  [ -d "$PASTA" ] || { echo "Instale primeiro."; exit 1; }
  echo "$1" > "$PASTA/repo.txt"; echo "Atualizacoes virao de github.com/$1"
}

atualizar() {
  local auto="${1:-}" repo base atual nova
  [ -s "$PASTA/VERSAO" ] || { echo "Instale primeiro: bash print.sh instalar"; exit 1; }
  [ -s "$PASTA/repo.txt" ] || { echo "Nenhum repositorio de atualizacao definido."; exit 1; }
  repo="$(cat "$PASTA/repo.txt")"
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "Repositorio invalido."; exit 1; }
  if [ "$auto" = auto ] && [ -n "$(find "$PASTA/print-da-tela.ativo" -mmin -120 2>/dev/null)" ]; then
    echo "Sessao de jogo em andamento; fica para a proxima."; exit 0
  fi
  pasta_temporaria
  base="https://github.com/$repo/releases/latest/download"
  curl -fsSL --proto '=https' --max-time 30 -o "$tmp/VERSAO" "$base/VERSAO" || { echo "Nao consegui consultar a versao."; exit 1; }
  atual="$(cat "$PASTA/VERSAO")"; nova="$(head -c 20 "$tmp/VERSAO" | tr -d '[:space:]')"
  [[ "$nova" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || { echo "Versao publicada invalida."; exit 1; }
  if [ "$(printf '%s\n' "$atual" "$nova" | sort -V | tail -1)" = "$atual" ]; then
    echo "Voce ja esta na versao mais recente ($atual)."; exit 0
  fi
  echo "Atualizando de $atual para $nova..."
  curl -fsSL --proto '=https' --max-time 120 --max-filesize 5000000 -o "$tmp/p.zip" "$base/$PACOTE" || {
    echo "A versao $nova ainda nao tem pacote para Mac."; exit 1; }
  mkdir "$tmp/novo" "$tmp/antigo"
  # Extrai somente os arquivos esperados, sem usar os caminhos do zip.
  "$PY" -I - "$tmp/p.zip" "$tmp/novo" $INTERNO "${ARQUIVOS[@]}" <<'PY'
import sys, zipfile
pacote, destino, interno, *nomes = sys.argv[1:]
with zipfile.ZipFile(pacote) as z:
    for nome in nomes:
        info = z.getinfo(interno + "/" + nome)
        if info.file_size > 1_000_000:
            sys.exit("arquivo grande demais: " + nome)
        dados = z.read(info)
        if nome.endswith(".py"):
            compile(dados, nome, "exec")
        with open(destino + "/" + nome, "wb") as f:
            f.write(dados)
PY
  bash -n "$tmp/novo/print.sh"
  [ "$(tr -d '[:space:]' < "$tmp/novo/VERSAO")" = "$nova" ] || { echo "Pacote nao confere com a versao."; exit 1; }
  copiar "$PASTA" "$tmp/antigo"
  copiar "$tmp/novo" "$PASTA"
  if bash "$PASTA/print.sh" aplicar && saudavel "$nova"; then
    echo "Atualizado para $nova."
  else
    echo "A versao $nova falhou; voltando para $atual."
    copiar "$tmp/antigo" "$PASTA"; bash "$PASTA/print.sh" aplicar; saudavel "$atual" || true; exit 1
  fi
}

instalar() {
  local mac sha
  [ "$(uname -m)" = arm64 ] || { echo "Por enquanto, so em Macs com chip da Apple."; exit 1; }
  mac="$(sw_vers -productVersion | cut -d. -f1)"
  [ "$mac" -ge 15 ] || { echo "E preciso macOS 15 ou mais novo."; exit 1; }
  if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1 && ! carregado $TELA; then
    echo "Outro programa ja usa a porta 8765. Feche-o e tente de novo."; exit 1
  fi
  mkdir -p "$PASTA"
  if [ "$AQUI" != "$PASTA" ]; then
    copiar "$AQUI" "$PASTA"
    if [ -s "$AQUI/repo.txt" ]; then cp "$AQUI/repo.txt" "$PASTA/repo.txt"; fi
  fi
  pasta_temporaria
  if [ ! -x "$PY" ]; then
    echo "Baixando o Python portatil..."
    baixar "$PYTHON_URL" $PYTHON_SHA "$tmp/py.tgz"
    tar -xzf "$tmp/py.tgz" -C "$PASTA"
  fi
  if [ ! -x "$PASTA/tailscaled" ]; then
    echo "Baixando o Tailscale $TS_VERSAO..."
    case "$mac" in 15) sha=$TS_SHA_15 ;; 26) sha=$TS_SHA_26 ;; *) sha=$TS_SHA_27 ;; esac
    baixar "https://ghcr.io/v2/homebrew/core/tailscale/blobs/sha256:$sha" $sha "$tmp/ts.tgz" "Authorization: Bearer QQ=="
    tar -xzf "$tmp/ts.tgz" -C "$tmp"
    install -m 700 "$tmp/tailscale/$TS_VERSAO/bin/tailscale" "$tmp/tailscale/$TS_VERSAO/bin/tailscaled" "$PASTA/"
  fi
  [ -s "$PASTA/chave.env" ] || "$PY" -c 'import secrets; print("PRINT_CHAVE="+secrets.token_hex(32))' > "$PASTA/chave.env"
  agentes
  iniciar $TELA servidor.log
  saudavel "$(cat "$PASTA/VERSAO")" || { echo "O servico nao iniciou:"; tail -15 "$PASTA/servidor.log"; exit 1; }
  echo "Servico no ar. Ele vai ligar sozinho quando voce entrar no Mac."
  iniciar $ATUALIZA atualizacao.log
  if ! testar; then
    echo
    echo "Vou abrir os Ajustes. Em 'Gravacao de Tela e Audio do Sistema', ligue 'python3.13'."
    echo "Se ele nao estiver na lista, clique em +, aperte Cmd+Shift+G e cole:"
    echo "$PY"
    open "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture" || true
    read -r -p "Depois de ligar, volte aqui e aperte Enter. " _ || true
    iniciar $TELA servidor.log; saudavel "$(cat "$PASTA/VERSAO")" || true
    testar || echo "Vou continuar; depois rode: bash \"$PASTA/print.sh\" testar"
  fi
  iniciar $TUNEL tunel.log
  for _ in $(seq 40); do [ -S "$PASTA/ts.sock" ] && break; sleep 0.5; done
  [ -S "$PASTA/ts.sock" ] || { echo "O Tailscale nao iniciou:"; tail -15 "$PASTA/tunel.log"; exit 1; }
  echo
  echo "Se aparecer um link, segure Cmd e clique nele para entrar na sua conta Tailscale."
  ts up --hostname=pc-screen-helper-mac --accept-dns=false
  echo "Se aparecer outro link, abra para autorizar o Funnel (endereco publico)."
  ts funnel --bg 8765
  dados
}

remover() {
  ts funnel --https=443 off || true; ts logout || true
  for a in $TELA $TUNEL $ATUALIZA; do parar $a; rm -f "${AGENTES:?}/${a:?}.plist"; done
  case "$PASTA" in */PCScreenHelper) rm -rf "${PASTA:?}" ;; *) echo "Pasta inesperada; nada foi apagado."; exit 1 ;; esac
  echo "Removido. Se quiser, apague tambem 'python3.13' em Gravacao de Tela, nos Ajustes."
}

case "${1:-}" in
  instalar) instalar ;;
  atualizar) atualizar ;;
  atualizar-auto) date '+%Y-%m-%d %H:%M'; atualizar auto ;;
  aplicar)  aplicar ;;
  testar)   testar ;;
  repo)     definir_repo "${2:-}" ;;
  autoupdate)
    case "${2:-}" in
      ligar) iniciar $ATUALIZA atualizacao.log; echo "Atualizacao automatica ligada." ;;
      desligar) parar $ATUALIZA; launchctl disable "$DOMINIO/$ATUALIZA"; echo "Atualizacao automatica desligada." ;;
      *) echo "Use: bash print.sh autoupdate ligar | desligar"; exit 1 ;;
    esac ;;
  ligar|reiniciar) iniciar $TUNEL tunel.log; iniciar $TELA servidor.log; echo "Ligado." ;;
  desligar) for a in $TELA $TUNEL; do parar $a; launchctl disable "$DOMINIO/$a"; done; echo "Desligado." ;;
  dados)    dados ;;
  status)   echo "Versao instalada: $(cat "$PASTA/VERSAO")"
            if saudavel "$(cat "$PASTA/VERSAO")"; then echo "Servico: funcionando"; else echo "Servico: parado"; fi
            ts funnel status || true
            for f in servidor.log atualizacao.log; do echo; echo "$f:"; tail -15 "$PASTA/$f" 2>/dev/null || true; done ;;
  remover)  remover ;;
  *) echo "Uso: bash print.sh instalar | atualizar | autoupdate ligar/desligar | repo dono/nome | ligar | desligar | reiniciar | testar | dados | status | remover"; exit 1 ;;
esac
