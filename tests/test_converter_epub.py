"""EPUB -> PDF: ligaduras com as letras certas e livro com fonte que o MuPDF
nao grava ("Trilogia das Almas": 45 paginas ruins de 1927)."""
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402

from services import pdf_service as S  # noqa: E402

FRASE = "O fim da oficina significa um fluxo diferente – à tarde, afinal, está difícil."


def _epub(pasta):
    caminho = os.path.join(pasta, "livro.epub")
    capitulos = 3
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:'
                   'container"><rootfiles><rootfile full-path="c.opf" media-type='
                   '"application/oebps-package+xml"/></rootfiles></container>')
        itens = "".join(f'<item id="i{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>'
                        for n in range(capitulos))
        ordem = "".join(f'<itemref idref="i{n}"/>' for n in range(capitulos))
        z.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
                   'unique-identifier="b"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:title>Teste</dc:title></metadata><manifest>{itens}</manifest>'
                   f'<spine>{ordem}</spine></package>')
        for n in range(capitulos):
            z.writestr(f"{n}.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                       f"<h1>Parte {n}</h1><p>{FRASE}</p><p><i>{FRASE}</i></p></body></html>")
    return caminho


def _limpo(texto):
    return " ".join(texto.split())


class TestConverterEpub(unittest.TestCase):

    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="lumina_testes_")
        self.epub = _epub(self.pasta)
        self.saida = os.path.join(self.pasta, "saida.pdf")

    def _conferir(self):
        doc = fitz.open(self.saida)
        self.addCleanup(doc.close)
        self.assertEqual(len(doc), 3)
        for n in range(3):
            texto = _limpo(S.texto_da_pagina(doc, n))
            self.assertIn(f"Parte {n}", texto)
            self.assertEqual(texto.count(FRASE), 2, texto)

    def test_conversao_direta(self):
        S.converter_epub(self.epub, self.saida)
        self._conferir()

    def test_fonte_que_nao_grava_converte_por_paginas(self):
        gravar = S._gravar_pagina

        def falha_na_do_meio(origem, escritor):
            if "Parte 1" in origem.get_text():
                raise RuntimeError("substitute font creation is not implemented yet")
            gravar(origem, escritor)
        with mock.patch.object(fitz.Document, "convert_to_pdf",
                               side_effect=RuntimeError("substitute font")), \
                mock.patch.object(S, "_gravar_pagina", falha_na_do_meio):
            S.converter_epub(self.epub, self.saida)
        self._conferir()

    def test_hifen_opcional_nao_vira_hifen_de_verdade(self):
        """"par\u00e2metros" com as silabas marcadas saia "pa-r\u00e2-me-tros"."""
        class _Doc(list):
            def load_page(self, n):
                return mock.Mock(get_text=lambda: self[n])
        epub = _Doc(["os pa\u00adr\u00e2\u00adme\u00adtros do guarda-chuva vari\u00ad\naram"])
        pdf = _Doc(["os pa\u2011r\u00e2\u2011me\u2011tros do guarda\u2011chuva vari\u2011\naram"])
        hifens = S._descobrir_hifens(epub, pdf)
        self.assertEqual(set(hifens), {"pa\u2011r\u00e2\u2011me\u2011tros", "vari\u2011"})
        doc = mock.Mock(_lumina_tabela=str.maketrans(S._LIGADURAS_PADRAO), _lumina_meio=None,
                        _lumina_hifens=hifens)
        self.assertEqual(S.consertar_texto(doc, pdf[0]).replace("\u00ad", ""),
                         "os par\u00e2metros do guarda-chuva vari\naram")

    def test_versalete_da_adobe(self):
        S.converter_epub(self.epub, self.saida)
        doc = fitz.open(self.saida)
        self.addCleanup(doc.close)
        self.assertEqual(S.consertar_texto(doc, "S\uf76f\uf76c \uf7e9"), "Sol é")


if __name__ == "__main__":
    unittest.main()
