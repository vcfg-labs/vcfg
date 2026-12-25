# VCFG 2.38-beta2

**BIG UPDATE!!! Versão de teste.** A versão estável continua sendo a v2.37.

## Novidades desde a 2.37-beta21
- **Saída em 120 Hz**: em uma tela que aceita 1080p a 120 Hz, um jogo de 30 a 60 fps recebe um, dois ou três quadros gerados para cada quadro real (x2, x3, x4, Auto). Os 60 Hz funcionam como antes.
- **O caminho neural (L3) é o padrão** onde ele consegue rodar. Os outros jogos usam sozinhos o motor da 2.37.
- **Render scale**: o jogo desenha uma imagem menor, o VCFG amplia para o tamanho completo e a GPU ganha folga para mais quadros reais.
- **Unlock FPS / FPS lock**: um jogo limitado a 30 pode rodar livre, com ou sem geração de quadros.
- **A geração continua ligada** até 25 quadros reais, a não ser que o jogo sozinho mostrasse mais.
- **Menos reinícios**: a geração pode ser ligada com o jogo aberto, se já funcionou nele.
- **Menos CPU**: as threads do plugin precisam de menos tempo de processador.
- **A geração volta sozinha** quando um quadro se perde na GPU.
- **Todas as opções do menu do jogo estão no app VCFG**, para cada jogo.
- **Botões**: nosso menu não tira mais toques dos jogos que leem o controle em pacotes.
- **Menos atraso em 60 Hz** nas cenas estáveis dos jogos que usam o caminho clássico.
- **Uma tela preta depois de mudar Render scale ou Unlock FPS** é percebida e não se repete.
- **PS4 Pro**: o motor novo volta depois de desligar o HDR.

## Se um jogo fechar ou travar
**Só reinicie o jogo. Não desligue o FG no menu.** Na próxima vez o VCFG desliga sozinho os recursos de teste para esse jogo. Se você desligar o FG na mão, perdemos o relatório que mostra o que quebrou.

## Testado
- PS4 Slim: Little Nightmares e Elden Ring em 120 Hz, Sekiro e Red Dead Redemption 2 em 60 Hz: sem quadros perdidos e sem fechamentos.
- PS4 Pro: Cyberpunk 2077, UFC 3, Assassin's Creed III, God of War, Bloodborne, Gang Beasts: sem fechamentos.

## Problemas conhecidos
- x3 / x4 não cabem na memória de todos os jogos.
- Render scale precisa reiniciar a maioria dos jogos.
- O primeiro giro rápido da câmera pode mostrar imagem dupla.
- 4K com L3 no PS4 Pro ainda não é possível.
- Alguns jogos não deixam memória livre e continuam sem FG.
- Mantenha apenas um plugin VCFG. Não combine com outros plugins de fps ou de escala.

## Instalação
- Instale o PKG por cima da versão antiga, as configurações ficam. Para voltar, instale o PKG da 2.37.
- Ligue o BinLoader no GoldHEN (Settings > GoldHEN > Server Settings): ajuda jogos com pouca memória livre.
- Os logs nos ajudam: app VCFG, aba **06 BETA**.

## Apoio
Pagamos do nosso bolso as assinaturas e os servidores do VCFG. Agora é possível doar, de forma voluntária: <https://boosty.to/melnikow/donate>. O VCFG é gratuito e vai continuar gratuito para todos.
