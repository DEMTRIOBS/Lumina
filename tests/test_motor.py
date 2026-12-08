"""Testes do motor de leitura (sem interface grafica).

Cada teste monta um PDF minimo, em memoria, que reproduz um problema real
encontrado em livros -- e confere que o reflow entrega o resultado certo.

Rodar:  python -m unittest discover -s tests -v
"""
import io
import os
import sys
import tempfile
import time
import unittest

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

from services import realce  # noqa: E402
from services.deteccao_academico import _RE_ABNT_PARENTESES  # noqa: E402
from services.exportar import gerar_markdown  # noqa: E402
from services.reflow import MotorReflow  # noqa: E402
from ia.roteador import rotear  # noqa: E402

FRASE = ("Este e um paragrafo de teste com texto suficiente para ocupar a "
         "largura inteira da coluna e quebrar em varias linhas seguidas. ")


def _png(cor, tamanho=(400, 200)):
    buf = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(buf, "PNG")
    return buf.getvalue()


def _uma_linha_por_bloco(pagina, linhas, x=72, y=100, passo=16, tamanho=11):
    """Como o Word exporta: cada linha e um bloco de texto separado."""
    for i, linha in enumerate(linhas):
        pagina.insert_text((x, y + i * passo), linha, fontsize=tamanho)


def _blocos(doc, numero=0):
    return MotorReflow(doc).pagina(numero).blocos


class TestReflow(unittest.TestCase):

    def test_linhas_soltas_viram_um_paragrafo(self):
        doc = fitz.open()
        pg = doc.new_page()
        _uma_linha_por_bloco(pg, [
            "A leitura de um livro tecnico exige atencao e o texto precisa",
            "fluir de uma linha para a outra sem quebrar a frase no meio de",
            "uma ideia, porque cada quebra obriga o leitor a recomecar."])
        paragrafos = [b for b in _blocos(doc) if b.tipo == "paragrafo"]
        self.assertEqual(len(paragrafos), 1, [b.texto for b in paragrafos])
        self.assertIn("precisa fluir", paragrafos[0].texto)

    def test_fundo_branco_atras_do_texto_nao_vira_imagem(self):
        doc = fitz.open()
        pg = doc.new_page()
        for i in range(6):
            y = 100 + i * 40
            pg.draw_rect(fitz.Rect(60, y - 14, 540, y + 20), color=None,
                         fill=(1, 1, 1))
            pg.insert_text((72, y), "Paragrafo numero %d com texto comum." % i,
                           fontsize=11)
        blocos = _blocos(doc)
        self.assertFalse(any(b.imagem for b in blocos),
                         "retangulos brancos de fundo viraram recorte de imagem")

    def test_coluna_de_numeros_de_linha_e_removida(self):
        doc = fitz.open()
        pg = doc.new_page()
        pg.insert_text((60, 100), "1\n2\n3", fontname="cour", fontsize=9)
        pg.insert_text((80, 100), "x = 1\ny = 2\nprint(x + y)", fontname="cour",
                       fontsize=9)
        codigos = [b for b in _blocos(doc) if b.tipo == "codigo"]
        self.assertTrue(codigos)
        self.assertFalse(any(b.texto.replace("\n", "").strip().isdigit()
                             for b in codigos), [b.texto for b in codigos])

    def test_marcador_do_word_vira_lista(self):
        #  = marcador da fonte Symbol, como o extrator entrega os PDFs
        # do Word. Testado na estrutura que o PyMuPDF devolve por linha.
        from services.reflow import _RE_MARCADOR, _texto_da_linha
        linha = {"spans": [{"text": ""}, {"text": " Primeiro item da lista"}]}
        texto = _texto_da_linha(linha)
        self.assertTrue(texto.startswith("•"), repr(texto))
        self.assertTrue(_RE_MARCADOR.match(texto))

    def test_figuras_de_mesmo_tamanho_nao_somem_como_marca_dagua(self):
        doc = fitz.open()
        cores = ["red", "green", "blue", "orange", "purple", "gray"]
        for cor in cores:
            pg = doc.new_page()
            pg.insert_image(fitz.Rect(100, 300, 500, 500), stream=_png(cor))
            pg.insert_textbox(fitz.Rect(72, 80, 520, 280), FRASE * 4, fontsize=11)
        motor = MotorReflow(doc)
        visiveis = sum(1 for n in range(len(doc))
                       for b in motor.pagina(n).blocos if b.imagem)
        self.assertEqual(visiveis, len(cores))

    def test_logo_repetido_e_removido(self):
        doc = fitz.open()
        logo = _png("red", (200, 80))
        for _ in range(8):
            pg = doc.new_page()
            pg.insert_image(fitz.Rect(450, 20, 560, 64), stream=logo)
            pg.insert_textbox(fitz.Rect(72, 100, 520, 700), FRASE * 10, fontsize=11)
        motor = MotorReflow(doc)
        self.assertEqual(sum(1 for n in range(8)
                             for b in motor.pagina(n).blocos if b.imagem), 0)


def _caixa(pg, y, texto, fonte="tiro", tam=11, x0=72, x1=523, h=400):
    r = fitz.Rect(x0, y, x1, y + h)
    sobra = pg.insert_textbox(r, texto, fontname=fonte, fontsize=tam)
    return (r.y1 - sobra + 6) if sobra >= 0 else y + h


class TestClassificacao(unittest.TestCase):
    """Cada tipo de livro precisa cair no modo de exibicao certo."""

    def _tipo(self, montar, paginas=10):
        doc = fitz.open()
        for n in range(paginas):
            montar(doc.new_page(width=595, height=842), n)
        return MotorReflow(doc).render_detectado

    def test_romance_com_dialogos_e_prosa(self):
        def montar(pg, n):
            y = 80
            for _ in range(8):
                y = _caixa(pg, y, "- Voce vai embora amanha? - perguntou ela.", h=30)
                y = _caixa(pg, y, FRASE * 2, h=70)
        self.assertEqual(self._tipo(montar), "prosa")

    def test_livro_tecnico(self):
        def montar(pg, n):
            y = 70
            for s in range(3):
                y = _caixa(pg, y, "%d.%d Estrutura" % (n, s), "hebo", 15, h=26)
                y = _caixa(pg, y, FRASE * 2, "helv", 10.5, h=90)
        self.assertEqual(self._tipo(montar), "tecnico")

    def test_programacao(self):
        codigo = ("def carregar(caminho):\n    with open(caminho) as arq:\n"
                  "        return [l.strip() for l in arq]\n\nclass Leitor:\n"
                  "    def __init__(self, fonte):\n        self.fonte = fonte\n")

        def montar(pg, n):
            y = _caixa(pg, 70, FRASE * 3, h=120)
            y = _caixa(pg, y, codigo, "cour", 9.5, x0=90, h=130)
            _caixa(pg, y, FRASE * 3, h=140)
        self.assertEqual(self._tipo(montar), "programacao")

    def test_manual(self):
        def montar(pg, n):
            y = 70
            for i in range(1, 5):
                y = _caixa(pg, y, "%d. Conecte o cabo e aguarde o indicador." % i,
                           "helv", 10.5, h=30)
            y = _caixa(pg, y, "Atencao: nao remova a tampa ligada.", "helv", 10.5, h=26)
            _caixa(pg, y, "Cuidado: superficie quente.", "helv", 10.5, h=26)
        self.assertEqual(self._tipo(montar), "manual")

    def test_revista(self):
        def montar(pg, n):
            pg.insert_image(fitz.Rect(40, 40, 555, 330), stream=_png("teal", (900, 500)))
            _caixa(pg, 350, FRASE * 6, "tiro", 9.5, x0=40, x1=290, h=460)
            _caixa(pg, 350, FRASE * 6, "tiro", 9.5, x0=305, x1=555, h=460)
        self.assertEqual(self._tipo(montar), "revista")

    def test_hq(self):
        def montar(pg, n):
            pg.insert_image(pg.rect, stream=_png((200, 60 + n * 10, 90), (600, 850)))
            pg.insert_text((100, 120), "Onde voce estava?!", fontsize=12)
        self.assertEqual(self._tipo(montar), "hq")

    def test_fonte_do_latex_nao_e_formula(self):
        from services.reflow import _eh_matematica
        self.assertFalse(_eh_matematica({"font": "CMR10"}))
        self.assertFalse(_eh_matematica({"font": "CMBX12"}))
        self.assertTrue(_eh_matematica({"font": "CMMI10"}))
        self.assertTrue(_eh_matematica({"font": "CambriaMath"}))


class TestRealce(unittest.TestCase):

    def test_python_nao_herda_html_do_livro(self):
        self.assertNotEqual(realce.detectar("DATABASES = {\n  'a': 1\n}", "html"), "html")

    def test_html_continua_html(self):
        self.assertEqual(realce.detectar('<div class="x">oi</div>', "python"), "html")

    def test_arvore_de_diretorios(self):
        arvore = "/projeto\n  - __init__.py\n  - settings.py\n  - urls.py"
        self.assertEqual(realce.detectar(arvore), "arvore")


class TestRoteador(unittest.TestCase):

    CASOS = {
        "O que e uma ForeignKey?": "livro",
        "o que e o terror jacobino?": "livro",
        "como funciona o manage.py migrate": "livro",
        "Rodei manage.py migrate e deu OperationalError": "geral",
        "O livro fala de QuerySet mas meu codigo deu AttributeError": "hibrido",
        "pip install django falhou": "geral",
    }

    def test_rotas(self):
        for pergunta, esperado in self.CASOS.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(rotear(pergunta), esperado)


