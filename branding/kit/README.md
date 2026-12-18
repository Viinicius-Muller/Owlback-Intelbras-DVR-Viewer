# Logo do Owlback

Uma coruja que enxerga no escuro e olha para trás no tempo. O bico é um botão de play apontado para baixo.

## Qual arquivo usar

| Uso | Arquivo |
|---|---|
| Tela do programa (fundo escuro) | `svg/owlback-horizontal-orange-on-dark.svg` |
| Documento ou página clara | `svg/owlback-horizontal-orange.svg` ou `-black.svg` |
| Espaço estreito ou quadrado | `svg/owlback-stacked-*.svg` |
| Só a coruja | `svg/owlback-symbol-*.svg` |
| Atalho e janela do Windows | `icons/owlback.ico` |
| Aba do navegador | `icons/favicon.ico` e `icons/favicon.svg` |
| Prévia do repositório no GitHub | `png/github-social-preview.png` (1280 × 640) |
| Ilustração colorida (tela de boas-vindas, adesivo) | `mascot/` |

Os mesmos logos estão em `png/`, com fundo transparente.

**Fundo escuro tem desenho próprio.** Use sempre os arquivos `-on-dark`. Trocar só a cor do arquivo preto deixa a coruja com as pupilas acesas.

## Cores

| Nome | HEX | RGB | CMYK aproximado |
|---|---|---|---|
| Laranja | `#E8A33D` | 232, 163, 61 | 0, 30, 74, 9 |
| Preto | `#1B1508` | 27, 21, 8 | 0, 22, 70, 89 |
| Fundo escuro | `#15181C` | 21, 24, 28 | 25, 14, 0, 89 |
| Texto claro | `#E9ECEF` | 233, 236, 239 | 3, 1, 0, 6 |

O CMYK foi calculado a partir do RGB: peça uma prova à gráfica antes de imprimir.

O laranja tem pouco contraste sobre branco. Ali, use-o só na coruja grande e mantenha o nome em preto.

## Espaço e tamanho mínimo

- Deixe em volta do logo um espaço livre igual à largura de um olho da coruja.
- Horizontal: no mínimo 120 px de largura.
- Só a coruja: no mínimo 40 px. Abaixo disso, use `icons/favicon.svg` ou `icons/symbol-small-black.svg`.

## Evite

Esticar, girar, espelhar, aplicar sombra ou degradê, mudar as cores, reescrever o nome com outra fonte ou usar sobre foto sem um fundo liso.

## Refazer os arquivos

`python build_kit.py` recria os SVGs. PNG e ICO precisam do renderizador da skill logo-design, indicado como parâmetro.
