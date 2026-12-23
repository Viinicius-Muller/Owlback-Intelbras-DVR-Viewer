![Owlback](branding/kit/png/github-social-preview.png)

[English](README.md) | **Português (Brasil)**

# Owlback

Um visualizador moderno para gravações de DVR veicular Intelbras. Reproduz todas as câmeras em sincronia, lê o cartão SD do gravador diretamente e salva os vídeos no formato original ou em `.mp4`.

> Projeto independente, sem vínculo com a Intelbras nem aprovação dela.

![Quatro câmeras reproduzindo em sincronia, com a lista de gravações à esquerda](docs/main-pt-BR.png)

[Eficiência](#eficiência) · [Recursos](#recursos) · [Compatibilidade](#compatibilidade) · [Como começar](#como-começar) · [Como usar](#como-usar) · [Ajuda](#ajuda) · [Tecnologias](#tecnologias) · [A fazer](#a-fazer) · [Sugestões](#sugestões)

## Eficiência

Comparação com o iFleet Media Player / TMR Media Player (versão 2020), distribuído pela Intelbras:

| Tarefa | Owlback | iFleet / TMR | Ganho |
|---|---|---|---|
| Salvar um cartão SD no PC em `.dav` | **45 min** | quase 3 h | cerca de 4× |
| Carregar as gravações do cartão SD | **2 s** | 27 s | cerca de 13× |
| Abrir uma pasta com 172 GB de gravações `.dav` | **0,5 s** | 6 s | 12× |

Os dois testes de cartão usaram o mesmo cartão de 128 GB, cheio de gravações Intelbras. São medições informais; os resultados variam conforme o PC, o cartão, o leitor de cartão e o disco.

## Recursos

**Visualização**

- Todas as câmeras em uma grade sincronizada, ou uma câmera ampliada
- Velocidades de 0,5× a 32×
- Ir direto para uma data e hora
- Gravações listadas por dia, com filtros de dias e câmeras
- Som em sincronia com o vídeo, de uma câmera por vez
- Salva uma foto das câmeras em PNG, na resolução do próprio vídeo
- A lista da esquerda pode ser recolhida ou ter a largura ajustada
- Interface em português ou inglês

**Cartão SD**

- Lê o formato próprio do cartão do gravador (DHFS 4.1), que o Windows não reconhece
- Lê o cartão de gravadores mais antigos, como o MVD 3204 GW, com arquivos ocultos e sem extensão (`0001`, `0002`…), pelo índice do próprio gravador, lido direto do cartão: alguns segundos na primeira vez (7 s num cartão de 64 GB) e cerca de um segundo depois
- Mostra as transmissões secundárias (baixa resolução) como câmeras separadas

**Salvar vídeos**

- Exporta um trecho para MP4, um arquivo por câmera, sem recomprimir o vídeo; o som vai junto, em AAC
- Baixa dias inteiros, com escolha das câmeras, no formato original (cópia idêntica) ou em `.mp4`
- Mostra antes o tamanho estimado e o espaço livre no disco
- Pula as gravações já salvas, então um download interrompido pode ser continuado
- Se quiser, separa os downloads em uma pasta por dia
- Impede a suspensão do PC durante downloads e exportações e, se quiser, durante a reprodução
- Se quiser, continua rodando na bandeja do sistema quando a janela é fechada

**Segurança**

- Gravações e cartões são abertos somente para leitura
- Nenhum arquivo existente é sobrescrito
- Funciona inteiramente no seu PC: o servidor só aceita conexões locais, protegidas por uma chave criada a cada início

## Compatibilidade

| Gravador ou formato | Situação |
|---|---|
| MVD 3404 (G / W / GW) | Testado |
| MVD 3204 GW | Testado, lendo o cartão SD |
| MVD 1404 e MVD 5404 GW | Grande chance de funcionar, ainda não testados |
| Outros gravadores com arquivos `.dav` no formato DHAV | Podem funcionar |
| Cartão SD Intelbras (DHFS 4.1) | Funciona, testado com um cartão |
| Cartão SD do MVD 3204 GW (arquivos ocultos `0001`, `0002`…) | Funciona, testado com um cartão |
| Arquivos `.264` Intelbras, mesmo renomeados para `.dav` | Funcionam, testados com 24 veículos |
| Vídeo H.265 | Não é reproduzido, mas é identificado; pode ser baixado no formato original |

### O que há no cartão do MVD 3204 GW

O cartão usa o sistema de arquivos do próprio gravador (`rmfs4.0`), dividido em arquivos de 128 MB, cada um com 32 blocos de 4 MB de câmeras e horários diferentes. Por isso os arquivos, renomeados para `.dav`, mostram vídeos misturados em outros players. O Owlback remonta cada gravação pelo cabeçalho dos seus blocos.

| Dado | Owlback |
|---|---|
| Índice do gravador, com o cabeçalho de todos os blocos | Lido: o cartão abre em alguns segundos na primeira vez e em cerca de um segundo depois, e o Owlback percebe quando o gravador gravou algo novo. Gravações que o gravador deixou fora do índice, mas que ainda estão no cartão, também são encontradas e mostradas |
| Vídeo H.264 (1280 × 720 no cartão testado) | Reproduzido, e salvo em `.mp4` sem recodificar ou no formato original (`.264`) |
| Som (IMA ADPCM, nas câmeras com microfone) | Reproduzido, e salvo em AAC no `.mp4` |
| Trocas de evento dentro de uma gravação | Reconhecidas: o gravador recomeça num bloco novo. As sobras antigas no fim do bloco anterior ficam de fora, e o que ele grava duas vezes aparece uma vez só |
| Trajeto GPS (um arquivo `.dat` por dia), alarmes, estatísticas e informações do aparelho | Ainda não lidos |

## Como começar

### Instalador

Baixe o `Owlback-Setup-<versão>.exe` da [versão mais recente](../../releases/latest) e execute. Ele instala só para o seu usuário do Windows, sem pedir administrador, e já inclui o ffmpeg para salvar em MP4. O Owlback aparece no menu Iniciar, e o desinstalador nas Configurações do Windows.

Você precisa do Windows 10 ou 11 (64 bits) e do Microsoft Edge, que já vem com o Windows, ou do Google Chrome.

> [!NOTE]
> O instalador não é assinado, então o Windows SmartScreen pode dizer que protegeu o seu PC. Clique em **Mais informações** e depois em **Executar assim mesmo**.

### Pelo código-fonte

Você precisa de:

- **Windows**
- **[Python 3.12](https://www.python.org/downloads/)**; não há pacotes para instalar
- **Microsoft Edge ou Google Chrome**
- **ffmpeg**, apenas para salvar em MP4. O jeito mais fácil de instalar é abrir o Terminal do Windows e digitar `winget install Gyan.FFmpeg`. Você também pode [baixá-lo](https://ffmpeg.org/download.html) e colocar o `ffmpeg.exe` em `C:\ffmpeg\bin` ou no `PATH`. O Owlback o encontra sem precisar reiniciar

Baixe este repositório e dê dois cliques em `Owlback.pyw`.

Também é possível iniciar pelo terminal, na pasta do projeto, e abrir o endereço exibido:

```
py -3.12 -m owlback "D:\Gravacoes"
```

A pasta é opcional. O Owlback encerra sozinho pouco depois que a janela é fechada, assim que terminar qualquer exportação ou download.

Nos dois casos, as configurações ficam em `%LOCALAPPDATA%\Owlback`.

## Como usar

**Abrir uma pasta:** clique em **Abrir pasta** e escolha a pasta com os arquivos `.dav` ou `.264`. As subpastas são incluídas. Depois, escolha um dia e um horário na lista. Uma pasta com arquivos numerados (`0001.dav`…) abre bem mais rápido quando tem o índice do gravador, como as cópias de um cartão inteiro: menos de um minuto na primeira vez e cerca de um segundo depois. Senão, pode levar alguns minutos na primeira vez, com o progresso na tela.

**Abrir um cartão SD:** conecte o cartão e clique em **Carregar Cartão SD**. Também funciona com o cartão do MVD 3204 GW, cujos arquivos o Windows mostra como ocultos: não é preciso exibi-los nem renomeá-los.

> [!WARNING]
> O Windows pode pedir para formatar o cartão, porque não reconhece o formato. Clique em **Cancelar**: formatar apaga as gravações.

**Assistir:** **Reproduzir** inicia e pausa todas as câmeras juntas. Use **Velocidade** para mudar a velocidade, **Ir para** para ir a uma data e hora e **Filtros** para limitar os dias e as câmeras exibidos.

**Ouvir:** o leitor começa no mudo. Clique no ícone do alto-falante para ligar o som e use o controle ao lado para o volume, que fica salvo. Só uma câmera é ouvida: a ampliada ou, na grade, a primeira visível com som, marcada com um pequeno alto-falante. O som toca só em 1×.

**Exportar um trecho:** use **Marcar início** e **Marcar fim** e depois **Exportar MP4**. O trecho pode ter até 24 horas e pode começar cerca de 2 segundos antes do início marcado.

**Salvar foto:** **Salvar foto** grava um PNG da câmera ampliada ou, na grade, um por câmera visível, na pasta de destino.

**Baixar dias inteiros:** clique em **Baixar gravações**, escolha os dias, as câmeras e o formato e depois clique em **Baixar**. Em **Alterar** você define a pasta de destino.

![A janela de download, com quatro dias escolhidos e o tamanho estimado](docs/download-pt-BR.png)

**Ampliar uma câmera:** dê dois cliques nela. Dois cliques de novo voltam para a grade.

**Configurações:** a engrenagem, no canto inferior direito, define a pasta de destino, as pastas por dia, a suspensão do PC, a bandeja do sistema e o idioma. A lista da esquerda recolhe pela seta no topo, e a borda dela pode ser arrastada para mudar a largura.

### Atalhos de teclado

| Tecla | Ação |
|---|---|
| Espaço | Reproduzir ou pausar |
| ← / → | Voltar ou avançar 10 segundos |
| Número da câmera | Mostrar só aquela câmera |
| 0 | Mostrar todas as câmeras |
| F | Tela cheia |
| M | Ligar ou desligar o som |
| P | Salvar foto |
| L | Recolher ou expandir a lista |

## Ajuda

### Problemas comuns

| Problema | O que fazer |
|---|---|
| "Para salvar em MP4 é preciso o ffmpeg" | Instale o ffmpeg como descrito em [Como começar](#como-começar) e tente de novo, ou baixe no formato original |
| O cartão não é encontrado | Reconecte e tente de novo; clique em Cancelar se o Windows pedir para formatar |
| A pasta não mostra gravações | Confira se ela tem arquivos `.dav` ou `.264`. Os que não podem ser abertos aparecem em “Outros”, com o motivo |
| "Este vídeo usa H.265" ou "Codec de vídeo não suportado" | A gravação não é H.264; ainda é possível baixá-la no formato original |
| O ícone do alto-falante está apagado | A gravação não tem som, ou a velocidade não é 1× |

### Limitações conhecidas

- Os arquivos `.264` costumam ter um dia inteiro, e o download no formato original salva o arquivo inteiro. Em `.mp4`, cada hora vira um arquivo.
- Os arquivos numerados não têm um original para cada gravação, por isso são salvos em `.264`, que o Owlback abre.
- Acima de 8×, só os quadros-chave são exibidos.
- No cartão do MVD 3204 GW, o trajeto GPS que o iFleet 2 mostra no mapa, e os alarmes, ainda não são lidos.

## Tecnologias

- **Servidor:** Python 3.12, somente biblioteca padrão (`http.server`, `ctypes`, `tkinter`)
- **Interface:** HTML, CSS e JavaScript puros, com vídeo por Media Source Extensions
- **Vídeo:** leitores próprios de todos os formatos do gravador e um empacotador MP4 que não recomprime
- **Som:** decodificadores próprios (G.711 e IMA ADPCM), tocados com Web Audio
- **Arquivos MP4:** ffmpeg, copiando o vídeo e convertendo só o som para AAC

Não há framework, nem etapa de build para rodar pelo código-fonte.

```
Owlback.pyw            abre a janela
owlback/formats/       formatos de gravação: .dav (DHAV), cartão SD (DHFS 4.1), .264 e arquivos numerados
owlback/audio.py       decodificadores de som
owlback/library.py     lista de gravações
owlback/export.py      trechos e downloads
owlback/mp4.py         empacotador MP4
owlback/server.py      servidor local
web/                   interface: página, estilo e módulos JavaScript
tests/                 testes
docs/                  capturas de tela, feitas com gravações sintéticas
branding/              logo e ícones
packaging/             o instalador para Windows
```

Para rodar os testes (os que gravam MP4 também precisam do ffmpeg e do ffprobe):

```
py -3.12 -m unittest discover tests
```

Eles usam pequenas gravações sintéticas e rodam em qualquer PC, e também no GitHub a cada mudança. Alguns testes extras usam gravações privadas e são pulados se `OWLBACK_TEST_FOLDER` não apontar para a pasta de referência ou se não houver um cartão do gravador conectado.

O instalador é feito com PyInstaller e Inno Setup, e inclui uma versão LGPL do ffmpeg. Para gerá-lo, instale o Inno Setup (`winget install JRSoftware.InnoSetup`) e rode:

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
```

Ele vai para `dist\`. Enviar uma tag como `v1.0.0` gera o instalador no GitHub e o anexa a essa versão.

## A fazer

- [x] Dividir o servidor e a interface em módulos menores
- [x] Testes com gravações sintéticas, que rodem em qualquer PC
- [x] Suporte a arquivos `.264` e `.dav` numerados
- [x] Cartão SD do MVD 3204 GW
- [x] Listar os arquivos não suportados com o motivo
- [x] Som na reprodução e nos arquivos MP4
- [x] Interface em inglês
- [x] Configurações, incluindo impedir a suspensão do PC durante downloads e separar os arquivos em pastas por data
- [x] Salvar uma foto do quadro atual
- [x] Barra lateral recolhível
- [x] Instruções mais claras quando faltar o ffmpeg
- [x] Instalador para Windows, sem instalar o Python e com o ffmpeg incluído
- [ ] Rastreador no mapa: mostrar o trajeto do veículo num mapa, com os dados de localização que talvez possam ser lidos dos arquivos `.dav`

## Sugestões

Ideias em avaliação, ainda não planejadas:

- Linha do tempo do dia, mostrando as falhas de cada câmera
- Marcadores com anotações
- Relatório SHA-256 dos arquivos salvos como prova

Tem outra ideia ou um gravador que não está na lista? [Abra uma issue](../../issues/new/choose) com a marca, o modelo e o que aconteceu. Não publique placas, rostos nem locais.

## Licença

[MIT](LICENSE) © 2026 André Vinicius Muller. Uso, modificação e distribuição livres, inclusive comerciais, desde que o aviso de copyright e da licença seja mantido. Fornecido "como está", sem garantia.
