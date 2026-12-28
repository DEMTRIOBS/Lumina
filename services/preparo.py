# services/preparo.py
"""Trabalho adiantado com o programa parado, para os livros abrirem rapido.

A primeira abertura de cada livro (e a primeira depois de CADA atualizacao do
Lumina, que invalida as analises guardadas) segurava a janela 1 a 5 s: o EPUB
sem copia paginada e a analise do livro. Aqui os dois sao feitos antes, um
livro por vez, em outro processo e com prioridade baixa.
"""
import os
import subprocess
import sys
import threading

from core.processos import rodar


def analisar(caminhos):
    """Analisa os livros que ainda nao tem analise guardada (a do cache em
    disco volta em milissegundos). Roda no processo auxiliar."""
    from database.config import BancoConfig
    from services.pdf_service import abrir, bloqueado
    from services.reflow import MotorReflow
    try:
        MotorReflow.ocr_ativo = BancoConfig().obter_bool("ocr_ativo", True)
    except Exception:
        pass
    for caminho in caminhos:
        try:
            doc = abrir(caminho)
            try:
                if not bloqueado(doc):
                    MotorReflow(doc)
            finally:
                doc.close()
        except Exception as erro:
            print(f"[Preparo] {os.path.basename(caminho)}: {erro}")


def analisar_estante():
    """Todos os livros da estante. EPUB sem copia paginada fica de fora: ele
    e analisado logo depois de paginado (main.py, --paginar-epub)."""
    from database.biblioteca import BancoBiblioteca
    from services.pdf_service import epub_pronto
    caminhos = [l.get("caminho_pdf") or "" for l in BancoBiblioteca().obter_estante()]
    analisar([c for c in caminhos if os.path.exists(c)
              and (not c.lower().endswith(".epub") or epub_pronto(c))])


def _comando():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--analisar-livros"]
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [sys.executable, os.path.join(raiz, "main.py"), "--analisar-livros"]


def preparar_estante(caminhos):
    """Dispara tudo sem bloquear quem chama."""
    def trabalhador():
        try:
            # Ligar o OCR do Windows custa ~0,4 s na primeira vez.
            from services import ocr
            ocr.disponivel()
        except Exception:
            pass
        try:
            rodar(
                _comando(), timeout=1800,
                env=dict(os.environ, PYINSTALLER_SUPPRESS_SPLASH_SCREEN="1"),
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                               | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)))
        except Exception as erro:
            print(f"[Preparo] Analise da estante: {erro}")
        from services.pdf_service import preparar_epub
        for caminho in caminhos:
            try:
                if caminho.lower().endswith(".epub") and os.path.exists(caminho):
                    preparar_epub(caminho)
            except Exception as erro:
                print(f"[Preparo] {os.path.basename(caminho)}: {erro}")
    threading.Thread(target=trabalhador, daemon=True, name="preparar-estante").start()
