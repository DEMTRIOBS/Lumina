"""Gera os arquivos da marca a partir das duas artes originais do Lumina.

    python tools/gerar_marca.py [pasta_de_saida]

Entradas (arte/origem/):
  logo.jpg    -- o livro aberto + "Lumina / LEITOR DE LIVROS NATIVOS", fundo claro
  icones.jpg  -- a folha com os quatro icones (claro, escuro, solto, redondo)

Saidas (na raiz do projeto, ou em `pasta_de_saida` para conferir antes):
  arte/simbolo.png       o livro, fundo transparente (icone da janela, estante)
  arte/lumina.png|@2x    a arte completa (abertura e "Sobre")
  web_celular/icone-*.png  o icone escuro, quadrado cheio (tela inicial do celular)

O app.ico e o splash.png saem depois, pelo build.py, a partir destes.
So Pillow: o projeto nao tem numpy.
"""
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGEM = os.path.join(RAIZ, "arte", "origem")
SAIDA = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else RAIZ

# Recortes medidos nas artes de 2576 x 1449.
LIVRO_NO_LOGO = (930, 250, 1646, 890)           # o livro, com folga para o brilho
ARTE_COMPLETA = (402, 235, 2174, 1235)          # livro + nome + legenda
BLOCO_ESCURO = (1438, 143, 1948, 653)           # icone de fundo azul-marinho


def _maior_canal(imagem):
    r, g, b = imagem.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def recortar_sem_fundo(imagem, limiar=7, rampa=34, faixa=12):
    """Devolve `imagem` em RGBA com o fundo claro transparente.

    O fundo e o que esta ligado a borda e quase nao difere da cor dela. Na
    faixa encostada no fundo a opacidade cresce com a diferenca de cor (o
    brilho acima do livro vira um brilho de verdade sobre qualquer fundo);
    dali para dentro tudo e opaco -- a estrela clara do meio nao fura.
    """
    imagem = imagem.convert("RGB")
    largura, altura = imagem.size
    borda = [imagem.getpixel(p) for p in ((2, 2), (largura - 3, 2), (2, altura - 3),
                                          (largura - 3, altura - 3))]
    fundo = tuple(sorted(c[i] for c in borda)[1] for i in range(3))
    diferenca = _maior_canal(ImageChops.difference(imagem, Image.new("RGB", imagem.size, fundo)))
    diferenca = diferenca.filter(ImageFilter.MedianFilter(5))      # chuvisco do JPEG

    def ligado_a_borda(ate):
        """Mascara do que difere do fundo no maximo `ate` e encosta na borda."""
        mapa = diferenca.point(lambda v: 255 if v > ate else 0)
        for canto in ((0, 0), (largura - 1, 0), (0, altura - 1), (largura - 1, altura - 1)):
            if mapa.getpixel(canto) == 0:
                ImageDraw.floodfill(mapa, canto, 128)
        return mapa.point(lambda v: 255 if v == 128 else 0)

    e_fundo = ligado_a_borda(limiar)
    # O brilho e largo e palido: tudo o que se liga ao fundo por tons quase
    # iguais a ele e meio transparente por inteiro, nao so numa faixa.
    brilho = ligado_a_borda(limiar + rampa)
    perto_do_fundo = ImageChops.lighter(e_fundo.filter(ImageFilter.MaxFilter(2 * faixa + 1)),
                                        brilho)

    # Ao quadrado: a parte mais palida do brilho some (sobre fundo escuro ela
    # virava uma fumaca cinza) e a borda do livro continua macia.
    suave = diferenca.point(
        lambda v: max(0, min(255, (v - limiar) * 255 // rampa)) ** 2 // 255)
    alfa = Image.composite(suave, Image.new("L", imagem.size, 255), perto_do_fundo)
    alfa = Image.composite(Image.new("L", imagem.size, 0), alfa, e_fundo)

    # Tira o fundo claro de dentro dos pixels meio transparentes: sem isto a
    # borda do livro ficava com um contorno branco sobre fundo escuro.
    canais = []
    for canal, cor_fundo in zip(imagem.split(), fundo):
        pixels, opacidades = canal.load(), alfa.load()
        novo = Image.new("L", imagem.size)
        destino = novo.load()
        for y in range(altura):
            for x in range(largura):
                a = opacidades[x, y]
                if a in (0, 255) or a < 110:
                    # Quase transparente e o brilho: fica claro como na arte
                    # (a conta abaixo o deixava cinza, com cara de fumaca).
                    destino[x, y] = pixels[x, y]
                else:
                    valor = (pixels[x, y] * 255 - (255 - a) * cor_fundo) // a
                    destino[x, y] = max(0, min(255, valor))
        canais.append(novo)
    return Image.merge("RGBA", canais + [alfa])


def quadrado(imagem, lado, margem=0.06):
    """Centraliza `imagem` (RGBA) num quadrado transparente de `lado` px."""
    caixa = imagem.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    imagem = imagem.crop(caixa)
    util = int(lado * (1 - 2 * margem))
    fator = min(util / imagem.width, util / imagem.height)
    imagem = imagem.resize((max(1, int(imagem.width * fator)), max(1, int(imagem.height * fator))),
                           Image.Resampling.LANCZOS)
    tela = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    tela.alpha_composite(imagem, ((lado - imagem.width) // 2, (lado - imagem.height) // 2))
    return tela


def icone_cheio(folha, lado):
    """O icone escuro como quadrado inteiro (o celular arredonda sozinho)."""
    bloco = folha.crop(BLOCO_ESCURO).convert("RGB")
    cor = bloco.getpixel((bloco.width // 2, 18))
    # Os cantos arredondados do recorte mostram o fundo claro da folha:
    # cobre-os com a cor do proprio bloco.
    mascara = Image.new("L", bloco.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle(
        (6, 6, bloco.width - 7, bloco.height - 7), radius=int(bloco.width * 0.2), fill=255)
    mascara = mascara.filter(ImageFilter.GaussianBlur(3))
    tela = Image.new("RGB", bloco.size, cor)
    tela.paste(bloco, (0, 0), mascara)
    return tela.resize((lado, lado), Image.Resampling.LANCZOS)


def salvar(imagem, *partes):
    destino = os.path.join(SAIDA, *partes)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    imagem.save(destino)
    print(" ", os.path.relpath(destino, SAIDA), imagem.size)


def main():
    logo = Image.open(os.path.join(ORIGEM, "logo.jpg")).convert("RGB")
    folha = Image.open(os.path.join(ORIGEM, "icones.jpg")).convert("RGB")

    simbolo = quadrado(recortar_sem_fundo(logo.crop(LIVRO_NO_LOGO)), 512)
    salvar(simbolo, "arte", "simbolo.png")

    arte = logo.crop(ARTE_COMPLETA)
    salvar(arte.resize((1808, 1020), Image.Resampling.LANCZOS), "arte", "lumina@2x.png")
    salvar(arte.resize((904, 510), Image.Resampling.LANCZOS), "arte", "lumina.png")

    for lado in (180, 192, 512):
        salvar(icone_cheio(folha, lado), "web_celular", f"icone-{lado}.png")


if __name__ == "__main__":
    main()