def _epub_minimo(caminho, capitulos=4):
    import zipfile
    par = "<p>" + FRASE * 3 + "</p>"
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:'
                   'names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="c.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        itens = espinha = ""
        for n in range(capitulos):
            z.writestr(f"c{n}.xhtml",
                       '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                       f"<h1>Capitulo {n + 1}</h1>{par * 6}</body></html>")
            itens += f'<item id="c{n}" href="c{n}.xhtml" media-type="application/xhtml+xml"/>'
            espinha += f'<itemref idref="c{n}"/>'
        z.writestr("c.opf",
                   '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
                   'unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/'
                   'elements/1.1/"><dc:identifier id="i">x</dc:identifier>'
                   '<dc:title>Livro EPUB de Teste</dc:title><dc:creator>Autora</dc:creator>'
                   f'</metadata><manifest>{itens}</manifest><spine>{espinha}</spine></package>')


class TestEpub(unittest.TestCase):

    def setUp(self):
        self.caminho = os.path.join(tempfile.mkdtemp(), "teste.epub")
        _epub_minimo(self.caminho)

    def test_paginacao_e_estavel(self):
        """Grifo e progresso apontam para paginas: abrir duas vezes tem que
        paginar igual, senao a "pagina 3" muda de lugar."""
        from services.pdf_service import abrir
        with abrir(self.caminho) as a, abrir(self.caminho) as b:
            self.assertGreater(len(a), 1)
            self.assertEqual(len(a), len(b))
            ultima = len(a) - 1
            self.assertEqual(a.load_page(ultima).get_text(), b.load_page(ultima).get_text())

    def test_metadados_e_reflow(self):
        from services.pdf_service import PDFService, abrir, eh_livro
        self.assertTrue(eh_livro(self.caminho))
        meta = PDFService.extrair_metadados(self.caminho)
        self.assertEqual(meta["titulo"], "Livro EPUB de Teste")
        with abrir(self.caminho) as doc:
            blocos = MotorReflow(doc).pagina(0).blocos
            self.assertTrue(any(b.tipo == "titulo" for b in blocos))
            self.assertTrue(any(b.tipo == "paragrafo" for b in blocos))


class TestLivroSemEstrutura(unittest.TestCase):
    """PDF gerado pelo Calibre: tudo numa fonte so, cabecalho no meio do texto."""

    def test_linha_de_codigo_pelo_conteudo(self):
        from services.reflow import _parece_linha_de_codigo
        self.assertTrue(_parece_linha_de_codigo("var ano = 2012;"))
        self.assertTrue(_parece_linha_de_codigo('document.write("oi");'))
        self.assertTrue(_parece_linha_de_codigo('");'))
        self.assertFalse(_parece_linha_de_codigo("importante experimentar alem das licoes."))
        self.assertFalse(_parece_linha_de_codigo("Variavel e um nome para um valor."))

    def test_frase_interrompida(self):
        from services.reflow import _frase_interrompida
        self.assertTrue(_frase_interrompida("e de dois cliques nele. O", "navegador deve abrir"))
        self.assertTrue(_frase_interrompida("falando numa", '"lingua" que ele'))
        self.assertFalse(_frase_interrompida("Fim do paragrafo.", "outro comeco"))

    def test_corpo_negrito_e_cabecalho_corrido(self):
        doc = fitz.open()
        for n in range(12):
            pg = doc.new_page()
            y = 80
            for _ in range(5):
                y = _caixa(pg, y, FRASE * 2, "hebo", 14, h=120)
            _caixa(pg, y, "%d" % (n + 10), "hebo", 14, h=20)
            _caixa(pg, y + 24, "E-book gerado especialmente para Fulano de Tal", "hebo", 14, h=20)
        motor = MotorReflow(doc)
        self.assertTrue(motor.corpo_negrito)
        blocos = motor.pagina(5).blocos
        self.assertFalse(any(b.tipo == "titulo" for b in blocos), [b.texto[:40] for b in blocos])
        self.assertFalse(any("E-book gerado" in b.texto for b in blocos))


_CORPO_OCR = [
    # (x, texto) -- primeira linha de cada paragrafo recuada, como no livro.
    (96, "A experiencia do usuario tornou-se um campo de estudos no ramo de"),
    (72, "desenvolvimento de projetos, principalmente na area digital, e a"),
    (72, "internet ampliou o uso dos computadores em empresas e em casa."),
    (96, "No entanto, esse cenario somente sera vantajoso para quem desen-"),
    (72, "volver interfaces de navegacao agradavel para o usuario final, e"),
    (72, "e papel do design cuidar de todos os aspectos dessa interacao."),
]
_CITACAO_OCR = [
    "As pessoas estao cada vez menos pacientes com paginas que demoram",
    "para carregar, e o mesmo se aplica a aplicativos e a sites lentos",
    "que fazem o usuario desistir. (Teixeira, 2014, p. 158)",
]


def _linha_ocr(pg, x, y, texto, fonte, tamanho, invisivel, oscila=True):
    """Escreve palavra a palavra, cada uma num tamanho -- como o ABBYY
    grava a camada de texto (o tamanho de cada palavra e uma estimativa)."""
    # Oscilacao medida no livro real: 14,3 / 19,7 / 15,0 pt na mesma linha.
    for i, palavra in enumerate(texto.split()):
        t = tamanho * (1 + (0.32 if i % 4 == 1 else -0.05 if i % 4 == 2 else 0)) \
            if oscila else tamanho
        # Com o espaco: o ABBYY grava o espaco como texto (num tamanho
        # absurdo, alias) -- e o que separa as palavras na extracao.
        pg.insert_text((x, y), palavra + " ", fontname=fonte, fontsize=t,
                       render_mode=3 if invisivel else 0)
        x += fitz.get_text_length(palavra + " ", fontname=fonte, fontsize=tamanho)


def _pagina_ocr(pg, invisivel, figura=True):
    _linha_ocr(pg, 72, 80, "1.2 Design centrado no usuario", "helv", 17, invisivel)
    y = 120
    for x, texto in _CORPO_OCR[:3]:
        _linha_ocr(pg, x, y, texto, "tiro", 14, invisivel)
        y += 21
    y += 8
    for texto in _CITACAO_OCR:
        _linha_ocr(pg, 96, y, texto, "helv", 10, invisivel)
        y += 17
    y += 12
    for x, texto in _CORPO_OCR[3:]:
        _linha_ocr(pg, x, y, texto, "tiro", 14, invisivel)
        y += 21
    if figura and not invisivel:
        # A ilustracao so existe na FOTO da pagina, como no Acrobat/OCRmyPDF.
        pg.draw_rect(fitz.Rect(150, 520, 450, 700), color=(0, 0, 0), fill=(0.2, 0.3, 0.6))


def _livro_escaneado_com_ocr(paginas=6, figura=True):
    """Foto da pagina inteira + camada de texto invisivel por cima."""
    doc = fitz.open()
    for _ in range(paginas):
        rascunho = fitz.open()
        _pagina_ocr(rascunho.new_page(width=595, height=842), False, figura)
        foto = rascunho[0].get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png")
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=foto)
        _pagina_ocr(pg, True, figura)
    return doc


class TestCamadaOcr(unittest.TestCase):
    """Escaneado que ja traz o texto do OCR (ABBYY FineReader & cia)."""

    @classmethod
    def setUpClass(cls):
        cls.motor = MotorReflow(_livro_escaneado_com_ocr())
        cls.blocos = cls.motor.pagina(2).blocos

    def _tipos(self, tipo):
        return [b for b in self.blocos if b.tipo == tipo]

    def test_reconhece_a_camada(self):
        self.assertTrue(self.motor.camada_ocr)
        self.assertNotEqual(self.motor.render_detectado, "hq")
        self.assertFalse(self.motor.escaneado_com_texto)

    def test_tamanho_oscilando_nao_faz_titulo(self):
        titulos = self._tipos("titulo")
        self.assertEqual([t.texto for t in titulos], ["1.2 Design centrado no usuario"])

    def test_linhas_viram_paragrafos_inteiros(self):
        paragrafos = self._tipos("paragrafo")
        self.assertEqual(len(paragrafos), 2, [p.texto[:50] for p in paragrafos])
        self.assertIn("ramo de desenvolvimento", paragrafos[0].texto)
        # hifen de quebra de linha desfeito
        self.assertIn("quem desenvolver interfaces", paragrafos[1].texto)

    def test_citacao_em_letra_menor_fica_inteira(self):
        citacoes = self._tipos("citacao")
        self.assertEqual(len(citacoes), 1, [c.texto[:50] for c in citacoes])
        self.assertTrue(citacoes[0].texto.endswith("(Teixeira, 2014, p. 158)"))

    def test_figura_que_so_existe_na_foto_aparece(self):
        imagens = self._tipos("imagem")
        self.assertEqual(len(imagens), 1)
        self.assertEqual(self.blocos[-1].tipo, "imagem")

    def test_sem_figura_nada_vira_imagem(self):
        motor = MotorReflow(_livro_escaneado_com_ocr(figura=False))
        self.assertFalse(any(b.imagem for b in motor.pagina(1).blocos))

    def test_pdf_nativo_nao_e_camada_ocr(self):
        doc = fitz.open()
        for _ in range(6):
            _pagina_ocr(doc.new_page(width=595, height=842), False, figura=False)
        self.assertFalse(MotorReflow(doc).camada_ocr)

    def test_detalhes_do_texto(self):
        from services.reflow import _RE_MARCADOR, _tamanho_tipico
        # "p. 133)" e citacao de pagina, nao item "p." de lista
        self.assertIsNone(_RE_MARCADOR.match("p. 133), nao e o numero"))
        self.assertTrue(_RE_MARCADOR.match("a) primeiro item"))
        # mediana, nao o maximo: um espaco de 20 pt nao conta
        linha = {"spans": [{"text": "corpo", "size": 14.5}, {"text": " ", "size": 20.9},
                           {"text": "de", "size": 19.7}, {"text": "texto", "size": 14.7}]}
        self.assertEqual(_tamanho_tipico(linha), 14.7)

    def test_pagina_so_de_imagem_nao_passa_pelo_ocr(self):
        # Abertura de capitulo / ilustracao: o programa de OCR ja leu o que
        # havia; o OCR do Windows so cuspiria letras soltas do desenho.
        doc = _livro_escaneado_com_ocr()
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=_png("navy", (600, 850)))
        motor = MotorReflow(doc)
        self.assertTrue(motor.camada_ocr)
        resultado = motor.pagina(len(doc) - 1)
        self.assertTrue(resultado.digitalizada)
        self.assertEqual([b.tipo for b in resultado.blocos], ["imagem"])

    def test_numero_da_secao_volta_pelo_sumario(self):
        motor = MotorReflow(_livro_escaneado_com_ocr(paginas=4, figura=False))
        motor._numeros_secao = {"o design centrado no usuario": "1.1"}
        # o OCR comeu o numero miudo
        self.assertEqual(motor._numerar_pelo_sumario("O design centrado no usuario"),
                         "1.1 O design centrado no usuario")
        # ... ou o entortou ("11", "l.1")
        self.assertEqual(motor._numerar_pelo_sumario("11 O design centrado no usuario"),
                         "1.1 O design centrado no usuario")
        # numero bem formado e de confianca: nao e trocado
        self.assertEqual(motor._numerar_pelo_sumario("2.4 O design centrado no usuario"),
                         "2.4 O design centrado no usuario")
        self.assertEqual(motor._numerar_pelo_sumario("Outro assunto"), "Outro assunto")


