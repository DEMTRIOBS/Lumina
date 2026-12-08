# services/backup.py
"""Backup e restauracao da biblioteca num unico arquivo .zip.

O que a pessoa construiu lendo -- progresso, grifos, notas, marcadores,
cartoes de revisao, pastas, preferencias -- mora em `meu_leitor.db`. Trocar
de computador ou perder o disco levava tudo junto. O backup guarda o banco e
as capas; os livros em si (PDF/EPUB) NAO entram: sao grandes, ja estao em
outro lugar e, como cada livro e identificado pelo conteudo, basta
adiciona-los de novo (ou reapontar o caminho) para tudo reaparecer.

Segredos ficam de fora: chaves de API e senhas de PDF sao cifradas para a
conta do Windows de origem (DPAPI) -- em outra maquina nao abririam, e um
.zip e feito para circular. Na restauracao, os segredos DESTA maquina sao
mantidos.

A restauracao e em duas etapas, porque o banco fica aberto em varias threads
enquanto o app roda: `agendar_restauracao` valida o arquivo e o deixa pronto
numa pasta de espera; `aplicar_restauracao_pendente` faz a troca na proxima
abertura, ANTES de qualquer conexao -- e guarda o banco anterior ao lado,
para o caso de arrependimento.
"""
import json
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing

from configuracoes import APP_NOME, APP_VERSAO, ARQUIVO_BANCO, PASTA_CAPAS

FORMATO = 1
NOME_BANCO = "meu_leitor.db"
NOME_MANIFESTO = "manifesto.json"
PREFIXO_CAPAS = "capas_cache/"
NOME_ANTERIOR = "meu_leitor.antes-da-restauracao.db"

_PASTA_ESPERA = "restauracao_pendente"
_MARCA_PRONTO = "pronto"
# Teto de bom senso para o que se extrai de um .zip vindo de fora.
_LIMITE_BANCO = 2 * 1024 ** 3
_LIMITE_CAPA = 20 * 1024 ** 2
_CONTAGENS = (("livros", "livros"), ("grifos", "grifos"), ("notas", "anotacoes"),
              ("marcadores", "favoritos"), ("cartoes", "cartoes_revisao"),
              ("pastas", "pastas"))


class BackupInvalido(Exception):
    """O arquivo escolhido nao e um backup do Lumina que de para restaurar."""


def nome_sugerido(agora=None):
    return f"Lumina-backup-{time.strftime('%Y-%m-%d', agora or time.localtime())}.zip"


def _pasta_espera():
    return os.path.join(os.path.dirname(ARQUIVO_BANCO), _PASTA_ESPERA)


def _contar(conn):
    contagens = {}
    for nome, tabela in _CONTAGENS:
        try:
            contagens[nome] = conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
        except sqlite3.Error:
            contagens[nome] = 0
    return contagens


def _remover_segredos(conn):
    for comando in ("DELETE FROM configuracoes WHERE chave LIKE 'api_key_%'",
                    "DELETE FROM senhas_livro"):
        try:
            conn.execute(comando)
        except sqlite3.Error:
            pass
    conn.commit()


def _sem_sidecars(conn):
    """Deixa o banco num arquivo so (sem -wal/-shm), pronto para ser movido."""
    conn.commit()
    conn.execute("PRAGMA journal_mode = DELETE")


def criar_backup(destino):
    """Grava o backup em `destino` (.zip) e devolve o manifesto gravado.

    Le o banco pelo backup() do SQLite: copia consistente mesmo com o app
    aberto e com dados ainda no -wal.
    """
    pasta_tmp = tempfile.mkdtemp(prefix="lumina_backup_")
    parcial = destino + ".parcial"
    try:
        copia = os.path.join(pasta_tmp, NOME_BANCO)
        with closing(sqlite3.connect(ARQUIVO_BANCO, timeout=8.0)) as fonte, \
                closing(sqlite3.connect(copia)) as alvo:
            fonte.backup(alvo)
            _remover_segredos(alvo)
            contagens = _contar(alvo)
            _sem_sidecars(alvo)
            # VACUUM: sem ele os segredos apagados continuam nas paginas
            # livres do arquivo.
            alvo.execute("VACUUM")

        manifesto = {"app": APP_NOME, "formato": FORMATO, "versao_app": APP_VERSAO,
                     "criado_em": time.strftime("%Y-%m-%d %H:%M:%S"), **contagens}
        capas = 0
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as pacote:
            pacote.writestr(NOME_MANIFESTO,
                            json.dumps(manifesto, ensure_ascii=False, indent=2))
            pacote.write(copia, NOME_BANCO)
            if os.path.isdir(PASTA_CAPAS):
                for nome in sorted(os.listdir(PASTA_CAPAS)):
                    caminho = os.path.join(PASTA_CAPAS, nome)
                    if os.path.isfile(caminho):
                        # Capa ja e JPEG/PNG: recomprimir so gasta tempo.
                        pacote.write(caminho, PREFIXO_CAPAS + nome, zipfile.ZIP_STORED)
                        capas += 1
        os.replace(parcial, destino)
        manifesto["capas"] = capas
        return manifesto
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)
        try:
            if os.path.exists(parcial):
                os.remove(parcial)
        except OSError:
            pass


