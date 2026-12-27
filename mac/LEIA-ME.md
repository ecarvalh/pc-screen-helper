# PC Screen Helper para Mac

Mostre ao Claude a tela do seu jogo e receba dicas. É o mesmo serviço do SteamOS e do Windows: liga junto com o Mac, quando você entra na sua conta, e funciona em qualquer conversa, inclusive no celular.

Projeto independente, sem vínculo com a Anthropic, a Apple, a Valve ou a Tailscale.

## O que você precisa

- Mac com chip da Apple e macOS 15 ou mais novo
- Conta no Claude que permita adicionar conectores personalizados
- Conta no Tailscale, que cria o endereço de acesso

## Instalar

1. Extraia o zip e abra `Instalar.command`. Se o macOS bloquear, abra o Terminal e rode `bash` seguido do caminho de `print.sh` e da palavra `instalar`.
2. Em Ajustes do Sistema > Privacidade e Segurança > Gravação de Tela e Áudio do Sistema, ligue `python3.13`.
3. Abra os links do Tailscale que aparecerem.
4. No claude.ai, pelo navegador, adicione um conector personalizado com o nome `PC Screen Helper - Mac` e a URL mostrada no final.
5. Escolha "No sign-in" e, em "Request headers", crie `Authorization` com o valor `Bearer ...`.

## O que muda em relação ao SteamOS

| Recurso | No Mac |
|---|---|
| Print | Janela do jogo da Steam, mesmo atrás de outras, se o macOS permitir. Senão, a tela principal |
| FPS e temperatura em graus | O macOS não informa. O Claude vê o nível de aquecimento |
| Permissão de tela | O macOS pode pedir a confirmação de novo de tempos em tempos |
| Tailscale | Roda só para este serviço, sem interface de rede: não mexe em outra VPN |

## Segurança e privacidade

- Cada instalação gera a própria chave. Quem tem a URL e a chave consegue ver sua tela.
- O print mostra tudo o que estiver na tela, inclusive mensagens e senhas visíveis.
- Com a atualização automática ligada, você confia em quem publica no repositório: o código novo roda no seu Mac sem perguntar. O Python e o Tailscale não são atualizados por ela.

## Comandos

No Terminal, use `bash ~/Library/"Application Support"/PCScreenHelper/print.sh` seguido de:

| Comando | O que faz |
|---|---|
| `dados` | Mostra a URL e a chave |
| `status` | Mostra se está funcionando |
| `testar` | Tira um print de teste |
| `atualizar` | Atualiza agora |
| `autoupdate desligar` | Desliga a atualização automática |
| `desligar`, `ligar` ou `reiniciar` | Controla o serviço |
| `remover` | Remove tudo |
