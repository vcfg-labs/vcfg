**Versão de teste.** A versão estável continua sendo a v2.37.

## Novidades desde a 2.38-beta2
- **Não é mais preciso apertar X no menu**: a taxa de atualização e o Render scale são aplicados sozinhos cerca de um segundo depois que você para em um valor. Em 100 e 120 Hz ainda aparece a pergunta se você quer manter, e o console volta para 60 Hz se não houver resposta.
- **Caminho do FG por jogo**: escolha AUTO, NEW ou CLASSIC para cada jogo no app VCFG, aba **01 GAMES**.
- **Nitidez e suavização de bordas sem geração de quadros**: app VCFG, **03 OVERLAY > With FG off > SHARPEN**.
- **Mais jogos podem receber quadros gerados**: jogos que enviam de 24 a 192 buffers de comandos por quadro e jogos cuja única memória utilizável fica atrás dos próprios buffers de tela.
- **Render scale no PS4 Pro** só usa tamanhos que o console aceita. Na beta2 ele podia fazer um jogo fechar ao iniciar. Se o console recusa um tamanho, o VCFG não tenta esse tamanho de novo.
- **100 e 120 Hz** só continuam ligados quando a tela realmente funciona nessa taxa.
- **Memória**: a memória de trabalho pode voltar para o jogo durante carregamentos longos; um jogo de PS4 Pro que foi recusado por uma reserva de tela pequena demais recebe uma maior na próxima vez que iniciar; e, quando o pedido de memória do jogo é recusado, o VCFG devolve a própria memória passo a passo, só o quanto for necessário.
- **Avisos mais claros**: o Payload Server aparece com o nome atual no GoldHEN, a dica cabe na tela e um aviso informa quando outro plugin de geração de quadros está ligado no mesmo jogo.
- **Outros plugins**: o VCFG mantém o hook (gancho) de outro plugin que usa um salto absoluto (Grand Theft Auto V CUSA00419).
- **App VCFG**: até 1024 jogos na lista, ícones menores em bibliotecas grandes.
- **Os botões do menu**: dois toques curtos agora mostram um aviso de que é preciso segurá-los.

## Por favor, teste estes jogos
Antes, a geração de quadros não conseguia iniciar em EA Sports FC 27 (CUSA57220), GRID Legends (CUSA28261), Assassin's Creed Mirage (CUSA33151), The Crew 2 (CUSA08600, CUSA09665), Watch Dogs 2 (CUSA04295, CUSA04294), Far Cry 4 (CUSA00496) e DRIVECLUB (CUSA00003), porque eles enviam buffers de comandos demais. Agora consegue. **Veja se há tela piscando, HUD duplicado ou lentidão, e envie um log e uma foto, também quando estiver tudo certo**: nossos logs não conseguem ver uma imagem errada. Para desligar só isso, coloque um arquivo chamado `flip64` com `0` dentro em `/data/bb_probe/` e reinicie o jogo.

## Se um jogo fechar ou travar
**Só reinicie o jogo. Não desligue o FG no menu.** Na próxima vez que o jogo iniciar, o VCFG desliga os recursos de teste para ele. Se você desligar o FG na mão, perdemos o relatório que mostra o que quebrou.

## Testado
- PS4 Slim (Sekiro: Shadows Die Twice CUSA13801, The Last of Us Part II CUSA10249, Elden Ring CUSA18723, Red Dead Redemption 2 CUSA08519): 26 inicializações, sem fechamentos. PS4 Pro (Sekiro: Shadows Die Twice CUSA13801, Bloodborne CUSA03173): sessões curtas, sem fechamentos.
- Atraso: nenhuma diferença mensurável em relação à beta2.
- Muitos buffers de comandos: só uma versão de teste com buffers de comandos extras e vazios em um PS4 Slim. Até 192 buffers, a geração funcionou em todos os quadros; acima de 192, a geração de quadros e o contador na tela param, e a geração volta quando o número cai. **Não rodamos nenhum jogo real desse tipo.**
- Memória durante o carregamento: funcionou em Sekiro: Shadows Die Twice (CUSA13801) em um PS4 Slim. O caso em que o jogo fica com essa memória não apareceu.
- 100 e 120 Hz em um PS4 Slim (Sekiro: Shadows Die Twice CUSA13801): 7 sessões, sem fechamentos.
- Render scale em um PS4 Pro (Minecraft CUSA00265): todos os quatro tamanhos funcionaram, uma inicialização com cada um, só no menu principal.
- Não testado em um console nesta versão: o FPS lock em jogos em 1440p, 100 e 120 Hz no PS4 Pro, um tamanho recusado pelo console, um jogo cuja única memória utilizável fica atrás dos buffers de tela e a devolução de memória passo a passo.

## Problemas conhecidos
- Uncharted 4 no PS4 ou PS4 Slim (CUSA00341, CUSA00918): na beta2, em algumas inicializações com a geração de quadros ligada, o jogo fechou alguns segundos depois da primeira imagem. Ainda não sabemos a causa e não conseguimos testar o jogo. Se isso acontecer, por favor, envie o log.
- Os fechamentos em Shadow of the Colossus (CUSA08809, CUSA08034) também ainda não têm explicação.
- x3 / x4 não cabem na memória de todos os jogos.
- Render scale precisa reiniciar a maioria dos jogos.
- Render scale no PS4 Pro: os tamanhos no menu agora são diferentes para jogos em 1440p e 1800p. Por favor, confira a sua escolha. Na primeira vez que usar em um jogo, jogue até aparecer uma cena 3D na tela para o VCFG poder anotar o tamanho do jogo e depois reinicie o jogo mais uma vez: o tamanho só muda depois disso.
- Em jogos em 1440p no PS4 Pro, o FPS lock pode fazer o jogo fechar logo depois de iniciar (visto em The Last of Us Part II CUSA10249, causa não comprovada).
- Jogos com mais de 22 buffers de comandos por quadro não têm nitidez, nem geração de quadros junto com a ampliação de imagem.
- 4K com L3 no PS4 Pro ainda não é possível.
- Mantenha apenas um plugin VCFG; não combine com outros plugins de fps ou de escala.

## Instalação
- Isto mudou desde a beta2: se o instalador mostrar "Package already installed" (o pacote já está instalado), apague o app VCFG da tela inicial, depois instale o PKG e abra o VCFG uma vez. Suas configurações ficam salvas fora do app. Faça o mesmo para voltar à 2.37.
- Ligue o Payload Server (BinLoader em versões antigas) no GoldHEN, Settings > GoldHEN > Server Settings: ajuda jogos com pouca memória livre.
- Os logs nos ajudam: app VCFG, aba **06 BETA**.
