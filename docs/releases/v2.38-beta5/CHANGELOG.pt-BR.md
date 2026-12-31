**Versão de teste.** A versão estável continua sendo a v2.37.

## IMPORTANTE: instale manualmente
**Esta atualização não chega sozinha.**
1. Baixe o `VCFG_v2.38-beta5.pkg` nesta página e copie para um pendrive.
2. No PS4: GoldHEN > Debug Settings > Package Installer. Escolha o arquivo.
3. O console mostra "already installed" (já está instalado)? Escolha **Sim**. Se isso não funcionar: apague o app VCFG da tela inicial e instale o arquivo de novo. Suas configurações continuam salvas.
4. **Abra o app VCFG uma vez** e espere até ver os seus jogos. Pronto. Agora abra seus jogos como sempre.
5. **Ligue o BinLoader no GoldHEN.** As versões novas chamam de **Payload Server**: Settings > GoldHEN > Server Settings. O VCFG consegue memória por meio dele. Se estiver desligado, o VCFG agora mostra uma janela. A janela aparece, mas a opção está ligada? Desligue e ligue de novo.

## Experimental: FG para jogos que não deixam memória livre
Alguns jogos ocupam toda a memória de vídeo ao iniciar, então o FG não achava espaço para a imagem dele e ficava desligado. A beta5 tenta caminhos novos: dentro da própria memória de tela do jogo, e em memória que o jogo reservou mas não usa. Depois de um fechamento, ele se desliga sozinho nesse jogo.

**Por favor, ligue o FG nestes jogos e nos envie o log, funcionando ou não:**

Muito provavelmente funciona:
- CUSA07022 Fortnite
- CUSA08308 Detroit: Become Human
- CUSA12779 Little Nightmares II
- CUSA12824 Hogwarts Legacy
- CUSA13055 Little Nightmares II
- CUSA13152 The Sinking City
- CUSA14650 The Ascent (PS4 Pro)
- CUSA14655 Dragon Ball Z: Kakarot
- CUSA14835 Dragon Ball Z: Kakarot
- CUSA14925 Bus Simulator 21
- CUSA18886 Sackboy: A Big Adventure (PS4 Pro)
- CUSA19608 Police Simulator: Patrol Officers
- CUSA23978 Life is Strange Remastered
- CUSA24853 Kena: Bridge of Spirits
- CUSA24899 Stray
- CUSA26613 Grand Theft Auto III - The Definitive Edition
- CUSA26615 Grand Theft Auto: Vice City - The Definitive Edition
- CUSA26619 Grand Theft Auto: San Andreas - The Definitive Edition
- CUSA27090 Observer: System Redux
- CUSA30959 Fobia - St. Dinfna Hotel
- CUSA33346 Stray Souls
- CUSA35016 Sonic Racing: CrossWorlds
- CUSA36847 Lies of P
- CUSA37321 Atomic Heart
- CUSA37522 Persona 3 Reload

Provavelmente ainda não, mas queremos os logs mesmo assim:
- CUSA08025 Borderlands 3
- CUSA12529 Star Wars Jedi: Fallen Order

A imagem fica quebrada em um jogo desses? Desligue o FG nele.

## Imagem mais limpa: os vetores de movimento do próprio jogo
- Novos: The Crew 2, The Last of Us Part II, Uncharted 4, Resident Evil 2 e Resident Evil 4.
- Elden Ring: muito mais limpo quando a câmera se move para cima e para baixo. Sekiro: a mesma correção, também mais limpo.
- Depois da atualização, o VCFG faz a busca mais uma vez. É só jogar e girar a câmera: normalmente leva segundos, não minutos. A mensagem "vectors confirmed and saved" avisa quando terminou.
- Água, chuva ou fogo não desligam mais vetores que estão funcionando.

## Mais quadros
- **120 Hz: um jogo leve o bastante agora roda a 120 FPS reais**, com todos os quadros próprios, sem geração de quadros. É preciso uma tela de 100 / 120 Hz: coloque 120 Hz e FPS lock 120. Se o jogo ficar rápido demais, coloque 60.
- Force FG a 60 Hz: um jogo que roda de 35 a 57 fps mantém os próprios quadros, e o VCFG preenche os espaços até 60.
- Foram corrigidos vários casos em que a nossa própria espera custava quadros. Se um jogo ainda cair de 30 para 20 com o FG ligado, envie o log, por favor.

## Menos fechamentos, menos alarmes falsos
- Uncharted 4 agora roda com geração de quadros.
- Horizon Zero Dawn não fecha mais quando um vídeo começa. O nosso contador pegava a última memória do jogo.
- PS4 Pro: chega de travamento ou tela preta logo depois de iniciar quando não havia espaço para a nossa imagem.
- Fechar um jogo cedo, ou uma tentativa sem sucesso de um tamanho de renderização menor, não desliga mais o FG nem os 120 Hz nesse jogo.

## App e menu
- Novo contador: os quadros do próprio jogo, a resolução dele e para qual ela é ampliada.
- Nova aba **05 CHECK-UP**: como foi a última inicialização de um jogo, e o que mudar.
- As notificações podem ser desligadas. TURN OFF mantém suas configurações.
- Nomes novos: "FG version" agora é "FG mode" (L3 = Quality, 2.37 = Performance), "Render scale" é "Upscaling".

## Problemas conhecidos
- The Last of Us Part II: nas cenas mais pesadas, alguns quadros gerados ficam de fora, porque o próprio jogo ocupa toda a GPU. "Upscaling" não funciona neste jogo: deixe desligado.
- The Crew 2: as setas de rota e os rótulos aparecem duplicados ao dirigir.
- O FG descansa onde o próprio jogo cai abaixo de 25 fps.
- Resident Evil 2: onde ele roda sozinho acima de uns 40 fps, o FG fica desligado. Force FG liga.
- Ghost of Tsushima: o jogo pode fechar com "Upscaling". Se isso acontecer, deixe "Upscaling" desligado.
- Death Stranding: o jogo pode fechar depois de algum tempo com geração de quadros. Uma correção está prevista para a próxima beta.

## Testado
PS4 Slim, 25 inicializações de 18 jogos, e PS4 Pro, 3 jogos jogados e 1 até o menu: sem fechamentos. 120 Hz só no Slim.