class TestCorrecaoOcr(unittest.TestCase):
    """Trocas tipicas do OCR, aprendidas com o vocabulario do proprio livro."""

    @classmethod
    def setUpClass(cls):
        from collections import Counter
        from services.reflow import _mapa_de_correcoes
        vocabulario = Counter({
            "de": 900, "dc": 12, "em": 300, "cm": 3, "bugs": 6, "hugs": 1,
            "fluxo": 8, "Huxo": 1, "software": 20, "sofiware": 1, "um": 400, "urn": 2,
            "uma": 500, "urna": 4, "hit": 3, "bit": 40, "estruturada": 2, "estrutu": 1,
            "rada": 1, "DC": 2})
        cls.correcoes = _mapa_de_correcoes(vocabulario)

    def _corrigir(self, texto):
        from services.reflow import _corrigir_texto_ocr
        return _corrigir_texto_ocr(texto, *self.correcoes)

    def test_trocas_aprendidas_no_livro(self):
        self.assertEqual(self._corrigir("O sofiware tern hugs dc interface"),
                         "O software tern bugs de interface")
        self.assertEqual(self._corrigir("Dc acordo com urn Huxo"), "De acordo com um fluxo")
        self.assertEqual(self._corrigir("cm seguida"), "em seguida")

    def test_palavras_certas_ficam(self):
        # unidade depois de numero, sigla, e palavra real que viraria outra
        self.assertEqual(self._corrigir("mede 10 cm de altura"), "mede 10 cm de altura")
        self.assertEqual(self._corrigir("corrente DC continua"), "corrente DC continua")
        self.assertEqual(self._corrigir("a urna e o cache hit"), "a urna e o cache hit")

    def test_padroes_impossiveis_em_portugues(self):
        self.assertEqual(self._corrigir("Eles sâo e nâo poderíam"), "Eles são e não poderiam")
        self.assertEqual(self._corrigir("Eles saíam e caíam"), "Eles saíam e caíam")
        self.assertEqual(self._corrigir("Fim. 0 usuario sabe"), "Fim. O usuario sabe")

    def test_hifen_perdido_na_quebra(self):
        self.assertEqual(self._corrigir("uma lista estrutu rada aqui"),
                         "uma lista estruturada aqui")


def _pagina_com_chamada(pg, marca="1", nota=True, depois_de="Norman"):
    """Paragrafo com chamada sobrescrita e a nota no pe da pagina."""
    pg.insert_textbox(fitz.Rect(72, 80, 523, 300), FRASE * 4, fontname="tiro", fontsize=11)
    antes = "O conceito de affordance foi popularizado por " + depois_de
    pg.insert_text((72, 320), antes, fontname="tiro", fontsize=11)
    x = 72 + fitz.get_text_length(antes, fontname="tiro", fontsize=11)
    pg.insert_text((x, 316), marca, fontname="tiro", fontsize=7)
    x += fitz.get_text_length(marca, fontname="tiro", fontsize=7)
    pg.insert_text((x, 320), " e depois ampliado por outros autores da area.",
                   fontname="tiro", fontsize=11)
    pg.insert_textbox(fitz.Rect(72, 335, 523, 600), FRASE * 3, fontname="tiro", fontsize=11)
    if nota:
        pg.insert_text((72, 780), marca + " NORMAN, D. O design do dia a dia. Rocco, 2006.",
                       fontname="tiro", fontsize=8)


class TestNotasDeRodape(unittest.TestCase):

    def _blocos_com_chamada(self, **opcoes):
        doc = fitz.open()
        for _ in range(4):
            _pagina_com_chamada(doc.new_page(width=595, height=842), **opcoes)
        return MotorReflow(doc).pagina(1).blocos

    def test_chamada_vira_link_para_a_nota(self):
        blocos = self._blocos_com_chamada()
        com_nota = [b for b in blocos if b.notas]
        self.assertEqual(len(com_nota), 1, [(b.tipo, b.texto[:40]) for b in blocos])
        inicio, fim, texto = com_nota[0].notas[0]
        self.assertEqual(com_nota[0].texto[inicio - 6:fim], "Norman1")
        self.assertEqual(texto, "NORMAN, D. O design do dia a dia. Rocco, 2006.")

    def test_numero_pequeno_sem_nota_nao_vira_link(self):
        # "m2" de area, expoente: nao ha nota "2" na pagina
        blocos = self._blocos_com_chamada(marca="2", nota=False, depois_de="100 m")
        self.assertFalse(any(b.notas for b in blocos))
        # ... e, elevado, volta a ser expoente em vez de "100 m2"
        self.assertTrue(any("100 m² e depois" in b.texto for b in blocos))


_SUMARIO_IMPRESSO = [
    ("1 Introducao", 1), ("1.1 Primeiros passos", 2), ("1.2 Conceitos basicos", 4),
    ("1.3 Leituras complementares", 5), ("2 Metodos de pesquisa", 7),
    ("2.1 Coleta de dados", 8), ("2.2 Analise dos resultados", 10),
    ("2.3 Leituras complementares", 12),
]


def _livro_com_sumario_impresso(margem=True, paginas_texto=14):
    """Capa + sumario impresso; a numeracao impressa (1, 2, ...) so comeca
    na terceira pagina do PDF -- deslocamento de 2."""
    doc = fitz.open()
    doc.new_page(width=595, height=842).insert_text(
        (72, 300), "MANUAL DE PESQUISA", fontname="tiro", fontsize=28)
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((72, 80), "Sumario", fontname="tiro", fontsize=18)
    for i, (titulo, impressa) in enumerate(_SUMARIO_IMPRESSO):
        pg.insert_text((72, 130 + i * 22), titulo + " " + "." * 30, fontname="tiro", fontsize=11)
        pg.insert_text((500, 130 + i * 22), str(impressa), fontname="tiro", fontsize=11)
    titulos = {}
    for titulo, impressa in _SUMARIO_IMPRESSO:
        titulos.setdefault(impressa, titulo)
    for impressa in range(1, paginas_texto + 1):
        pg = doc.new_page(width=595, height=842)
        y = 80
        if impressa in titulos:
            pg.insert_text((72, y), titulos[impressa], fontname="tiro", fontsize=18)
            y += 40
        _caixa(pg, y, FRASE * 6)
        if margem:
            pg.insert_text((290, 815), str(impressa), fontname="tiro", fontsize=9)
    return doc


_TITULOS_SEM_SUMARIO = ["Introducao ao tema", "Historia do metodo", "Ferramentas basicas",
                        "Estudos de caso", "Resultados obtidos", "Consideracoes finais"]


def _livro_sem_sumario():
    doc = fitz.open()
    for titulo in _TITULOS_SEM_SUMARIO:
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((72, 90), titulo, fontname="tiro", fontsize=20)
        _caixa(pg, 130, FRASE * 8)
    return doc


class TestSumario(unittest.TestCase):
    """Sumario montado quando o PDF nao traz um embutido."""

    ESPERADO = [[1, "1 Introducao", 3], [2, "1.1 Primeiros passos", 4],
                [2, "1.2 Conceitos basicos", 6], [2, "1.3 Leituras complementares", 7],
                [1, "2 Metodos de pesquisa", 9], [2, "2.1 Coleta de dados", 10],
                [2, "2.2 Analise dos resultados", 12], [2, "2.3 Leituras complementares", 14]]

    def test_sumario_impresso_com_numero_na_margem(self):
        from services import sumario
        self.assertEqual(sumario.sumario_impresso(_livro_com_sumario_impresso()),
                         self.ESPERADO)

    def test_sumario_impresso_sem_numero_na_margem(self):
        # Deslocamento descoberto pelos proprios titulos -- sem contar o
        # titulo escrito na pagina do sumario.
        from services import sumario
        self.assertEqual(sumario.sumario_impresso(_livro_com_sumario_impresso(margem=False)),
                         self.ESPERADO)

    def test_numeros_de_secao(self):
        from services import sumario
        mapa = sumario.numeros_de_secao(_livro_com_sumario_impresso())
        self.assertEqual(mapa.get("primeiros passos"), "1.1")
        # aparece com dois numeros (1.3 e 2.3): ambiguo, fica de fora
        self.assertNotIn("leituras complementares", mapa)

    def test_livro_sem_sumario_usa_os_titulos(self):
        from services import sumario
        doc = _livro_sem_sumario()
        self.assertEqual(sumario.sumario_impresso(doc), [])
        itens = sumario.sumario_por_titulos(MotorReflow(doc), pausa=0)
        self.assertEqual([[t, p] for _n, t, p in itens],
                         [[t, n + 1] for n, t in enumerate(_TITULOS_SEM_SUMARIO)])

    def test_sumario_montado_fica_guardado(self):
        from services import sumario
        caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_sumario_"), "livro.pdf")
        _livro_sem_sumario().save(caminho)
        doc = fitz.open(caminho)
        try:
            self.assertTrue(sumario.precisa_titulos(doc))
            itens = sumario.montar_por_titulos(MotorReflow(doc))
            self.assertEqual(sumario.origem(doc), "titulos")
            self.assertFalse(sumario.precisa_titulos(doc))
            self.assertEqual(sumario.obter(doc), itens)
        finally:
            doc.close()

    def test_extracao_quebrada_nao_vira_sumario(self):
        # Versalete partido letra a letra e duas colunas fundidas (livro
        # real): melhor nenhum sumario impresso que um ilegivel.
        from services import sumario
        quebrado = [("F RAMEWORK D", 9), ("C ONFIGURACAO", 12),
                    ("I H , D ! ........ C ONCLUSAO DO C", 23), ("Introducao", 30),
                    ("Camada model", 40)]
        self.assertFalse(sumario._parece_sumario(quebrado, 130))
        self.assertFalse(sumario._entrada_ruim("CAPITULO I INTRODUCAO"))
        self.assertFalse(sumario._entrada_ruim("Apendice A e anexo B"))
        # destaque que nao e secao
        self.assertTrue(sumario._parece_frase("Pronto!"))
        self.assertTrue(sumario._parece_frase("https://exemplo.com/blog/"))
        self.assertFalse(sumario._parece_frase("Mas o que e slug?"))

    def test_sumario_embutido_tem_prioridade(self):
        from services import sumario
        doc = _livro_com_sumario_impresso()
        doc.set_toc([[1, "Capitulo embutido", 3]])
        self.assertEqual(sumario.obter(doc), [[1, "Capitulo embutido", 3]])
        self.assertEqual(sumario.origem(doc), "embutido")


