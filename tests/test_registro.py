"""Registro local de erros (core/registro.py)."""
import os
import subprocess
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROGRAMA = r"""
import sys, threading
sys.path.insert(0, sys.argv[1])
if sys.argv[3] == "sem_console":
    sys.stdout = sys.stderr = None
from core import registro
registro.LIMITE = int(sys.argv[4])
registro.ligar(arquivo=sys.argv[2])
print("[Teste] Erro qualquer: ação")
for i in range(5):
    print("rajada")
def quebra():
    raise ValueError("na thread")
t = threading.Thread(target=quebra, name="indice"); t.start(); t.join()
class Janela: pass
j = Janela(); registro.ligar(j)
try:
    1 / 0
except ZeroDivisionError:
    j.report_callback_exception(*sys.exc_info())
for i in range(40):
    print("linha", i, "x" * 50)
raise RuntimeError("no fim")
"""


class TestRegistro(unittest.TestCase):

    def _rodar(self, modo, limite=10 ** 6):
        pasta = tempfile.mkdtemp(prefix="lumina_testes_")
        arquivo = os.path.join(pasta, "registro.txt")
        subprocess.run([sys.executable, "-c", PROGRAMA, RAIZ, arquivo, modo, str(limite)],
                       capture_output=True, timeout=60)
        with open(arquivo, encoding="utf-8") as f:
            return pasta, f.read()

    def test_sem_console_guarda_mensagens_e_excecoes(self):
        # O executavel tem sys.stdout None: print nao fazia nada.
        _p, texto = self._rodar("sem_console")
        self.assertIn("[Teste] Erro qualquer: ação", texto)
        self.assertIn("na tarefa indice", texto)
        self.assertIn("ValueError: na thread", texto)
        self.assertIn("ZeroDivisionError", texto)
        self.assertIn("RuntimeError: no fim", texto)

    def test_rajada_do_mesmo_erro_vira_uma_linha(self):
        _p, texto = self._rodar("com_console")
        self.assertEqual(texto.count("rajada"), 1)

    def test_arquivo_nao_cresce_sem_limite(self):
        pasta, texto = self._rodar("sem_console", 1500)
        self.assertLess(len(texto), 4000)
        self.assertTrue(os.path.exists(os.path.join(pasta, "registro.anterior.txt")))


if __name__ == "__main__":
    unittest.main()
