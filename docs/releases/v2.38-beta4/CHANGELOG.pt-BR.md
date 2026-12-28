**Versão de teste.** A versão estável continua sendo a v2.37.

## IMPORTANTE: instale manualmente
**Esta atualização não chega sozinha. Se você usa a 2.38-beta3, instale a beta4 agora, por favor.**
1. Baixe o `VCFG_v2.38-beta4.pkg` nesta página e copie para um pendrive.
2. No PS4: GoldHEN > Debug Settings > Package Installer. Escolha o arquivo.
3. O console mostra "already installed" (já está instalado)? Escolha **Sim**. Se isso não funcionar: apague o app VCFG da tela inicial e instale o arquivo de novo. Suas configurações continuam salvas.
4. **Abra o app VCFG uma vez** e espere até ver os seus jogos. Pronto. Agora abra seus jogos como sempre.

## Por que a beta4
**O pacote da beta3 não estava completo: faltavam alguns arquivos.** Se a beta3 foi o seu primeiro VCFG, ou se você apertou TURN OFF ou WIPE ALL antes de instalar a beta3, a geração de quadros funcionava pior: sem busca dos vetores do jogo e sem memória extra. Nos primeiros logs, isso acontecia em 11 de 17 consoles. Se você só instalou a beta3 por cima da beta2, você ainda tinha os arquivos.

## Corrigido desde a 2.38-beta3
- **Os arquivos que faltavam voltaram**, e agora o VCFG repõe esses arquivos sozinho quando eles somem.
- **Alguns jogos fechavam alguns segundos depois que a geração de quadros começava.** Vimos isso nos logs de 43 jogos. Agora o VCFG reconhece esses jogos e deixa a geração de quadros desligada neles. O menu mostra "not yet: this game would crash". O contador, o menu e os 120 Hz continuam funcionando. Estamos trabalhando para dar suporte de verdade a esses jogos.
- **`plugins.ini` estava cheio de jogos que você não tem.** Agora o VCFG escreve só os jogos que estão no seu console. As linhas antigas somem quando você abre o app VCFG. As linhas de outros plugins ficam.
- **PS4 Pro**: um fechamento em jogos que alternam entre um menu em 4K e o jogo em 1080p. Ainda não conseguimos testar isso em um Pro.

## Bom saber
- **Instalou um jogo novo? Abra o app VCFG uma vez.** Até lá, não há geração de quadros nesse jogo. O mesmo vale depois de conectar um HD externo.
- Uncharted 4 ainda fecha com a geração de quadros ligada. Encontramos o motivo, e a correção vem na próxima beta. Até lá, desligue a geração de quadros só nesse jogo: app VCFG, aba **01 GAMES**, aperte X no jogo.
- Todo o resto está como na [2.38-beta3](https://github.com/vcfg-labs/vcfg/releases/tag/v2.38-beta3), com os mesmos problemas conhecidos.

## Se um jogo fechar
**Só abra o jogo de novo. Não desligue o FG** (única exceção: Uncharted 4), senão perdemos o relatório que mostra o que quebrou. Os logs nos ajudam: app VCFG, aba **06 BETA**. Não aperte TURN OFF nem WIPE ALL antes de enviar os logs: os dois apagam os logs.

## Testado
Em um PS4 Slim: este pacote foi instalado por cima de um VCFG mais antigo, os arquivos que faltavam voltaram, e a geração de quadros e a busca dos vetores do jogo funcionaram. Cinco jogos rodaram com este código, sem fechamentos.