class TestDiversos(unittest.TestCase):

    def test_modo_livre_antigo_vira_rolagem_continua(self):
        from configuracoes import MODO_LIVRE, MODO_VIRADA_PADRAO, normalizar_modo_virada
        self.assertEqual(normalizar_modo_virada("Livre"), MODO_LIVRE)
        self.assertEqual(normalizar_modo_virada("modo-que-nao-existe"), MODO_VIRADA_PADRAO)

    def test_regex_de_citacao_nao_trava(self):
        inicio = time.time()
        _RE_ABNT_PARENTESES.search("(" + "SILVA ; " * 40)
        self.assertLess(time.time() - inicio, 0.5)
        m = _RE_ABNT_PARENTESES.search("(SILVA et al., 2015)")
        self.assertIsNotNone(m)

    def test_exportar_markdown(self):
        md = gerar_markdown({"titulo": "Livro", "autor": "Autora"},
                            [(4, "trecho grifado", "")], [(4, "minha nota")],
                            [(9, "")], [[1, "Capitulo 1", 1], [1, "Capitulo 2", 5]])
        self.assertIn("### Capitulo 2", md)
        self.assertIn("> trecho grifado", md)
        self.assertIn("minha nota", md)
        self.assertIn("Página 10", md)


# As fontes embutidas do PDF nao tem travessao; estas (do sistema) tem.
_FONTE_COM_TRAVESSAO = next((c for c in (
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "times.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf") if os.path.exists(c)), None)


def _linhas(pg, linhas, y=100, passo=15, tamanho=11, arquivo=None):
    """Linhas em posicoes exatas: (x, texto). Devolve o y seguinte."""
    for x, texto in linhas:
        if arquivo:
            pg.insert_text((x, y), texto, fontsize=tamanho, fontname="sistema",
                           fontfile=arquivo)
        else:
            pg.insert_text((x, y), texto, fontsize=tamanho, fontname="tiro")
        y += passo
    return y


_CHEIA = "linha cheia de texto corrido que vai de uma margem ate a outra da coluna sem"


class TestParagrafosEHifens(unittest.TestCase):
    """Regras de montagem do paragrafo: recuo, hifen de fim de linha, travessao."""

    def _motor(self, montar, paginas=6):
        doc = fitz.open()
        for n in range(paginas):
            montar(doc.new_page(width=595, height=842), n)
        return MotorReflow(doc)

    def _paragrafos(self, montar, pagina=2):
        return [b.texto for b in self._motor(montar).pagina(pagina).blocos
                if b.tipo == "paragrafo"]

    def test_recuo_da_primeira_linha_abre_paragrafo(self):
        def montar(pg, n):
            y = 100
            for _ in range(4):
                y = _linhas(pg, [(96, "Primeira " + _CHEIA), (72, _CHEIA + " parar e"),
                                 (72, "termina aqui com a largura quase toda ocupada pelo texto.")], y)
        paragrafos = self._paragrafos(montar)
        self.assertEqual(len(paragrafos), 4, paragrafos)

    def test_hifen_de_enclise_e_de_endereco_ficam(self):
        def montar(pg, n):
            _linhas(pg, [
                (72, "Este apendice mostra muitos exemplos e voce pode sempre usá-"),
                (72, "la em seus proprios testes; a pagina original fica no endereco"),
                (72, "http://bit.ly/getting-started-"),
                (72, "with-sql e a quebra comum de silaba continua sendo desfei-"),
                (72, "ta como sempre foi, sem deixar o traco no meio da palavra.")])
        texto = " ".join(self._paragrafos(montar))
        self.assertIn("usá-la", texto)
        self.assertIn("getting-started-with-sql", texto)
        self.assertIn("desfeita", texto)

    @unittest.skipUnless(_FONTE_COM_TRAVESSAO, "sem fonte com travessao")
    def test_travessao_no_meio_da_frase_nao_vira_lista(self):
        def montar(pg, n):
            _linhas(pg, arquivo=_FONTE_COM_TRAVESSAO, linhas=[
                (72, "A primeira mencao conhecida de um quadrado magico desse tipo"),
                (72, "— um quadrado de ordem tres — e de um texto chines muito antigo"),
                (72, "que os historiadores situam por volta do seculo sete antes de Cristo.")])
        blocos = self._motor(montar).pagina(2).blocos
        self.assertFalse(any(b.tipo == "lista" for b in blocos), [(b.tipo, b.texto) for b in blocos])
        self.assertEqual(len([b for b in blocos if b.tipo == "paragrafo"]), 1)

    @unittest.skipUnless(_FONTE_COM_TRAVESSAO, "sem fonte com travessao")
    def test_falas_de_dialogo_sao_paragrafos_e_nao_lista(self):
        def montar(pg, n):
            y = 100
            for _ in range(6):
                y = _linhas(pg, [
                    (96, "— Voce vai mesmo embora amanha cedo? — perguntou ela, sem olhar."),
                    (96, "— Vou. Ja esta tudo arrumado e o carro vem me buscar as seis horas"),
                    (72, "da manha, antes de o sol nascer."),
                    (96, "Ela ficou em silencio por um longo tempo, olhando a chuva cair la fora"),
                    (72, "e pensando em tudo o que ainda queria dizer a ele.")], y,
                    arquivo=_FONTE_COM_TRAVESSAO)
        motor = self._motor(montar)
        self.assertTrue(motor.travessao_dialogo)
        blocos = motor.pagina(2).blocos
        self.assertFalse(any(b.tipo == "lista" for b in blocos), [(b.tipo, b.texto) for b in blocos])
        falas = [b.texto for b in blocos if b.texto.startswith("—")]
        self.assertEqual(len(falas), 12, falas)
        self.assertTrue(any(f.endswith("antes de o sol nascer.") for f in falas), falas)

    def test_cabecalho_colado_respeita_mencao_de_verdade(self):
        motor = MotorReflow(fitz.open())
        motor.recorrentes_corpo = {"Casa do Código"}
        motor._re_cabecalhos = None
        tirar = motor._tirar_cabecalho_colado
        self.assertEqual(tirar("Casa do Código Há a tecla de atalho para abrir."),
                         "Há a tecla de atalho para abrir.")
        self.assertEqual(tirar("Faça tabuadas Casa do Código Nesse momento, o código é este."),
                         "Faça tabuadas Nesse momento, o código é este.")
        self.assertEqual(tirar("no console do Chrome Casa do Código não haverá erro."),
                         "no console do Chrome não haverá erro.")
        for fica in ("Conheça os livros da Casa do Código Editora neste endereço.",
                     "O Casa do Código Futebol Clube completou cem anos.",
                     "Veja outros livros na Casa do Código."):
            self.assertEqual(tirar(fica), fica)

    def test_linha_de_codigo_repetida_nao_e_cabecalho(self):
        from services.reflow import _RE_ASSINATURA_DE_CODIGO as codigo
        for linha in ("var ano = #;", "for(var i = #; i < segredos.length; i = i + #) {",
                      "desenhaquadradoverde(x, #);", "var botaoclicado = function() {"):
            self.assertTrue(codigo.search(linha), linha)
        for cabecalho in ("casa do código", "capítulo #. comece a programar hoje",
                          "e-book gerado especialmente para fulano de tal - fulano#@gma"):
            self.assertFalse(codigo.search(cabecalho), cabecalho)

    def test_tamanho_infinito_do_epub_e_corrigido(self):
        from services.reflow import _consertar
        doc = fitz.open()
        pg = doc.new_page(width=400, height=600)
        dados = _consertar({"width": 4.29e9, "height": 4.29e9, "blocks": []}, pg)
        self.assertEqual((dados["width"], dados["height"]), (400, 600))


def _livro_nativo(montar, paginas=6):
    """Livro de texto nativo; `montar(pg)` desenha a pagina 2 (indice 2)."""
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page(width=595, height=842)
        if n == 2:
            montar(pg)
        else:
            _caixa(pg, 80, FRASE * 8)
    return doc


class TestCapaEmLivroNativo(unittest.TestCase):

    def test_capa_de_livro_nativo_sai_so_como_imagem(self):
        # A capa e uma imagem com letreiro: o OCR lia "COMPETENTE O
        # suncltNTt" e trocava a capa por titulos de lixo.
        rascunho = fitz.open()
        capa = rascunho.new_page(width=595, height=842)
        capa.draw_rect(capa.rect, fill=(0.1, 0.1, 0.4))
        capa.insert_text((60, 300), "HISTORIAS DA", fontsize=48, color=(1, 1, 1))
        capa.insert_text((60, 360), "MATEMATICA", fontsize=48, color=(1, 1, 1))
        capa.insert_text((60, 420), "Da contagem nos dedos a inteligencia artificial",
                         fontsize=20, color=(1, 1, 1))
        foto = capa.get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png")
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=foto)
        for _ in range(6):
            _caixa(doc.new_page(width=595, height=842), 80, FRASE * 8)
        motor = MotorReflow(doc)
        self.assertTrue(motor.texto_nativo)
        resultado = motor.pagina(0)
        self.assertTrue(resultado.digitalizada)
        self.assertEqual([b.tipo for b in resultado.blocos], ["imagem"])

    def test_livro_so_de_imagens_nao_e_nativo(self):
        doc = fitz.open()
        for _ in range(6):
            pg = doc.new_page(width=595, height=842)
            pg.insert_image(pg.rect, stream=_png("navy", (600, 850)))
        self.assertFalse(MotorReflow(doc).texto_nativo)


def _texto_com_marca(pg, y, antes, marca, depois, desvio=-4, tamanho_marca=7):
    """`antes` + marca miuda (elevada: desvio < 0; rebaixada: > 0) + `depois`."""
    pg.insert_text((72, y), antes, fontname="tiro", fontsize=11)
    x = 72 + fitz.get_text_length(antes, fontname="tiro", fontsize=11)
    pg.insert_text((x, y + desvio), marca, fontname="tiro", fontsize=tamanho_marca)
    x += fitz.get_text_length(marca, fontname="tiro", fontsize=tamanho_marca)
    pg.insert_text((x, y), depois, fontname="tiro", fontsize=11)


class _DocFalso:
    """So o que a tabela de ligaduras consulta: paginas de texto e metadados."""

    class _Pagina:
        def __init__(self, texto):
            self.texto = texto

        def get_text(self, *_a, **_k):
            return self.texto

    def __init__(self, paginas, metadata=None):
        self.paginas = paginas
        self.metadata = metadata or {}

    def __len__(self):
        return len(self.paginas)

    def load_page(self, numero):
        return self._Pagina(self.paginas[numero])


