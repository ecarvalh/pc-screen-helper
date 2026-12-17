#!/usr/bin/env bash
# Uso: bash print.sh instalar | atualizar | autoupdate ligar/desligar | repo dono/nome
#                     ligar | desligar | dados | status | remover
set -euo pipefail
umask 077
AQUI="$(dirname "$(readlink -f "$0")")"
PASTA="$HOME/.local/share/print-da-tela"
UNID="$HOME/.config/systemd/user"
SERVICOS=(print-tela.service print-tunel.service)
ARQUIVOS=(servidor_print.py print.sh VERSAO LEIA-ME.md)
PACOTE=pc-screen-helper.zip
ts() { "$PASTA/tailscale" --socket="$PASTA/ts.sock" "$@"; }

dados() {
  local nome
  nome="$(ts status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
  echo
  echo "Nome do conector: PC Screen Helper"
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

unidades() {
  mkdir -p "$UNID"
  cat > "$UNID/print-tela.service" <<U
[Unit]
Description=PC Screen Helper
[Service]
EnvironmentFile=%h/.local/share/print-da-tela/chave.env
ExecStart=/usr/bin/python3 %h/.local/share/print-da-tela/servidor_print.py
Restart=on-failure
RestartSec=3
[Install]
WantedBy=default.target
U
  cat > "$UNID/print-tunel.service" <<U
[Unit]
Description=PC Screen Helper (tunel)
[Service]
ExecStart=%h/.local/share/print-da-tela/tailscaled --tun=userspace-networking --statedir=%h/.local/share/print-da-tela/ts --socket=%h/.local/share/print-da-tela/ts.sock --port=0
Restart=on-failure
RestartSec=3
[Install]
WantedBy=default.target
U
  cat > "$UNID/print-atualiza.service" <<U
[Unit]
Description=PC Screen Helper (atualizacao)
[Service]
Type=oneshot
ExecStart=/usr/bin/bash %h/.local/share/print-da-tela/print.sh atualizar-auto
U
  cat > "$UNID/print-atualiza.timer" <<U
[Unit]
Description=PC Screen Helper (busca diaria de atualizacao)
[Timer]
OnCalendar=daily
Persistent=true
RandomizedDelaySec=1h
[Install]
WantedBy=timers.target
U
  systemctl --user daemon-reload
}

aplicar() { unidades; systemctl --user restart print-tela.service; }

saudavel() {
  local i
  for i in $(seq 10); do
    if python3 - "$PASTA" "$1" 2>/dev/null <<'PY'
import json, sys, urllib.request
pasta, versao = sys.argv[1:]
chave = open(pasta + "/chave.env").read().strip().split("=", 1)[1]
corpo = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
pedido = urllib.request.Request("http://127.0.0.1:8765/mcp", json.dumps(corpo).encode(),
                                {"Authorization": "Bearer " + chave})
abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
sys.exit(json.load(abrir(pedido, timeout=5))["result"]["serverInfo"]["version"] != versao)
PY
    then return 0; fi
    sleep 1
  done
  return 1
}

definir_repo() {
  [[ "${1:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "Use: bash print.sh repo dono/nome"; exit 1; }
  [ -d "$PASTA" ] || { echo "Instale primeiro."; exit 1; }
  echo "$1" > "$PASTA/repo.txt"; echo "Atualizacoes virao de github.com/$1"
}

atualizar() {
  local auto="${1:-}" repo base atual nova tmp marca
  [ -s "$PASTA/VERSAO" ] || { echo "Instale primeiro: bash print.sh instalar"; exit 1; }
  [ -s "$PASTA/repo.txt" ] || { echo "Nenhum repositorio de atualizacao definido."; [ "$auto" = auto ] && exit 0; exit 1; }
  repo="$(cat "$PASTA/repo.txt")"
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || { echo "Repositorio invalido."; exit 1; }
  marca="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/print-da-tela.ativo"
  if [ "$auto" = auto ] && [ -n "$(find "$marca" -mmin -120 2>/dev/null)" ]; then
    echo "Sessao de jogo em andamento; fica para a proxima."; exit 0
  fi
  exec 9> "$PASTA/.trava"; flock -n 9 || { echo "Ja ha uma atualizacao em andamento."; exit 0; }
  tmp="$(mktemp -d)"; trap "rm -rf '$tmp'" EXIT
  base="https://github.com/$repo/releases/latest/download"
  curl -fsSL --proto '=https' --max-time 30 -o "$tmp/VERSAO" "$base/VERSAO" || { echo "Nao consegui consultar a versao."; exit 1; }
  atual="$(cat "$PASTA/VERSAO")"; nova="$(head -c 20 "$tmp/VERSAO" | tr -d '[:space:]')"
  [[ "$nova" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || { echo "Versao publicada invalida."; exit 1; }
  if [ "$(printf '%s\n' "$atual" "$nova" | sort -V | tail -1)" = "$atual" ]; then
    echo "Voce ja esta na versao mais recente ($atual)."; exit 0
  fi
  echo "Atualizando de $atual para $nova..."
  curl -fsSL --proto '=https' --max-time 120 --max-filesize 5000000 -o "$tmp/p.zip" "$base/$PACOTE"
  mkdir "$tmp/novo" "$tmp/antigo"
  # Extrai somente os arquivos esperados, sem usar os caminhos do zip.
  python3 -I - "$tmp/p.zip" "$tmp/novo" "${ARQUIVOS[@]}" <<'PY'
import sys, zipfile
pacote, destino, *nomes = sys.argv[1:]
with zipfile.ZipFile(pacote) as z:
    for nome in nomes:
        info = z.getinfo("pc-screen-helper/" + nome)
        if info.file_size > 1_000_000:
            sys.exit("arquivo grande demais: " + nome)
        with open(destino + "/" + nome, "wb") as f:
            f.write(z.read(info))
compile(open(destino + "/servidor_print.py").read(), "servidor_print.py", "exec")
PY
  bash -n "$tmp/novo/print.sh"
  [ "$(tr -d '[:space:]' < "$tmp/novo/VERSAO")" = "$nova" ] || { echo "Pacote nao confere com a versao."; exit 1; }
  copiar "$PASTA" "$tmp/antigo"
  copiar "$tmp/novo" "$PASTA"
  if bash "$PASTA/print.sh" aplicar && saudavel "$nova"; then
    echo "Atualizado para $nova."
  else
    echo "A versao $nova falhou; voltando para $atual."
    copiar "$tmp/antigo" "$PASTA"; bash "$PASTA/print.sh" aplicar; exit 1
  fi
}

instalar() {
  mkdir -p "$PASTA" "$UNID"
  if [ "$AQUI" != "$PASTA" ]; then
    copiar "$AQUI" "$PASTA"
    if [ -s "$AQUI/repo.txt" ]; then cp "$AQUI/repo.txt" "$PASTA/repo.txt"; fi
  fi
  [ -s "$PASTA/chave.env" ] || \
    python3 -c 'import secrets; print("PRINT_CHAVE="+secrets.token_hex(32))' > "$PASTA/chave.env"
  # O nome faz parte da URL: quem ja tinha instalado mantem o antigo.
  if [ ! -s "$PASTA/nome.txt" ]; then
    if [ -d "$PASTA/ts" ]; then echo print-tela; else echo pc-screen-helper; fi > "$PASTA/nome.txt"
  fi
  if [ ! -x "$PASTA/tailscaled" ]; then
    echo "Baixando o Tailscale (site oficial)..."
    local tmp; tmp="$(mktemp -d)"
    curl -fL --proto '=https' -o "$tmp/ts.tgz" https://pkgs.tailscale.com/stable/tailscale_latest_amd64.tgz
    tar -xzf "$tmp/ts.tgz" -C "$tmp" --strip-components=1
    install -m 700 "$tmp/tailscale" "$tmp/tailscaled" "$PASTA/"
    rm -rf "$tmp"
  fi
  unidades
  systemctl --user enable "${SERVICOS[@]}"
  systemctl --user enable --now print-atualiza.timer
  systemctl --user restart "${SERVICOS[@]}"
  loginctl enable-linger 2>/dev/null || echo "Aviso: o servico pode reiniciar ao trocar de modo."
  for _ in $(seq 20); do [ -S "$PASTA/ts.sock" ] && break; sleep 0.5; done
  echo "Se aparecer um link, abra no navegador e entre na sua conta Tailscale."
  ts up --hostname="$(cat "$PASTA/nome.txt")" --accept-dns=false
  echo "Se aparecer outro link, abra para autorizar o Funnel (endereco publico)."
  ts funnel --bg 8765
  dados
}

case "${1:-}" in
  instalar) instalar ;;
  atualizar) atualizar ;;
  atualizar-auto) atualizar auto ;;
  aplicar)  aplicar ;;
  repo)     definir_repo "${2:-}" ;;
  autoupdate)
    case "${2:-}" in
      ligar) systemctl --user enable --now print-atualiza.timer; echo "Atualizacao automatica ligada." ;;
      desligar) systemctl --user disable --now print-atualiza.timer; echo "Atualizacao automatica desligada." ;;
      *) echo "Use: bash print.sh autoupdate ligar | desligar"; exit 1 ;;
    esac ;;
  ligar)    systemctl --user enable --now "${SERVICOS[@]}"; echo "Ligado." ;;
  desligar) systemctl --user disable --now "${SERVICOS[@]}"; echo "Desligado." ;;
  dados)    dados ;;
  status)   systemctl --user --no-pager status "${SERVICOS[@]}" || true
            journalctl --user --no-pager -n 15 -u print-tela.service -u print-atualiza.service || true ;;
  remover)  ts logout || true
            systemctl --user disable --now "${SERVICOS[@]}" print-atualiza.timer || true
            rm -f "$UNID/print-atualiza.service" "$UNID/print-atualiza.timer"
            rm -f "$UNID/print-tela.service" "$UNID/print-tunel.service"
            rm -rf "$PASTA"; systemctl --user daemon-reload; echo "Removido." ;;
  *) echo "Uso: bash print.sh instalar | atualizar | autoupdate ligar/desligar | repo dono/nome | ligar | desligar | dados | status | remover"; exit 1 ;;
esac
