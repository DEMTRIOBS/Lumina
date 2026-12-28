"""Varias copias abertas juntas: uma fica, as outras entregam os livros."""
import os
import subprocess
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAMA = """
import sys, time
sys.path.insert(0, sys.argv[1])
from core import instancia
if instancia.entregar_ou_assumir([sys.argv[2]]):
    print("entregou")
else:
    recebidos = []
    time.sleep(1.0)                      # a janela ainda esta sendo montada
    instancia.escutar(recebidos.extend)
    time.sleep(2.5)
    print("primeiro", len(recebidos))
    instancia.encerrar()
"""


@unittest.skipUnless(os.name == "nt", "trava do Windows")
class TestInstancia(unittest.TestCase):

    def test_quatro_copias_juntas(self):
        ambiente = dict(os.environ, APPDATA=tempfile.mkdtemp(prefix="lumina_testes_"))
        copias = [subprocess.Popen([sys.executable, "-c", PROGRAMA, RAIZ, f"{n}.pdf"],
                                   env=ambiente, stdout=subprocess.PIPE, text=True)
                  for n in range(4)]
        saidas = sorted(c.communicate(timeout=40)[0].strip() for c in copias)
        self.assertEqual(saidas, ["entregou"] * 3 + ["primeiro 3"])


if __name__ == "__main__":
    unittest.main()