class TestLigadurasDoEpub(unittest.TestCase):
    """O MuPDF troca ligaduras por um caractere qualquer ao paginar o EPUB."""

    EPUB = ["O paraiso infinito e o problema dos 36 oficiais.\n"
            "Leonardo baseou sua Última ceia numa composicao.\n",
            "O sueco Mittag-Leffler refletiu sobre o infinito.\n"
            "A formula n(n2 + 1)/2 define o fluxo.\n"] + [
            "Mittag-Leffler e o infinito refletido.\n"] * 3

    @classmethod
    def setUpClass(cls):
        import json
        from services import pdf_service
        cls.servico = pdf_service
        # fi -> "\x7f" (titulos) e "Ö"; fl -> "Ø"; ffl -> "Ú" (que tambem e
        # letra de verdade em "Última"); o 2 da formula -> "Ɓ".
        cls.pdf = [p.replace("Leffler", "LeÚer").replace("fi", "Ö").replace("fl", "Ø")
                   .replace("n2", "nƁ") for p in cls.EPUB]
        cls.pdf[0] = cls.pdf[0].replace("inÖnito", "in\x7fnito")
        cls.tabela = pdf_service._descobrir_ligaduras(_DocFalso(cls.EPUB), _DocFalso(cls.pdf))
        cls.doc = _DocFalso(cls.pdf, {
            "producer": pdf_service._PRODUTOR_EPUB,
            "keywords": pdf_service._MARCA_LIGADURAS + json.dumps(cls.tabela)})

    def test_ligadura_que_sai_como_caractere_de_controle(self):
        self.assertEqual(self.tabela.get("\x7f"), "fi")
        self.assertEqual(self.tabela.get("Ö"), "fi")
        self.assertEqual(self.tabela.get("Ɓ"), "2")

    def test_letra_de_verdade_nao_e_trocada_no_comeco_da_palavra(self):
        self.assertNotIn("Ú", self.tabela)
        self.assertEqual(self.tabela.get("meio:Ú"), "ffl")
        for numero, esperado in enumerate(self.EPUB):
            self.assertEqual(self.servico.texto_da_pagina(self.doc, numero), esperado)

    def test_ligadura_no_comeco_do_trecho_usa_o_trecho_anterior(self):
        # o extrator parte a linha na ligadura: "Mittag-Le" | "Úer"
        consertar = self.servico.consertar_texto
        self.assertEqual(consertar(self.doc, "Úer", "Mittag-Le"), "ffler")
        self.assertEqual(consertar(self.doc, "Última", "sua "), "Última")


class TestNotasComAsteriscoEExpoentes(unittest.TestCase):

    def _blocos(self, montar):
        return MotorReflow(_livro_nativo(montar)).pagina(2).blocos

    def test_nota_com_asterisco_em_letra_menor_nao_e_lista(self):
        def montar(pg):
            y = _caixa(pg, 80, FRASE * 3)
            pg.insert_text((72, y + 20), "O trabalho era proibido pela Igreja.* Tambem fica "
                           "explicado o nome da terca.", fontname="tiro", fontsize=11)
            _caixa(pg, y + 40, FRASE * 3)
            pg.insert_text((72, 700), "* Em italiano, os dias uteis sao chamados feriali.\n"
                           "** Ja discutimos essa questao em outro capitulo.\n"
                           "*** Ver a saga dos numeros imaginarios.",
                           fontname="tiro", fontsize=8)
        blocos = self._blocos(montar)
        self.assertFalse(any(b.tipo == "lista" for b in blocos),
                         [(b.tipo, b.texto[:40]) for b in blocos])
        notas = [b.texto for b in blocos if b.tipo == "nota"]
        self.assertEqual(len(notas), 3, notas)
        self.assertTrue(notas[1].startswith("** Ja discutimos"))
        # a chamada "Igreja.*" abre a nota "*"
        com_link = [b for b in blocos if b.notas]
        self.assertEqual(len(com_link), 1)
        inicio, fim, texto = com_link[0].notas[0]
        self.assertEqual(com_link[0].texto[inicio - 7:fim], "Igreja.*")
        self.assertEqual(texto, "Em italiano, os dias uteis sao chamados feriali.")

    def test_nota_com_asterisco_no_corpo_do_texto(self):
        # Mesmo tamanho do texto: e nota porque esta sozinha e a pagina tem
        # a chamada ("traduzida*").
        def montar(pg):
            pg.insert_text((72, 100), "A palavra foi traduzida* de forma livre nesta edicao.",
                           fontname="tiro", fontsize=11)
            _caixa(pg, 120, FRASE * 4)
            pg.insert_text((72, 700), "* Nota do tradutor: no original, a palavra e outra.",
                           fontname="tiro", fontsize=11)
        blocos = self._blocos(montar)
        self.assertEqual([b.tipo for b in blocos if b.texto.startswith("*")], ["nota"])

    def test_lista_com_asterisco_continua_lista(self):
        def montar(pg):
            _caixa(pg, 80, FRASE * 2)
            for i, item in enumerate(("* primeiro item da lista de compras",
                                      "* segundo item da lista de compras",
                                      "* terceiro item da lista de compras")):
                pg.insert_text((72, 200 + i * 30), item, fontname="tiro", fontsize=8)
        blocos = self._blocos(montar)
        self.assertEqual([b.tipo for b in blocos if b.texto.startswith("*")], ["lista"] * 3)

    def test_expoente_e_indice_sem_nota_nao_ficam_colados(self):
        def montar(pg):
            _texto_com_marca(pg, 100, "O teorema diz que a soma a", "2",
                             " e sempre positiva no caso real.")
            _texto_com_marca(pg, 140, "Desta forma temos que f", "3",
                             " = 2 na sequencia de Fibonacci.", desvio=3)
            _texto_com_marca(pg, 180, "Um numero muito grande como 10", "23",
                             " bytes de informacao.")
            _caixa(pg, 220, FRASE * 4)
        texto = " ".join(b.texto for b in self._blocos(montar))
        self.assertIn("soma a² e sempre", texto)
        self.assertIn("que f₃ = 2", texto)
        self.assertIn("como 10²³ bytes", texto)

    def test_chamadas_proximas_sao_todas_achadas(self):
        from services.reflow import _localizar_chamadas
        texto = "a soma f1 x f2 + f2 x f3 da certo"
        chamadas = [(" soma f1", "1", -1), ("oma f1 x f2", "2", -1),
                    (" x f2 + f2", "2", -1), (" + f2 x f3", "3", -1)]
        self.assertEqual([texto[i:f] for i, f, _m, _s in _localizar_chamadas(texto, chamadas)],
                         ["1", "2", "2", "3"])


class TestLegendasEFimDeParagrafo(unittest.TestCase):

    def _blocos(self, montar):
        return MotorReflow(_livro_nativo(montar)).pagina(2).blocos

    def test_legenda_nao_vira_comeco_do_paragrafo_seguinte(self):
        def montar(pg):
            y = _caixa(pg, 80, FRASE * 3)
            _linhas(pg, [(180, "Figura 3.5 - Procurando e abrindo arquivos."),
                         (72, "Depois de abrir o arquivo, " + _CHEIA),
                         (72, _CHEIA + " parar e"),
                         (72, "termina aqui com a largura quase toda ocupada pelo texto.")], y + 30)
        blocos = self._blocos(montar)
        resumo = [(b.tipo, b.texto[:50]) for b in blocos]
        figura = [b for b in blocos if b.texto.startswith("Figura 3.5")]
        self.assertEqual(len(figura), 1, resumo)
        self.assertEqual(figura[0].texto, "Figura 3.5 - Procurando e abrindo arquivos.", resumo)
        self.assertEqual(figura[0].tipo, "legenda", resumo)
        self.assertTrue(any(b.tipo == "paragrafo" and b.texto.startswith("Depois de abrir")
                            for b in blocos), resumo)

    def test_legenda_citada_no_fim_da_linha_continua_no_paragrafo(self):
        # "...conforme ilustra a" | "Figura 2.1 - ..." e a frase continuando.
        def montar(pg):
            _linhas(pg, [(72, _CHEIA + " conforme ilustra a"),
                         (72, "Figura 2.1 - que aparece logo adiante e mostra o resultado final,"),
                         (72, "e o texto corrido segue normalmente depois dela ate acabar aqui.")])
            _caixa(pg, 200, FRASE * 3)
        blocos = self._blocos(montar)
        self.assertTrue(any("ilustra a Figura 2.1" in b.texto for b in blocos),
                        [(b.tipo, b.texto[:60]) for b in blocos])

    def test_legenda_achatada_e_separada_da_frase_seguinte(self):
        from services.reflow import _separar_legenda
        antes, legenda, depois = _separar_legenda(
            "O resultado e previsivel: Figura 1.6: Resultado das nossas mudancas "
            "Repare que o titulo mudou de cor.")
        self.assertEqual(antes, "O resultado e previsivel:")
        self.assertEqual(legenda, "Figura 1.6: Resultado das nossas mudancas")
        self.assertEqual(depois, "Repare que o titulo mudou de cor.")
        # figura apenas citada: nada a separar
        self.assertIsNone(_separar_legenda("Como mostra a Figura 2: Ela tem tres partes."))

    def test_linha_curta_seguida_de_maiuscula_fecha_o_paragrafo(self):
        # Paragrafos sem recuo e sem espaco entre eles: o unico sinal e a
        # ultima linha curta.
        def montar(pg):
            _linhas(pg, [(72, "Comeco " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "termina aqui."),
                         (72, "Outro " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "acaba neste ponto.")])
        paragrafos = [b.texto for b in self._blocos(montar) if b.tipo == "paragrafo"]
        self.assertEqual(len(paragrafos), 2, paragrafos)
        self.assertTrue(paragrafos[1].startswith("Outro linha cheia"), paragrafos)

    def test_linhas_recuadas_de_um_bloco_continuam_separadas(self):
        # "E por ai que o capitulo comeca." | "Outubro de 2026": duas linhas
        # recuadas depois de um paragrafo que acabou em linha curta.
        def montar(pg):
            _linhas(pg, [(86, "Abre " + _CHEIA), (72, _CHEIA + " parar e"),
                         (72, "por dentro."),
                         (86, "E por ai que o primeiro capitulo comeca."),
                         (86, "Outubro de 2026")])
            _caixa(pg, 300, FRASE * 3)
        textos = [b.texto for b in self._blocos(montar)]
        self.assertIn("E por ai que o primeiro capitulo comeca.", textos)
        self.assertIn("Outubro de 2026", textos)


