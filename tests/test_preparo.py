"""Preparo da estante em segundo plano e PNG rapido sem perda."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402
from PIL import Image  # noqa: E402

from services import analise_cache, preparo  # noqa: E402
from services.reflow import MotorReflow, _png  # noqa: E402


def _livro(pasta, nome="livro.pdf"):
    caminho = os.path.join(pasta, nome)
    doc = fitz.open()
    for n in range(6):
        doc.new_page().insert_textbox((60, 60, 500, 700), f"Pagina {n}. " + "Um texto corrido. " * 60)
    doc.save(caminho)
    doc.close()
    return caminho


class TestPreparo(unittest.TestCase):

    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="lumina_testes_")

    def test_deixa_a_analise_guardada(self):
        bom = _livro(self.pasta)
        ruim = os.path.join(self.pasta, "ruim.pdf")
        with open(ruim, "wb") as arquivo:
            arquivo.write(b"nada")
        preparo.analisar([ruim, bom])       # o estragado nao para a fila
        doc = fitz.open(bom)
        self.addCleanup(doc.close)
        self.assertIsNotNone(analise_cache.ler(doc, MotorReflow.ocr_ativo))

    def test_so_prepara_epub_que_existe(self):
        epub = os.path.join(self.pasta, "a.epub")
        open(epub, "wb").close()
        pedidos = []
        with mock.patch.object(preparo, "rodar"), \
                mock.patch("services.ocr.disponivel"), \
                mock.patch("services.pdf_service.preparar_epub", pedidos.append), \
                mock.patch.object(preparo.threading, "Thread") as fio:
            preparo.preparar_estante([epub, os.path.join(self.pasta, "sumiu.epub"), "b.pdf"])
            fio.call_args.kwargs["target"]()
        self.assertEqual(pedidos, [epub])

    def test_png_igual_ao_original(self):
        doc = fitz.open(_livro(self.pasta))
        self.addCleanup(doc.close)
        for cor in (fitz.csRGB, fitz.csGRAY):
            pix = doc[0].get_pixmap(colorspace=cor)
            imagem = Image.open(io.BytesIO(_png(pix)))
            self.assertEqual(imagem.size, (pix.width, pix.height))
            self.assertEqual(imagem.tobytes(), pix.samples)


if __name__ == "__main__":
    unittest.main()
