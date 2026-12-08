"""Testes do backup e da restauracao da biblioteca (services/backup.py).

Rodar:  python -m unittest tests.test_backup -v
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing

# Isola a pasta de dados: os testes nunca tocam a biblioteca real.
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="lumina_testes_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from configuracoes import ARQUIVO_BANCO, PASTA_CAPAS  # noqa: E402
from database import sqlite_db  # noqa: E402
from services import backup  # noqa: E402


def _consultar(sql, parametros=()):
    with closing(sqlite3.connect(ARQUIVO_BANCO)) as conn:
        return conn.execute(sql, parametros).fetchall()


def _executar(*comandos):
    with closing(sqlite3.connect(ARQUIVO_BANCO)) as conn:
        for sql, parametros in comandos:
            conn.execute(sql, parametros)
        conn.commit()


class BackupTestes(unittest.TestCase):

    def setUp(self):
        # Banco novo a cada teste, sem conexao viva segurando o arquivo.
        sqlite_db.fechar_conexao()
        # Outros testes da suite apontam a conexao para bancos temporarios.
        sqlite_db.ARQUIVO_BANCO = ARQUIVO_BANCO
        backup.cancelar_restauracao()
        for sufixo in ("", "-wal", "-shm"):
            if os.path.exists(ARQUIVO_BANCO + sufixo):
                os.remove(ARQUIVO_BANCO + sufixo)
        sqlite_db.inicializar_banco()
        sqlite_db.fechar_conexao()
        os.makedirs(PASTA_CAPAS, exist_ok=True)
        for sobra in os.listdir(PASTA_CAPAS):
            os.remove(os.path.join(PASTA_CAPAS, sobra))
        with open(os.path.join(PASTA_CAPAS, "livro1.jpg"), "wb") as capa:
            capa.write(b"capa-do-livro-1")
        _executar(
            ("INSERT INTO livros (id_livro, caminho_pdf, caminho_capa, titulo, pagina_atual) "
             "VALUES (?, ?, ?, ?, ?)",
             ("livro1", r"C:\livros\um.pdf", r"C:\Users\outra\AppData\Roaming\Lumina"
                                             r"\capas_cache\livro1.jpg", "Um", 42)),
            ("INSERT INTO grifos (id_livro, pagina, inicio_char, fim_char, trecho) "
             "VALUES (?, ?, ?, ?, ?)", ("livro1", 3, 10, 20, "trecho grifado")),
            ("INSERT INTO anotacoes (id_livro, pagina, nota) VALUES (?, ?, ?)",
             ("livro1", 3, "minha nota")),
            ("INSERT INTO configuracoes (chave, valor) VALUES (?, ?)",
             ("api_key_Claude", "dpapi:SEGREDO-ORIGEM")),
            ("INSERT INTO configuracoes (chave, valor) VALUES (?, ?)", ("tema", "Sépia")),
            ("INSERT INTO senhas_livro (id_livro, senha_cifrada) VALUES (?, ?)",
             ("livro1", "SENHA-ORIGEM")),
        )
        self.pasta = tempfile.mkdtemp(prefix="lumina_bkp_")
        self.arquivo = os.path.join(self.pasta, "backup.zip")

    def test_backup_leva_dados_e_capas_sem_segredos(self):
        manifesto = backup.criar_backup(self.arquivo)
        self.assertEqual((manifesto["livros"], manifesto["grifos"], manifesto["notas"]),
                         (1, 1, 1))
        self.assertEqual(manifesto["capas"], 1)
        with zipfile.ZipFile(self.arquivo) as pacote:
            self.assertIn("capas_cache/livro1.jpg", pacote.namelist())
            banco = pacote.read(backup.NOME_BANCO)
        # Nem no conteudo vivo nem nas paginas livres do arquivo.
        self.assertNotIn(b"SEGREDO-ORIGEM", banco)
        self.assertNotIn(b"SENHA-ORIGEM", banco)
        self.assertIn(b"trecho grifado", banco)
        self.assertFalse(os.path.exists(self.arquivo + ".parcial"))
        # O banco em uso nao perde os segredos por causa do backup.
        self.assertEqual(len(_consultar("SELECT 1 FROM senhas_livro")), 1)

    def test_inspecionar_conta_pelo_banco(self):
        backup.criar_backup(self.arquivo)
        resumo = backup.inspecionar(self.arquivo)
        self.assertEqual((resumo["livros"], resumo["grifos"], resumo["marcadores"]), (1, 1, 0))
        self.assertEqual(resumo["app"], "Lumina")

    def test_restaurar_substitui_e_guarda_o_anterior(self):
        backup.criar_backup(self.arquivo)
        # Depois do backup a biblioteca muda: outro livro, outra chave.
        _executar(
            ("DELETE FROM livros WHERE id_livro = ?", ("livro1",)),
            ("INSERT INTO livros (id_livro, titulo) VALUES (?, ?)", ("livro2", "Dois")),
            ("UPDATE configuracoes SET valor = ? WHERE chave = ?",
             ("dpapi:SEGREDO-DESTA-MAQUINA", "api_key_Claude")),
        )
        os.remove(os.path.join(PASTA_CAPAS, "livro1.jpg"))

        backup.agendar_restauracao(self.arquivo)
        self.assertTrue(backup.restauracao_pendente())
        # Agendar nao toca no banco em uso.
        self.assertEqual(_consultar("SELECT id_livro FROM livros"), [("livro2",)])

        situacao, contagens = backup.aplicar_restauracao_pendente()
        self.assertEqual(situacao, "ok")
        self.assertEqual(contagens["livros"], 1)
        self.assertFalse(backup.restauracao_pendente())
        self.assertEqual(_consultar("SELECT id_livro, pagina_atual FROM livros"),
                         [("livro1", 42)])
        self.assertEqual(_consultar("SELECT nota FROM anotacoes"), [("minha nota",)])
        self.assertEqual(_consultar("SELECT valor FROM configuracoes WHERE chave = 'tema'"),
                         [("Sépia",)])
        # Segredos: os desta maquina, nao os da origem.
        self.assertEqual(
            _consultar("SELECT valor FROM configuracoes WHERE chave = 'api_key_Claude'"),
            [("dpapi:SEGREDO-DESTA-MAQUINA",)])
        # A capa volta e o caminho aponta para a pasta DESTA maquina.
        capa = _consultar("SELECT caminho_capa FROM livros")[0][0]
        self.assertEqual(capa, os.path.join(PASTA_CAPAS, "livro1.jpg"))
        self.assertTrue(os.path.exists(capa))
        # O banco anterior fica guardado.
        anterior = backup.caminho_banco_anterior()
        self.assertIsNotNone(anterior)
        with closing(sqlite3.connect(anterior)) as conn:
            self.assertEqual(conn.execute("SELECT id_livro FROM livros").fetchall(),
                             [("livro2",)])
        # O app abre normalmente sobre o banco restaurado.
        sqlite_db.inicializar_banco()
        sqlite_db.fechar_conexao()
        self.assertIsNone(backup.aplicar_restauracao_pendente())

    def test_arquivo_qualquer_e_recusado(self):
        with open(self.arquivo, "wb") as arquivo:
            arquivo.write(b"isto nao e um zip")
        with self.assertRaises(backup.BackupInvalido):
            backup.inspecionar(self.arquivo)
        with zipfile.ZipFile(self.arquivo, "w") as pacote:
            pacote.writestr("qualquer.txt", "oi")
        with self.assertRaises(backup.BackupInvalido):
            backup.agendar_restauracao(self.arquivo)
        self.assertFalse(backup.restauracao_pendente())

    def test_banco_corrompido_e_recusado_sem_agendar(self):
        with zipfile.ZipFile(self.arquivo, "w") as pacote:
            pacote.writestr(backup.NOME_MANIFESTO,
                            json.dumps({"app": "Lumina", "formato": 1}))
            pacote.writestr(backup.NOME_BANCO, b"SQLite format 3\x00" + b"lixo" * 200)
        with self.assertRaises(backup.BackupInvalido):
            backup.agendar_restauracao(self.arquivo)
        self.assertFalse(backup.restauracao_pendente())
        self.assertEqual(len(_consultar("SELECT 1 FROM livros")), 1)

    def test_backup_de_versao_mais_nova_pede_atualizacao(self):
        backup.criar_backup(self.arquivo)
        outro = os.path.join(self.pasta, "futuro.zip")
        with zipfile.ZipFile(self.arquivo) as origem, zipfile.ZipFile(outro, "w") as destino:
            for info in origem.infolist():
                dados = origem.read(info)
                if info.filename == backup.NOME_MANIFESTO:
                    manifesto = json.loads(dados)
                    manifesto["formato"] = backup.FORMATO + 1
                    dados = json.dumps(manifesto)
                destino.writestr(info.filename, dados)
        with self.assertRaisesRegex(backup.BackupInvalido, "mais nova"):
            backup.inspecionar(outro)

    def test_capa_com_caminho_malicioso_nao_sai_da_pasta(self):
        backup.criar_backup(self.arquivo)
        with zipfile.ZipFile(self.arquivo, "a") as pacote:
            pacote.writestr("capas_cache/../../fora.jpg", b"x")
        backup.agendar_restauracao(self.arquivo)
        raiz = os.path.dirname(ARQUIVO_BANCO)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(raiz), "fora.jpg")))
        self.assertEqual(backup.aplicar_restauracao_pendente()[0], "ok")
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(raiz), "fora.jpg")))

    def test_extracao_interrompida_nao_e_aplicada(self):
        backup.criar_backup(self.arquivo)
        backup.agendar_restauracao(self.arquivo)
        os.remove(os.path.join(os.path.dirname(ARQUIVO_BANCO), "restauracao_pendente",
                               "pronto"))
        self.assertIsNone(backup.aplicar_restauracao_pendente())
        self.assertEqual(_consultar("SELECT id_livro FROM livros"), [("livro1",)])


if __name__ == "__main__":
    unittest.main()