def _extrair_membro(pacote, info, destino, limite):
    if info.file_size > limite:
        raise BackupInvalido("O arquivo de backup tem um item grande demais.")
    with pacote.open(info) as origem, open(destino, "wb") as alvo:
        shutil.copyfileobj(origem, alvo)


def _validar_banco(caminho):
    """Confere que e um banco do Lumina integro; devolve as contagens."""
    try:
        with closing(sqlite3.connect(caminho)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupInvalido("O banco dentro do backup está corrompido.")
            tabelas = {linha[0] for linha in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not {"livros", "configuracoes"} <= tabelas:
                raise BackupInvalido("Este arquivo não é um backup do Lumina.")
            return _contar(conn)
    except sqlite3.Error:
        raise BackupInvalido("O banco dentro do backup não pôde ser lido.") from None


def _abrir_pacote(caminho):
    try:
        pacote = zipfile.ZipFile(caminho)
    except (zipfile.BadZipFile, OSError):
        raise BackupInvalido("Este arquivo não é um backup do Lumina.") from None
    try:
        nomes = set(pacote.namelist())
        if NOME_MANIFESTO not in nomes or NOME_BANCO not in nomes:
            raise BackupInvalido("Este arquivo não é um backup do Lumina.")
        try:
            manifesto = json.loads(pacote.read(NOME_MANIFESTO).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise BackupInvalido("Este arquivo não é um backup do Lumina.") from None
        if not isinstance(manifesto, dict) or manifesto.get("app") != APP_NOME:
            raise BackupInvalido("Este arquivo não é um backup do Lumina.")
        try:
            formato = int(manifesto.get("formato", 0))
        except (TypeError, ValueError):
            formato = 0
        if formato > FORMATO:
            raise BackupInvalido("Este backup foi feito por uma versão mais nova do "
                                 "Lumina. Atualize o aplicativo e tente de novo.")
        return pacote, manifesto
    except Exception:
        pacote.close()
        raise


def inspecionar(caminho):
    """Manifesto + contagens REAIS do banco do backup (o manifesto e so um
    rotulo: quem decide e o banco). Levanta BackupInvalido."""
    pacote, manifesto = _abrir_pacote(caminho)
    pasta_tmp = tempfile.mkdtemp(prefix="lumina_backup_")
    try:
        with pacote:
            banco = os.path.join(pasta_tmp, NOME_BANCO)
            _extrair_membro(pacote, pacote.getinfo(NOME_BANCO), banco, _LIMITE_BANCO)
        resumo = dict(manifesto)
        resumo.update(_validar_banco(banco))
        return resumo
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)


def agendar_restauracao(caminho):
    """Valida o backup e o deixa pronto para a proxima abertura do app.

    Nada do que esta em uso e tocado aqui. Devolve o resumo do backup.
    """
    pacote, manifesto = _abrir_pacote(caminho)
    espera = _pasta_espera()
    shutil.rmtree(espera, ignore_errors=True)
    try:
        with pacote:
            os.makedirs(os.path.join(espera, "capas_cache"), exist_ok=True)
            banco = os.path.join(espera, NOME_BANCO)
            _extrair_membro(pacote, pacote.getinfo(NOME_BANCO), banco, _LIMITE_BANCO)
            contagens = _validar_banco(banco)
            for info in pacote.infolist():
                if info.is_dir() or not info.filename.startswith(PREFIXO_CAPAS):
                    continue
                # So o nome do arquivo: um .zip adulterado nao escreve fora
                # da pasta de capas ("../../algo").
                nome = os.path.basename(info.filename.replace("\\", "/"))
                if not nome or nome.startswith("."):
                    continue
                _extrair_membro(pacote, info, os.path.join(espera, "capas_cache", nome),
                                _LIMITE_CAPA)
        # A marca e gravada por ultimo: pasta pela metade (queda de energia)
        # nunca e aplicada.
        with open(os.path.join(espera, _MARCA_PRONTO), "w", encoding="utf-8") as marca:
            marca.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    except Exception:
        shutil.rmtree(espera, ignore_errors=True)
        raise
    resumo = dict(manifesto)
    resumo.update(contagens)
    return resumo


def restauracao_pendente() -> bool:
    return os.path.exists(os.path.join(_pasta_espera(), _MARCA_PRONTO))


def cancelar_restauracao():
    shutil.rmtree(_pasta_espera(), ignore_errors=True)


def _trazer_segredos(novo, atual):
    """Chaves de API e senhas de PDF desta maquina seguem valendo."""
    try:
        chaves = atual.execute("SELECT chave, valor FROM configuracoes "
                               "WHERE chave LIKE 'api_key_%'").fetchall()
        novo.executemany("INSERT OR REPLACE INTO configuracoes (chave, valor) "
                         "VALUES (?, ?)", chaves)
    except sqlite3.Error:
        pass
    try:
        senhas = atual.execute("SELECT id_livro, senha_cifrada FROM senhas_livro").fetchall()
        novo.executemany("INSERT OR REPLACE INTO senhas_livro (id_livro, senha_cifrada) "
                         "VALUES (?, ?)", senhas)
    except sqlite3.Error:
        pass


def _reapontar_capas(conn):
    """O banco guarda o caminho absoluto da capa -- o da maquina de origem."""
    try:
        linhas = conn.execute("SELECT id_livro, caminho_capa FROM livros "
                              "WHERE caminho_capa IS NOT NULL AND caminho_capa != ''").fetchall()
    except sqlite3.Error:
        return
    for id_livro, capa in linhas:
        nome = os.path.basename(str(capa).replace("\\", "/"))
        if nome:
            conn.execute("UPDATE livros SET caminho_capa = ? WHERE id_livro = ?",
                         (os.path.join(PASTA_CAPAS, nome), id_livro))


def aplicar_restauracao_pendente():
    """Troca o banco pelo do backup agendado. Chamar ANTES de abrir o banco.

    Devolve None (nada pendente), ("ok", contagens) ou ("erro", mensagem).
    Em qualquer falha o banco atual fica como estava.
    """
    espera = _pasta_espera()
    if not os.path.exists(os.path.join(espera, _MARCA_PRONTO)):
        if os.path.isdir(espera):
            shutil.rmtree(espera, ignore_errors=True)   # sobra de extracao interrompida
        return None
    novo = os.path.join(espera, NOME_BANCO)
    try:
        contagens = _validar_banco(novo)
        anterior = os.path.join(os.path.dirname(ARQUIVO_BANCO), NOME_ANTERIOR)
        with closing(sqlite3.connect(novo)) as conn_novo:
            if os.path.exists(ARQUIVO_BANCO):
                with closing(sqlite3.connect(ARQUIVO_BANCO, timeout=8.0)) as conn_atual:
                    # Copia de seguranca pelo backup(): leva junto o que
                    # ainda estava no -wal.
                    if os.path.exists(anterior):
                        os.remove(anterior)
                    with closing(sqlite3.connect(anterior)) as conn_ant:
                        conn_atual.backup(conn_ant)
                        _sem_sidecars(conn_ant)
                    _trazer_segredos(conn_novo, conn_atual)
            _reapontar_capas(conn_novo)
            _sem_sidecars(conn_novo)

        for sufixo in ("-wal", "-shm"):
            try:
                os.remove(ARQUIVO_BANCO + sufixo)
            except OSError:
                pass
        os.replace(novo, ARQUIVO_BANCO)

        capas = os.path.join(espera, "capas_cache")
        if os.path.isdir(capas):
            os.makedirs(PASTA_CAPAS, exist_ok=True)
            for nome in os.listdir(capas):
                try:
                    shutil.copy2(os.path.join(capas, nome), os.path.join(PASTA_CAPAS, nome))
                except OSError:
                    pass
        return ("ok", contagens)
    except BackupInvalido as erro:
        return ("erro", str(erro))
    except Exception as erro:
        return ("erro", f"{type(erro).__name__}: {erro}")
    finally:
        shutil.rmtree(espera, ignore_errors=True)


def caminho_banco_anterior():
    """Banco guardado pela ultima restauracao (ou None)."""
    caminho = os.path.join(os.path.dirname(ARQUIVO_BANCO), NOME_ANTERIOR)
    return caminho if os.path.exists(caminho) else None