class TestCodigoEmLetraMenor(unittest.TestCase):
    """Livro convertido: a listagem perdeu a fonte monoespacada e so sobrou
    a letra menor que a do texto."""

    @staticmethod
    def _linhas(*textos):
        return [{"texto": t} for t in textos]

    def test_listagem_e_codigo(self):
        from services.reflow import _linhas_sao_codigo
        self.assertTrue(_linhas_sao_codigo(self._linhas(
            "<script>", "var nome = prompt('Seu nome?');",
            "alert('Ola, ' + nome);", "</script>")))
        # Comentario no meio nao derruba a listagem.
        self.assertTrue(_linhas_sao_codigo(self._linhas(
            "// calcula a idade", "var idade = 2012 - 1987;",
            "document.write(idade);")))

    def test_prosa_em_letra_menor_nao_e_codigo(self):
        from services.reflow import _linhas_sao_codigo
        self.assertFalse(_linhas_sao_codigo(self._linhas(
            "Esta nota explica, em letra menor, por que o exemplo anterior",
            "funciona em qualquer navegador moderno sem nenhuma alteracao.")))
        self.assertFalse(_linhas_sao_codigo(self._linhas("", "   ")))
        # Um ");" sozinho e resto de listagem, nao uma listagem.
        self.assertFalse(_linhas_sao_codigo(self._linhas(");")))

    def test_pedacos_seguidos_viram_um_bloco_com_recuo(self):
        from services.reflow import Bloco, _unir_codigo_em_letra_menor
        antes = Bloco("paragrafo", "Veja o exemplo:")
        a = Bloco("codigo", "function saudar() {")
        a.linhas_menores = [(72.0, "function saudar() {", 8.0)]
        b = Bloco("codigo", "")
        b.linhas_menores = [(82.7, "if (nome) {", 8.0),
                            (93.4, "alert(nome);", 8.0),
                            (82.7, "}", 8.0)]
        c = Bloco("codigo", "}")
        c.linhas_menores = [(72.0, "}", 8.0)]
        depois = Bloco("paragrafo", "E o resultado aparece na tela.")
        saida = _unir_codigo_em_letra_menor([antes, a, b, c, depois])
        self.assertEqual([x.tipo for x in saida], ["paragrafo", "codigo", "paragrafo"])
        self.assertEqual(saida[1].texto.split("\n"), [
            "function saudar() {",
            "  if (nome) {",
            "    alert(nome);",
            "  }",
            "}"])
        # Quem nao e listagem passa intacto.
        self.assertEqual(saida[0].texto, "Veja o exemplo:")
        self.assertEqual(saida[2].texto, "E o resultado aparece na tela.")


class TestTituloPeloCabecalho(unittest.TestCase):
    """O numero da secao ("3.6") ficou sozinho e o titulo, colado no
    paragrafo; o cabecalho corrido das paginas diz onde o titulo acaba."""

    TITULO = "Descubra quantos dias seus amigos ja viveram"

    def _motor(self, cabecalho, pagina_do_cabecalho=1, paginas=6):
        doc = fitz.open()
        for n in range(paginas):
            pg = doc.new_page()
            if n == pagina_do_cabecalho and cabecalho:
                pg.insert_text((72, 40), cabecalho, fontsize=9)
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), FRASE * 6, fontsize=11)
        motor = MotorReflow(doc)
        motor._pagina_em_estrutura = 0
        return motor

    def test_titulo_sai_do_cabecalho_da_pagina_seguinte(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo")
        comeco = self.TITULO + " Agora que sabemos calcular a idade, vamos adiante."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), self.TITULO)

    def test_outra_secao_nao_serve(self):
        motor = self._motor("3.7. " + self.TITULO + " Casa do Codigo")
        comeco = self.TITULO + " Agora que sabemos calcular a idade."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), "")

    def test_paragrafo_que_nao_abre_com_o_titulo(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo")
        self.assertEqual(
            motor._titulo_pelo_cabecalho("3.6", "Outro assunto abre este paragrafo."), "")

    def test_cabecalho_longe_demais_e_ignorado(self):
        motor = self._motor("3.6. " + self.TITULO + " Casa do Codigo",
                            pagina_do_cabecalho=5)
        comeco = self.TITULO + " Agora que sabemos calcular a idade."
        self.assertEqual(motor._titulo_pelo_cabecalho("3.6", comeco), "")


class TestEpubQueNaoConverte(unittest.TestCase):
    """EPUB que o MuPDF nao consegue paginar: a falha e lembrada, e a
    conversao (lenta) nao e tentada de novo a cada abertura."""

    def setUp(self):
        from services import pdf_service
        self.servico = pdf_service
        self.caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_epub_"), "livro.epub")
        _epub_minimo(self.caminho)
        self.marca = pdf_service._marca_de_falha(self.caminho)
        self.addCleanup(lambda: os.path.exists(self.marca) and os.remove(self.marca))

    def test_falha_e_lembrada(self):
        self.assertFalse(self.servico._paginacao_ja_falhou(self.caminho))
        self.servico._anotar_falha_de_paginacao(self.caminho)
        self.assertTrue(self.servico._paginacao_ja_falhou(self.caminho))

    def test_preparo_nao_tenta_de_novo(self):
        self.servico._anotar_falha_de_paginacao(self.caminho)
        respostas = []
        self.servico.preparar_epub(self.caminho, respostas.append)
        # Responde na hora, sem lancar o processo de conversao.
        self.assertEqual(respostas, [False])
        self.assertNotIn(self.caminho, self.servico._em_preparo)

    def test_arquivo_trocado_ganha_nova_chance(self):
        self.servico._anotar_falha_de_paginacao(self.caminho)
        futuro = time.time() + 3600
        os.utime(self.caminho, (futuro, futuro))
        # O cache leva a data do arquivo no nome ou a marca ficou mais velha:
        # nos dois casos a falha antiga nao vale para o arquivo novo.
        self.assertFalse(self.servico._paginacao_ja_falhou(self.caminho))
        outra = self.servico._marca_de_falha(self.caminho)
        self.addCleanup(lambda: os.path.exists(outra) and os.remove(outra))


class TestAnaliseGuardada(unittest.TestCase):
    """A analise do livro e feita uma vez e reaproveitada na abertura seguinte."""

    def _livro(self, texto=FRASE):
        caminho = os.path.join(tempfile.mkdtemp(prefix="lumina_analise_"), "livro.pdf")
        doc = fitz.open()
        for _ in range(6):
            pg = doc.new_page()
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), texto * 6, fontsize=11)
        doc.save(caminho)
        doc.close()
        return caminho

    @staticmethod
    def _estado(motor):
        return {n: v for n, v in vars(motor).items() if n not in ("doc", "_cache")}

    def test_segunda_abertura_nao_analisa_de_novo(self):
        caminho = self._livro()
        primeiro = MotorReflow(fitz.open(caminho))
        chamadas = []
        original = MotorReflow._analisar
        MotorReflow._analisar = lambda self, *a, **k: chamadas.append(1) or original(self, *a, **k)
        try:
            segundo = MotorReflow(fitz.open(caminho))
        finally:
            MotorReflow._analisar = original
        self.assertEqual(chamadas, [], "a analise foi refeita")
        self.assertEqual(self._estado(primeiro), self._estado(segundo))
        self.assertEqual([b.texto for b in primeiro.pagina(1).blocos],
                         [b.texto for b in segundo.pagina(1).blocos])

    def test_arquivo_alterado_e_analisado_de_novo(self):
        caminho = self._livro()
        MotorReflow(fitz.open(caminho))
        futuro = time.time() + 3600
        os.utime(caminho, (futuro, futuro))
        chamadas = []
        original = MotorReflow._analisar
        MotorReflow._analisar = lambda self, *a, **k: chamadas.append(1) or original(self, *a, **k)
        try:
            MotorReflow(fitz.open(caminho))
        finally:
            MotorReflow._analisar = original
        self.assertEqual(chamadas, [1])

    def test_documento_em_memoria_nao_usa_cache(self):
        from services import analise_cache
        doc = fitz.open()
        doc.new_page()
        self.assertIsNone(analise_cache.ler(doc, True))
        self.assertFalse(analise_cache.gravar(doc, True, {"x": 1}))

    def test_tipos_vao_e_voltam(self):
        from collections import Counter
        from services import analise_cache
        estado = {"a": {"x", "y"}, "b": ({"dc": "de"}, 3), "c": Counter({"sql": 2.5}),
                  "d": {(1, 2): "par"}, "e": {(10, 20, 30)}, "f": None, "g": [1, "dois"]}
        ida = analise_cache.codificar(estado)
        import json
        volta = analise_cache.decodificar(json.loads(json.dumps(ida)))
        self.assertEqual(volta, estado)
        self.assertIsInstance(volta["c"], Counter)
        with self.assertRaises(TypeError):
            analise_cache.codificar(object())

    def test_arquivo_corrompido_e_ignorado(self):
        from services import analise_cache
        caminho = self._livro()
        doc = fitz.open(caminho)
        MotorReflow(doc)
        destino = analise_cache._arquivo(doc, MotorReflow.ocr_ativo)
        with open(destino, "w", encoding="utf-8") as arq:
            arq.write("{ isto nao e json")
        self.assertIsNone(analise_cache.ler(doc, MotorReflow.ocr_ativo))
        self.assertTrue(MotorReflow(fitz.open(caminho)).pagina(0).blocos)


def _desenhar_tabela(pg, linhas, x0=72, y0=200, largura_col=150, altura_lin=24, fonte="helv"):
    """Grade com reguas + texto em cada celula, como um PDF de livro tecnico."""
    colunas = len(linhas[0])
    x1 = x0 + largura_col * colunas
    y1 = y0 + altura_lin * len(linhas)
    for i in range(len(linhas) + 1):
        pg.draw_line((x0, y0 + i * altura_lin), (x1, y0 + i * altura_lin), width=0.7)
    for j in range(colunas + 1):
        pg.draw_line((x0 + j * largura_col, y0), (x0 + j * largura_col, y1), width=0.7)
    for i, linha in enumerate(linhas):
        for j, celula in enumerate(linha):
            pg.insert_text((x0 + j * largura_col + 6, y0 + i * altura_lin + 16), celula,
                           fontsize=9, fontname=fonte)
    return y1


