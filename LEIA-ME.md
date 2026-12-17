# PC Screen Helper

Peça ao Claude para olhar a tela do seu PC com SteamOS e receba dicas do jogo, inclusive no modo jogo. Ao terminar, ele informa o consumo da sessão.

Projeto independente, sem vínculo com a Anthropic, a Valve ou a Tailscale.

## O que você precisa

- PC x86-64 com SteamOS
- Conta no Claude que permita adicionar conectores personalizados
- Conta no Tailscale, que cria o endereço de acesso

## Instalar

1. No modo desktop, extraia o zip e abra o Konsole dentro da pasta.
2. Rode `bash print.sh instalar` e abra os links que aparecerem.
3. Anote a URL e a chave mostradas no final.
4. No claude.ai, pelo navegador, adicione um conector personalizado com o nome `PC Screen Helper` e essa URL.
5. Escolha "No sign-in" e, em "Request headers", crie `Authorization` com o valor `Bearer ...`.

## Usar

A medição de consumo começa sozinha na primeira vez que o Claude usa o serviço em uma conversa. Se não quiser, diga "sem medição".

- Durante o jogo: "olha a tela, o que eu faço agora?"
- Desempenho: "como está meu PC?" ou "por que o jogo está travando?"
- No final: "terminei de jogar"

## Desempenho do PC

O Claude consulta FPS e quadro mais lento, temperatura e uso de CPU e GPU, consumo em watts, memória RAM e de vídeo, ventoinhas, espaço em disco e bateria. Com uma sessão aberta, o serviço mede a cada 15 segundos e mostra média, mínimo e máximo no final.

O FPS só é medido no modo jogo. Sensores que o seu PC não oferece aparecem como "não disponível".

## O que o resumo de consumo mostra

| Informação | Origem |
|---|---|
| Tokens usados do início ao fim da sessão | Medição do próprio Claude, quando a conversa oferece esse recurso |
| Prints e tokens das imagens | Estimativa do servidor, um token por bloco de 28x28 pixels |
| Porcentagem da sua cota | Só em Configurações > Uso, no Claude |

A estimativa conta cada imagem uma vez. O consumo real é maior, porque inclui textos, respostas e a releitura da conversa a cada mensagem. Para gastar menos, comece uma conversa nova a cada sessão de jogo.

A contagem zera quando uma sessão começa ou termina, após 6 horas sem prints ou quando o serviço reinicia. Use uma conversa por vez: o serviço mantém uma única contagem.

## Segurança e privacidade

- Cada instalação gera a própria chave. Não a compartilhe nem publique: quem tem a URL e a chave consegue ver sua tela.
- O serviço tira prints e lê os sensores de desempenho, o nome do jogo aberto e o espaço em disco. Ele não controla o PC nem lê seus documentos.
- Os prints vão para a sua conversa no Claude. O servidor não guarda cópias.
- O serviço liga junto com o PC. Desligue quando não for usar.
- Em jogos online, confira se as regras permitem ajuda externa.

## Comandos

| Comando | O que faz |
|---|---|
| `bash print.sh dados` | Mostra a URL e a chave |
| `bash print.sh status` | Mostra se está funcionando |
| `bash print.sh desligar` | Desliga o serviço |
| `bash print.sh ligar` | Liga de novo |
| `bash print.sh remover` | Remove tudo |

## Atualizações

O serviço procura versões novas uma vez por dia no repositório oficial do projeto no GitHub. Ele não atualiza durante uma sessão de jogo e volta à versão anterior se a nova não funcionar. A chave e o endereço continuam os mesmos.

| Comando | O que faz |
|---|---|
| `bash ~/.local/share/print-da-tela/print.sh atualizar` | Atualiza agora |
| `bash ~/.local/share/print-da-tela/print.sh autoupdate desligar` | Desliga a atualização automática |

Com a atualização automática ligada, você confia em quem publica no repositório: o código novo roda no seu PC sem perguntar. O Tailscale não é atualizado por este comando.
