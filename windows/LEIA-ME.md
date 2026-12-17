# PC Screen Helper para Windows

Mostre ao Claude a tela do seu jogo e receba dicas. Ele também acompanha o desempenho do PC, investiga carregamentos demorados e avisa quando um limite é atingido.

Projeto independente, sem vínculo com a Anthropic, a Microsoft, a Valve, a MSI ou a Tailscale.

## O que você precisa

- Windows 10 ou 11 de 64 bits
- Conta no Claude que permita adicionar conectores personalizados
- Conta no Tailscale, que cria o endereço de acesso

## Instalar

1. Abra o PowerShell pelo menu Iniciar, sem ser como administrador, e cole:

```powershell
$p = Join-Path $env:TEMP "psh-$(Get-Random)"; mkdir $p | Out-Null
iwr -UseBasicParsing https://github.com/ecarvalh/pc-screen-helper/releases/latest/download/pc-screen-helper-windows.zip -OutFile "$p\p.zip"
Expand-Archive "$p\p.zip" $p
powershell -ExecutionPolicy Bypass -File "$p\pc-screen-helper-windows\instalar.ps1"
```

2. Aceite a instalação do Tailscale e abra os links que aparecerem.
3. No claude.ai, pelo navegador, adicione um conector personalizado com o nome `PC Screen Helper` e a URL mostrada no final.
4. Escolha "No sign-in" e, em "Request headers", crie `Authorization` com o valor `Bearer ...`.

Se preferir baixar o zip, extraia tudo e abra `instalar.cmd`. O Windows pode avisar que o arquivo veio da internet, porque ele não tem assinatura digital.

## Usar

- Durante o jogo: "olha a tela, o que eu faço agora?"
- Desempenho: "como está meu PC?"
- Loading lento: "por que está demorando para carregar?"
- Alertas: "me avise se a GPU passar de 85 graus"
- No final: "terminei de jogar"

## O que muda em relação ao SteamOS

| Recurso | No Windows |
|---|---|
| Print | Monitor da janela em uso. Se sair preto, mude o jogo para "janela sem borda" |
| FPS e temperatura da CPU | Precisam do MSI Afterburner e do RivaTuner abertos, com os itens Framerate e CPU temperature ativos no monitoramento |
| GPU, memória e discos | Funcionam sem programa extra, se o driver informar |

Baixe o Afterburner só em msi.com ou guru3d.com, porque existem cópias falsas.

## Alertas

Ao passar do limite por cerca de 30 segundos, o PC toca três bipes e repete a cada 5 minutos se continuar. O Claude conta o que aconteceu na próxima vez que usar o serviço. O alerta é um aviso, não uma proteção: ele não desliga nem desacelera o PC.

## Segurança e privacidade

- Cada instalação gera a própria chave. Quem tem a URL e a chave consegue ver sua tela.
- O print mostra tudo o que estiver no monitor, inclusive mensagens e senhas visíveis.
- O serviço liga quando você entra no Windows. Desligue quando não for usar.
- Com a atualização automática ligada, você confia em quem publica no repositório: o código novo roda no seu PC sem perguntar.
- Em jogos online, confira se as regras permitem ajuda externa.

## Comandos

No PowerShell, use `& "$env:LOCALAPPDATA\PCScreenHelper\pc-screen-helper.cmd"` seguido de:

| Comando | O que faz |
|---|---|
| `dados` | Mostra a URL e a chave |
| `status` | Mostra se está funcionando |
| `atualizar` | Atualiza agora |
| `autoupdate desligar` | Desliga a atualização automática |
| `desligar` ou `ligar` | Desliga ou liga o serviço |
| `remover` | Remove tudo, menos o Tailscale |