class TestTabelas(unittest.TestCase):
    """Tabela com grade sai como recorte da pagina, nao como texto embaralhado."""

    TABELA = [["Operador", "Descricao", "Exemplo"],
              ["AND", "Todas verdadeiras", "x AND y"],
              ["OR", "Alguma verdadeira", "x OR y"],
              ["NOT", "Inverte o valor", "NOT x"]]

    def _livro(self, montar):
        doc = fitz.open()
        for n in range(6):
            pg = doc.new_page()
            pg.insert_textbox(fitz.Rect(72, 72, 523, 180), FRASE * 2, fontsize=11)
            if n == 2:
                montar(pg)
            pg.insert_textbox(fitz.Rect(72, 420, 523, 700), FRASE * 4, fontsize=11)
        return MotorReflow(doc).pagina(2).blocos

    def test_tabela_vira_recorte(self):
        blocos = self._livro(lambda pg: _desenhar_tabela(pg, self.TABELA))
        imagens = [b for b in blocos if b.tipo == "imagem"]
        self.assertEqual(len(imagens), 1, [(b.tipo, b.texto[:30]) for b in blocos])
        self.assertTrue(imagens[0].recolorir)
        texto = " ".join(b.texto for b in blocos if b.texto)
        for celula in ("Operador", "Alguma verdadeira", "NOT x"):
            self.assertNotIn(celula, texto)
        # A prosa em volta continua texto.
        self.assertIn("paragrafo de teste", texto)
        tipos = [b.tipo for b in blocos]
        self.assertLess(tipos.index("paragrafo"), tipos.index("imagem"))
        self.assertEqual(tipos[-1], "paragrafo")

    def test_listagem_numerada_com_borda_continua_codigo(self):
        codigo = [["1", "x = 1"], ["2", "y = 2"], ["3", "print(x + y)"], ["4", "print(y)"]]
        blocos = self._livro(lambda pg: _desenhar_tabela(pg, codigo, fonte="cour"))
        self.assertFalse([b for b in blocos if b.tipo == "imagem"],
                         "a caixa de codigo virou imagem")
        self.assertIn("print(x + y)", " ".join(b.texto for b in blocos if b.texto))

    def test_o_que_conta_como_tabela(self):
        from services.reflow import _celulas_formam_tabela
        self.assertTrue(_celulas_formam_tabela(self.TABELA))
        # So o cabecalho coube nesta pagina.
        self.assertTrue(_celulas_formam_tabela([["Operador", "Descricao", "Exemplo"]]))
        self.assertFalse(_celulas_formam_tabela([["Titulo", ""]]))
        # Moldura em volta de um paragrafo: uma coluna so tem conteudo.
        self.assertFalse(_celulas_formam_tabela([["Agora falta migrar.", None], ["", None]]))
        # Numeros de linha + codigo.
        self.assertFalse(_celulas_formam_tabela([["1", "a = 1"], ["2", "b = 2"], ["3", "c"]]))
        # Quase tudo vazio.
        self.assertFalse(_celulas_formam_tabela([["a", "", ""], ["", "", ""], ["", "b", ""]]))
        self.assertFalse(_celulas_formam_tabela([]))


class TestTituloPeloSumarioImpresso(unittest.TestCase):
    """Secao cujo numero ficou sozinho: o sumario impresso diz o titulo."""

    SUMARIO = ("Sumario\n"
               "3.3\nRevise o codigo: calculando o IMC . . . . . . . . .\n38\n"
               "3.4\nTrabalhe com dados capturados: pergunte a altura do usuario\n40\n"
               "3.6\nDescubra quantos dias seus amigos ja viveram\n. . . . . . . .\n43\n"
               "4.3\nRevisando nosso codigo: pontos do campeonato . . . .\n58\n")

    def _motor(self):
        doc = fitz.open()
        for n in range(8):
            pg = doc.new_page()
            if n == 1:
                pg.insert_text((72, 80), self.SUMARIO, fontsize=10)
            else:
                pg.insert_textbox(fitz.Rect(72, 80, 523, 600), FRASE * 5, fontsize=11)
            if n == 4:
                pg.insert_text((72, 700), "4.3", fontsize=11)
        motor = MotorReflow(doc)
        motor._pagina_em_estrutura = 5
        return motor

    def test_le_os_itens_do_sumario(self):
        mapa = self._motor()._titulos_do_sumario()
        self.assertEqual(mapa.get("3.3"), "Revise o codigo: calculando o IMC")
        self.assertEqual(mapa.get("3.4"),
                         "Trabalhe com dados capturados: pergunte a altura do usuario")
        self.assertEqual(mapa.get("3.6"), "Descubra quantos dias seus amigos ja viveram")

    def test_titulo_sai_do_comeco_do_paragrafo(self):
        motor = self._motor()
        comeco = "Revise o codigo: calculando o IMC Vamos escrever nosso codigo."
        self.assertEqual(motor._titulo_pelo_sumario("3.3", comeco),
                         "Revise o codigo: calculando o IMC")
        # Paragrafo que nao abre com o titulo, ou titulo de outra secao.
        self.assertEqual(motor._titulo_pelo_sumario("3.3", "Outro assunto aqui."), "")
        self.assertEqual(motor._titulo_pelo_sumario("9.9", comeco), "")
        # So bate em palavra inteira.
        self.assertEqual(motor._titulo_pelo_sumario(
            "3.3", "Revise o codigo: calculando o IMCorporal e mais"), "")

    def test_no_proprio_sumario_nada_vira_titulo(self):
        motor = self._motor()
        motor._pagina_em_estrutura = 1
        self.assertTrue(motor._no_sumario_impresso())
        self.assertEqual(motor._titulo_pelo_sumario(
            "3.3", "Revise o codigo: calculando o IMC . . . ."), "")

    def test_titulo_que_abre_a_pagina_seguinte_sai_do_paragrafo(self):
        from services.reflow import Bloco
        motor = self._motor()
        blocos = [Bloco("paragrafo", "Revisando nosso codigo: pontos do campeonato Nesse "
                                     "momento, temos um arquivo.")]
        motor._tirar_titulo_da_pagina_anterior(blocos)      # pagina 4 acaba em "4.3"
        self.assertEqual(blocos[0].texto, "Nesse momento, temos um arquivo.")
        # Sem o numero no fim da pagina anterior, o paragrafo fica como esta.
        motor._pagina_em_estrutura = 3
        outro = [Bloco("paragrafo", "Revisando nosso codigo: pontos do campeonato Nesse "
                                    "momento.")]
        motor._tirar_titulo_da_pagina_anterior(outro)
        self.assertTrue(outro[0].texto.startswith("Revisando nosso codigo"))


def _livro_de_prosa(montar, paginas=6, pagina_do_teste=2):
    """Livro de texto corrido; `montar(pg)` desenha a pagina do teste."""
    doc = fitz.open()
    for n in range(paginas):
        pg = doc.new_page()
        if n == pagina_do_teste:
            montar(pg)
        else:
            pg.insert_textbox(fitz.Rect(72, 80, 523, 700), FRASE * 12, fontsize=11,
                              fontname="tiro")
    return doc


class TestVersos(unittest.TestCase):
    """Poema: cada verso fica na sua linha; prosa nunca e picada."""

    VERSOS = ["Joao amava Teresa que amava Raimundo",
              "Que amava Maria que amava Joaquim",
              "Que amava Lili que nao amava ninguem",
              "Joao foi para os Estados Unidos"]

    def _pagina(self, fonte):
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_text((110, 240), "\n".join(self.VERSOS), fontsize=11, fontname=fonte)
            pg.insert_textbox(fitz.Rect(72, 330, 523, 460), FRASE * 3, fontsize=11,
                              fontname="tiro")
        return _blocos(_livro_de_prosa(montar), 2)

    def test_versos_em_italico_ficam_um_por_linha(self):
        blocos = self._pagina("tiit")
        versos = [b.texto for b in blocos if b.tipo == "citacao"]
        self.assertEqual(versos, self.VERSOS)
        # A prosa em volta continua inteira.
        prosa = [b for b in blocos if b.tipo == "paragrafo"]
        self.assertEqual(len(prosa), 2)

    def test_linhas_curtas_sem_italico_nao_sao_verso(self):
        blocos = self._pagina("tiro")
        self.assertFalse([b for b in blocos if b.tipo == "citacao"
                          and b.texto in self.VERSOS])

    def test_paragrafo_em_italico_nao_e_verso(self):
        # Citacao longa em italico vai ate a margem direita: e prosa.
        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            pg.insert_textbox(fitz.Rect(72, 240, 523, 400), FRASE * 3, fontsize=11,
                              fontname="tiit")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertLessEqual(len([b for b in blocos if b.texto]), 3)


class TestSumarioEBibliografia(unittest.TestCase):
    """Sumario impresso e lista de referencias: uma entrada por linha."""

    ENTRADAS = ["1.1 Instalando o Python . . . . . . . . . . . . . . . . . 3",
                "1.2 Primeiro programa . . . . . . . . . . . . . . . . . . 7",
                "1.3 Variaveis e tipos de dados . . . . . . . . . . . . . 12",
                "1.4 Entrada de dados pelo teclado e uso do console do navegador que vem no",
                "Chrome . . . . . . . . . . . . . . . . . . . . . . . . . 18",
                "1.5 Operadores . . . . . . . . . . . . . . . . . . . . . 22",
                "1.6 Condicoes . . . . . . . . . . . . . . . . . . . . . . 27",
                "1.7 Repeticoes . . . . . . . . . . . . . . . . . . . . . 31"]

    def test_cada_entrada_do_sumario_e_um_paragrafo(self):
        def montar(pg):
            pg.insert_text((72, 80), "Sumario", fontsize=16, fontname="hebo")
            pg.insert_text((72, 120), "\n".join(self.ENTRADAS), fontsize=11, fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.texto]
        entradas = [t for t in textos if t[:1].isdigit()]
        self.assertEqual(len(entradas), 7)
        self.assertTrue(entradas[0].startswith("1.1 Instalando o Python"))
        # A entrada que nao coube numa linha continua inteira.
        quebrada = [t for t in entradas if t.startswith("1.4")][0]
        self.assertIn("que vem no Chrome", quebrada)
        self.assertFalse([t for t in textos if t.startswith("Chrome")])

    def test_forma_de_sumario(self):
        from services.reflow import _forma_de_sumario
        self.assertTrue(_forma_de_sumario(self.ENTRADAS))
        # Prosa: linhas que continuam em minuscula e terminam frase.
        prosa = ["Este e um paragrafo de teste com texto suficiente para",
                 "ocupar a largura inteira da coluna e quebrar em varias",
                 "linhas seguidas. Outra frase vem logo depois desta e",
                 "continua na linha de baixo, como em qualquer livro.",
                 "Mais um paragrafo comeca aqui e segue pela pagina,",
                 "sem nenhuma cara de sumario ou de indice remissivo,",
                 "ate o fim da pagina."]
        self.assertFalse(_forma_de_sumario(prosa))
        self.assertFalse(_forma_de_sumario(self.ENTRADAS[:3]))      # pouca linha

    def test_pagina_de_prosa_nao_e_sumario(self):
        motor = MotorReflow(_livro_de_prosa(lambda pg: None))
        self.assertFalse(motor._pagina_de_sumario(1))

    REFERENCIAS = [
        "ALMEIDA, Joao. Historia da tipografia no Brasil e seus primeiros impressores, com notas",
        "e comentarios de varios autores convidados. Sao Paulo: Editora Teste de Livros, 2019.",
        "BARBOSA, Maria; COSTA, Pedro. O livro e a leitura: ensaios sobre a pagina impressa e o",
        "que veio depois dela nas telas de hoje. Rio de Janeiro: Outra Editora de Livros, 2015.",
        "CARVALHO, Ana. Manual de diagramacao para quem nunca diagramou nada na vida e quer",
        "aprender sem sofrer com os programas. Porto Alegre: Mais Uma Editora do Sul, 2021.",
        "DUARTE, Luis. A arte de compor paginas de livro. Curitiba: Editora do Sul, 2008."]

    def test_cada_referencia_e_um_paragrafo(self):
        def montar(pg):
            pg.insert_text((72, 80), "Referencias", fontsize=16, fontname="hebo")
            pg.insert_text((72, 120), "\n".join(self.REFERENCIAS), fontsize=11,
                           fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.tipo == "paragrafo"]
        self.assertEqual(len(textos), 4)
        self.assertTrue(textos[0].startswith("ALMEIDA, Joao."))
        self.assertTrue(textos[0].endswith("Editora Teste de Livros, 2019."))
        self.assertTrue(textos[3].startswith("DUARTE, Luis."))

    def test_sigla_no_meio_da_prosa_nao_parte_o_paragrafo(self):
        # Uma linha so que comeca com sigla nao faz da pagina uma bibliografia.
        linhas = ["O relatorio foi publicado pela organizacao no ano passado e citado pela",
                  "ONU. A repercussao foi grande em varios paises, e o texto acabou sendo",
                  "traduzido para outras linguas logo em seguida, com apoio de editoras."]

        def montar(pg):
            pg.insert_text((72, 120), "\n".join(linhas), fontsize=11, fontname="tiro")
        textos = [b.texto for b in _blocos(_livro_de_prosa(montar), 2) if b.tipo == "paragrafo"]
        self.assertEqual(len(textos), 1)


class TestTituloDeCapituloNumerado(unittest.TestCase):
    """"1. O texto e a pagina" em letra grande e titulo, nao item de lista."""

    def test_numero_e_ponto_em_letra_grande_e_titulo(self):
        def montar(pg):
            pg.insert_text((72, 110), "1. O texto e a pagina", fontsize=22, fontname="hebo")
            pg.insert_textbox(fitz.Rect(72, 150, 523, 400), FRASE * 5, fontsize=11,
                              fontname="tiro")
        blocos = _blocos(_livro_de_prosa(montar), 2)
        achado = [b for b in blocos if b.texto == "1. O texto e a pagina"]
        self.assertEqual([b.tipo for b in achado], ["titulo"])

    def test_lista_numerada_no_tamanho_do_texto_continua_lista(self):
        itens = ["1. Abra o arquivo no leitor.", "2. Escolha o tamanho da letra.",
                 "3. Leia ate o fim do capitulo."]

        def montar(pg):
            pg.insert_textbox(fitz.Rect(72, 80, 523, 200), FRASE * 3, fontsize=11,
                              fontname="tiro")
            _uma_linha_por_bloco(pg, itens, y=240, passo=30)
        blocos = _blocos(_livro_de_prosa(montar), 2)
        self.assertEqual([b.texto for b in blocos if b.tipo == "lista"], itens)
        self.assertFalse([b for b in blocos if b.tipo == "titulo"])


def _bloco_ocr(linhas, corpo=11.0, y=100.0, passo=16.0):
    """Bloco como `ocr.blocos_da_pagina` entrega: linhas (x1, texto[, razao])."""
    saida = []
    for indice, item in enumerate(linhas):
        x1, texto = item[0], item[1]
        razao = item[2] if len(item) > 2 else 1.0
        topo = y + indice * passo
        saida.append({"bbox": (72.0, topo, float(x1), topo + 12.0),
                      "spans": [{"text": texto, "size": round(corpo * razao, 2),
                                 "flags": 0, "font": "OCR"}]})
    return {"type": 0,
            "bbox": (72.0, y, max(l["bbox"][2] for l in saida), saida[-1]["bbox"][3]),
            "lines": saida}


class TestTitulosDoLivroEscaneado(unittest.TestCase):
    """Livro so de imagem, lido pelo OCR: o sumario impresso diz o que e titulo."""

    SUMARIO = ["Sumario",
               "3.1 Estruturas de dados e sequencias . . . . . 120",
               "3.2 Funcoes . . . . . 140",
               "Semantica da linguagem . . . . . 150",
               "3.3 Arquivos e o sistema operacional . . . . . 160",
               "3.4 Conclusao . . . . . 171",
               "4.1 O ndarray do NumPy . . . . . 180",
               "4.2 Funcoes universais . . . . . 190"]
    PROSA = [(520, "Este capitulo apresentou as ferramentas principais para trabalhar com os dados"),
             (520, "no dia a dia de quem analisa informacoes e precisa conferir cada resultado"),
             (520, "antes de seguir adiante com o restante do trabalho que ainda esta por vir no"),
             (300, "livro, sem pressa nenhuma.")]
    SECAO = [(160, "3.4 Conclusao"),
             (520, "De posse agora dessas ferramentas, podemos seguir para o proximo capitulo do"),
             (520, "livro e continuar aprendendo com exemplos praticos de analise de dados reais"),
             (250, "tirados da internet.")]

    def _paginas(self, corpo):
        return {
            0: [_bloco_ocr([(400, t) for t in self.SUMARIO], corpo)],
            2: [_bloco_ocr(self.PROSA, corpo, y=100),
                _bloco_ocr(self.SECAO, corpo, y=200),
                _bloco_ocr([(210, "Semantica da linguagem")], corpo, y=300),
                _bloco_ocr(self.PROSA, corpo, y=350)],
        }

    def _motor(self, com_sumario=True):
        from unittest import mock
        doc = fitz.open()
        for _n in range(6):
            doc.new_page()

        def reconhecer(pagina, corpo=11.0):
            paginas = self._paginas(corpo)
            if not com_sumario:
                paginas.pop(0)
            return paginas.get(pagina.number, [_bloco_ocr(self.PROSA, corpo)])

        for alvo, troca in (("services.ocr.disponivel", {"return_value": True}),
                            ("services.ocr.blocos_da_pagina", {"side_effect": reconhecer})):
            remendo = mock.patch(alvo, **troca)
            remendo.start()
            self.addCleanup(remendo.stop)
        motor = MotorReflow(doc)
        motor.escaneado_com_texto = True
        motor.invalidar_cache()
        return motor

    def test_le_o_sumario_reconhecido(self):
        numeradas, nomes = self._motor()._sumario_do_escaneado()
        self.assertEqual(numeradas.get("3.4"), "conclusao")
        self.assertEqual(numeradas.get("3.1"), "estruturas de dados e sequencias")
        self.assertIn("semantica da linguagem", nomes)

    def test_titulo_numerado_sai_do_paragrafo(self):
        blocos = self._motor().pagina(2).blocos
        titulos = [(b.texto, b.nivel) for b in blocos if b.tipo == "titulo"]
        self.assertIn(("3.4 Conclusao", 2), titulos)
        depois = blocos[[b.texto for b in blocos].index("3.4 Conclusao") + 1]
        self.assertEqual(depois.tipo, "paragrafo")
        self.assertTrue(depois.texto.startswith("De posse agora dessas ferramentas"))
        self.assertTrue(depois.texto.endswith("tirados da internet."))

    def test_subsecao_sem_numero_vira_titulo_pelo_sumario(self):
        blocos = self._motor().pagina(2).blocos
        self.assertIn("Semantica da linguagem",
                      [b.texto for b in blocos if b.tipo == "titulo"])
        # Sem sumario para confirmar, a linha curta continua texto comum.
        blocos = self._motor(com_sumario=False).pagina(2).blocos
        self.assertNotIn("Semantica da linguagem",
                         [b.texto for b in blocos if b.tipo == "titulo"])

    def test_sumario_reconhecido_fica_uma_entrada_por_linha(self):
        textos = [b.texto for b in self._motor().pagina(0).blocos if b.tipo != "aviso"]
        self.assertEqual(len([t for t in textos if t[:1].isdigit()]), 6)
        self.assertFalse([t for t in textos if "Funcoes" in t and "Arquivos" in t])

    def test_titulo_conhecido_nao_confunde_tabela_nem_frase(self):
        motor = self._motor()
        self.assertTrue(motor._titulo_conhecido("3.4 Conclusao"))
        self.assertTrue(motor._titulo_conhecido("3.4 Conclusão"))        # acento do OCR
        self.assertFalse(motor._titulo_conhecido("3.4 Outro assunto qualquer"))
        self.assertFalse(motor._titulo_conhecido("0.75 d"))
        self.assertFalse(motor._titulo_conhecido("Semantica da linguagem."))

    def test_corpo_pela_prosa_ignora_a_letra_miuda(self):
        from services.reflow import _corpo_pela_prosa
        # Pagina com mais codigo (letra 8) que prosa (letra 10): a referencia
        # e a prosa, e o titulo em 13 continua maior que o corpo.
        codigo = _bloco_ocr([(300, "In [%d]: x = %d" % (n, n)) for n in range(8)], 11.0)
        for linha in codigo["lines"]:
            linha["spans"][0]["size"] = 8.0
        prosa = _bloco_ocr(self.PROSA, 11.0)
        for linha in prosa["lines"]:
            linha["spans"][0]["size"] = 10.0
        titulo = _bloco_ocr([(200, "3.4 Conclusao")], 11.0)
        titulo["lines"][0]["spans"][0]["size"] = 13.0
        _corpo_pela_prosa([codigo, prosa, titulo], 11.0)
        self.assertEqual(prosa["lines"][0]["spans"][0]["size"], 11.0)
        self.assertAlmostEqual(titulo["lines"][0]["spans"][0]["size"], 14.3, places=1)
        self.assertLess(codigo["lines"][0]["spans"][0]["size"], 9.5)

    def test_rotulos_de_eixo_vao_para_o_recorte(self):
        from services.reflow import _absorver_fragmentos
        eixo = [(False, _bloco_ocr([(90, t)], y=100 + 20 * i))
                for i, t in enumerate(["1.0", "0.8", "0.6", "0.4"])]
        frase = (False, _bloco_ocr(self.PROSA, y=300))
        marcas = [m for m, _b in _absorver_fragmentos(eixo + [frase])]
        self.assertEqual(marcas, [True, True, True, True, False])
        # Um numero sozinho e o numero da pagina: continua no texto.
        pagina = (False, _bloco_ocr([(90, "171")], y=700))
        marcas = [m for m, _b in _absorver_fragmentos([frase, pagina])]
        self.assertEqual(marcas, [False, False])
        # Titulo conhecido ao lado de codigo nunca vai para o recorte.
        codigo = (True, _bloco_ocr([(300, "In [3]: x = 1")], y=100))
        titulo = (False, _bloco_ocr([(160, "3.4 Conclusao")], y=130))
        marcas = [m for m, _b in _absorver_fragmentos([codigo, titulo])]
        self.assertEqual(marcas, [True, True])
        marcas = [m for m, _b in _absorver_fragmentos(
            [codigo, titulo], lambda texto: texto == "3.4 Conclusao")]
        self.assertEqual(marcas, [True, False])


if __name__ == "__main__":
    unittest.main()
