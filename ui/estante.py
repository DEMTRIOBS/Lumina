# ui/estante.py
"""Biblioteca: pastas hierarquicas, cartoes de livro com capa e progresso.

Organizacao no modelo do explorador de arquivos: cada livro mora em UMA pasta,
as pastas aninham sem limite de profundidade ("Faculdade > Calculo I") e livros
sem pasta ficam em "Soltos" em vez de sumirem.

A barra lateral com a arvore some abaixo de `LIMIAR_COMPACTO` e da lugar a um
seletor de pasta -- em meia tela ela consumiria quase toda a largura util.
"""
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import unicodedata
from tkinter import filedialog

import customtkinter as ctk
from PIL import Image

import ui.componentes as C
import ui.icones as icones
from configuracoes import (APP_NOME, APP_VERSAO, CATEGORIAS, ESP, FONTE_UI,
                           LIMIAR_COMPACTO, RAIO, T,
                           adivinhar_categoria, normalizar_categoria)

# Soltar uma pasta com mais livros que isto pede confirmacao antes de importar.
LIMITE_SEM_CONFIRMAR = 15
from core.branding import carregar_logo
from core.texto import plural
from database.pastas import SOLTOS, TODOS
from services.pdf_service import (TIPOS_ARQUIVO, apagar_caches, eh_livro,
                                  preparar_epub)
from ui.modais import Modais

LARGURA_CARTAO = 178


def _rotulo_formato(livro):
    """O que a capa provisoria mostra enquanto nao ha imagem: o formato."""
    caminho = str((livro or {}).get("caminho_pdf") or "").lower()
    return "EPUB" if caminho.endswith(".epub") else "PDF"
ALTURA_CAPA = 208
LARGURA_BARRA = 214
ORDENACOES = ["Recentes", "Título", "Progresso", "Adicionados"]

# Miniatura da capa no modo lista. Em faixa estreita o cartao de grade deixa
# UM livro por tela; deitado, a mesma altura mostra oito.
LARGURA_MINIATURA = 40
ALTURA_MINIATURA = 54

# Espaco reservado para a barra de rolagem da area. Sem descontar, a conta de
# colunas achava que cabia mais uma e o ultimo cartao saia cortado.
LARGURA_ROLAGEM = 18


def _sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto or "")
                   if unicodedata.category(c) != "Mn").lower()


def _capa_na_moldura(imagem, largura, altura, escala=2):
    """A capa inteira dentro de largura x altura, apoiada embaixo, com os
    cantos levemente arredondados e fundo transparente (vale em todo tema).
    Montada em `escala`x para nao perder nitidez em tela de alta densidade."""
    from PIL import ImageDraw
    caixa_l, caixa_a = largura * escala, altura * escala
    imagem = imagem.convert("RGB")
    fator = min(caixa_l / max(1, imagem.width), caixa_a / max(1, imagem.height))
    nova = (max(1, int(imagem.width * fator)), max(1, int(imagem.height * fator)))
    imagem = imagem.resize(nova, Image.Resampling.LANCZOS)
    mascara = Image.new("L", nova, 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, nova[0] - 1, nova[1] - 1),
                                              radius=4 * escala, fill=255)
    moldura = Image.new("RGBA", (caixa_l, caixa_a), (0, 0, 0, 0))
    moldura.paste(imagem, ((caixa_l - nova[0]) // 2, caixa_a - nova[1]), mascara)
    return moldura


_TIPO_DE_UNIDADE = {}


def _disco_rapido(caminho) -> bool:
    """Unidade fixa local (HD/SSD)? Rede, pendrive e CD ficam de fora."""
    if os.name != "nt":
        return not caminho.startswith(("/mnt/", "/media/", "/Volumes/", "//"))
    unidade = os.path.splitdrive(caminho)[0]
    if len(unidade) != 2:                   # caminho de rede (UNC) ou vazio
        return False
    tipo = _TIPO_DE_UNIDADE.get(unidade.upper())
    if tipo is None:
        try:
            import ctypes
            tipo = ctypes.windll.kernel32.GetDriveTypeW(unidade + "\\")
        except Exception:
            tipo = 0
        _TIPO_DE_UNIDADE[unidade.upper()] = tipo
    return tipo == 3                        # DRIVE_FIXED


class TelaEstante(ctk.CTkFrame):

    def __init__(self, master, controlador, banco, pdf_service, banco_config, pastas):
        super().__init__(master, fg_color=T.fundo, corner_radius=0)
        C.registrar_estilo(self, fg_color="fundo")

        self.controlador = controlador
        self.banco = banco
        self.pdf_service = pdf_service
        self.cfg = banco_config
        self.pastas = pastas

        self.logo = None
        self.capas = {}          # id_livro -> CTkImage (evita recarregar do disco)
        self.miniaturas = {}     # o mesmo, no tamanho da lista compacta
        self.livros = []
        self.filtro = ""
        self.pasta_atual = self._pasta_salva()
        self.expandidas = self._expandidas_salvas()

        self._colunas_anteriores = 0
        # Quantas colunas da grade ja receberam peso: a lista e o estado
        # vazio precisam zerar TODAS, nao so as da grade nova.
        self._colunas_config = 0
        self._compacto = None
        self._agendado_layout = None
        self._agendado_filtro = None
        # os.path.exists por livro, uma vez por recarga (ver _arquivo_existe).
        self._existe_cache = {}
        self._existe_conhecido = {}     # ultima resposta de disco lento
        self._existe_pendentes = set()
        self._conferindo_arquivos = False
        self._ligacoes = {}

        # Selecao multipla (Ctrl/Shift+clique). Guarda ids, nao widgets: a
        # estante e redesenhada inteira a cada recarga.
        self.selecionados = set()
        self._ancora = None              # ultimo clique, origem do Shift+clique
        self._ordem_visivel = []         # ids na ordem em que aparecem
        self._visuais = {}               # id_livro -> widget do cartao/linha
        self._importando = False     # ou o estado da importacao em curso
        self._sobreposicao = None

        self._carregar_logo()
        self._construir()
        self._ligar_arrastar_soltar()
        # bind_all, e nao bind na janela: o main.py liga o Esc da janela
        # DEPOIS de criar esta tela, e um bind comum seria sobrescrito. Via
        # tk.Misc porque o CustomTkinter proibe `bind_all` nos seus widgets.
        tk.Misc.bind_all(self, "<Escape>", self._ao_esc_selecao, add="+")

    # ------------------------------------------------------------------ estado
    def _pasta_salva(self):
        valor = self.cfg.obter("pasta_atual", TODOS)
        if valor in (TODOS, SOLTOS):
            return valor
        try:
            id_pasta = int(valor)
            return id_pasta if self.pastas.obter(id_pasta) else TODOS
        except (TypeError, ValueError):
            return TODOS

    def _expandidas_salvas(self):
        bruto = self.cfg.obter("pastas_expandidas", "")
        ids = set()
        for parte in str(bruto).split(","):
            if parte.strip().isdigit():
                ids.add(int(parte))
        return ids

    def _salvar_estado(self):
        self.cfg.definir("pasta_atual", self.pasta_atual)
        self.cfg.definir("pastas_expandidas", ",".join(str(i) for i in sorted(self.expandidas)))

    def _carregar_logo(self):
        # O dobro do tamanho exibido: fica nitido em telas com escala 125-200%.
        try:
            imagem = carregar_logo(64)
            if imagem is not None:
                self.logo = ctk.CTkImage(light_image=imagem, dark_image=imagem, size=(32, 32))
        except Exception:
            self.logo = None

    # =====================================================================
    # CONSTRUCAO
    # =====================================================================
    def _construir(self):
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._construir_cabecalho()

        corpo = C.quadro(self, "fundo")
        corpo.grid(row=1, column=0, sticky="nsew")
        corpo.grid_rowconfigure(0, weight=1)
        corpo.grid_columnconfigure(1, weight=1)
        self.corpo = corpo

        self._construir_barra_pastas(corpo)
        self._construir_conteudo(corpo)

        self.rodape = C.rotulo(self, "", 11, "normal", "texto_suave", ancora="center")
        self.rodape.grid(row=2, column=0, sticky="ew", pady=(0, ESP["sm"]))

        # Progresso da importacao, no lugar do rodape enquanto dura: "nunca
        # deixe a pessoa se perguntar se o programa continua funcionando".
        self.faixa_importacao = C.quadro(self, "superficie", raio=RAIO["md"])
        self.faixa_importacao.grid(row=2, column=0, sticky="ew", padx=ESP["lg"],
                                   pady=(0, ESP["sm"]))
        self.faixa_importacao.grid_columnconfigure(0, weight=1)
        self.lbl_importacao = C.rotulo(self.faixa_importacao, "", 11, "bold")
        self.lbl_importacao.grid(row=0, column=0, sticky="ew", padx=ESP["md"], pady=ESP["xs"])
        self.barra_importacao = C.BarraProgresso(self.faixa_importacao, altura=4)
        self.barra_importacao.grid(row=1, column=0, sticky="ew", padx=ESP["md"],
                                   pady=(0, ESP["sm"]))
        C.botao(self.faixa_importacao, "Parar", self._cancelar_importacao, largura=80,
                altura=28, variante="secundario").grid(row=0, column=1, rowspan=2,
                                                       padx=(0, ESP["md"]))
        self.faixa_importacao.grid_remove()

        self.bind("<Configure>", self._ao_redimensionar)

    def _construir_cabecalho(self):
        cabecalho = C.quadro(self, "superficie", height=62)
        cabecalho.grid(row=0, column=0, sticky="ew")
        cabecalho.grid_propagate(False)
        # A coluna do filtro e a elastica: encolhe antes de empurrar as acoes
        # para fora da tela quando a janela vira meia tela.
        cabecalho.grid_columnconfigure(1, weight=1)

        self.marca = C.quadro(cabecalho, "transparent")
        self.marca.grid(row=0, column=0, sticky="w", padx=(ESP["md"], 0), pady=ESP["md"])
        if self.logo:
            ctk.CTkLabel(self.marca, text="", image=self.logo).pack(side="left",
                                                                   padx=(0, ESP["sm"]))
        self.lbl_marca = C.rotulo(self.marca, APP_NOME, 16, "bold")
        self.lbl_marca.pack(side="left")

        self.entry_filtro = C.campo(cabecalho, "Filtrar por título ou autor…", largura=160)
        self.entry_filtro.grid(row=0, column=1, sticky="ew", padx=ESP["sm"])
        self.entry_filtro.bind("<KeyRelease>", self._ao_filtrar)
        # Enter abre o primeiro resultado; Esc limpa o que foi digitado.
        self.entry_filtro.bind("<Return>", self._abrir_primeiro)
        self.entry_filtro.bind("<Escape>", self._esc_no_filtro)
        C.Tooltip(self.entry_filtro, "Filtrar a biblioteca inteira (Ctrl+F)  ·  "
                                     "Enter abre o primeiro  ·  Esc limpa")

        # `grid` aqui (e nao `pack`) para que esconder o seletor com
        # grid_remove() nao bagunce a ordem dos botoes ao restaurar.
        acoes = C.quadro(cabecalho, "transparent")
        acoes.grid(row=0, column=2, sticky="e", padx=(0, ESP["md"]))

        self.seletor_ordem = C.seletor(acoes, ORDENACOES, self._ao_ordenar, largura=126,
                                       valor=self.cfg.obter("ordenacao_estante", "Recentes"))
        self.seletor_ordem.grid(row=0, column=0, padx=(0, ESP["sm"]))

        # Fica aceso enquanto a biblioteca esta alcancavel pela internet
        # (refletir_celular): ninguem esquece a porta aberta sem ver.
        self.btn_celular = C.botao_icone(
            acoes, "celular", self._abrir_ler_no_celular,
            "Ler no celular (em casa ou pela internet). Aceso: acesso pela internet ligado.")
        self.btn_celular.grid(row=0, column=1, padx=2)
        C.botao_icone(acoes, "config", self._abrir_configuracoes,
                      "Configurações, tema e atalhos (F1)").grid(row=0, column=2, padx=2)
        self.btn_adicionar = C.botao(acoes, "Adicionar livro", self.adicionar_livros,
                                     largura=140, icone="＋")
        self.btn_adicionar.grid(row=0, column=3, padx=(ESP["sm"], 0))
        C.Tooltip(self.btn_adicionar,
                  "Adicionar um ou mais livros (PDF ou EPUB) à pasta aberta (Ctrl+O)")

    # ---------------------------------------------------------- barra lateral
    def _construir_barra_pastas(self, pai):
        self.barra = C.quadro(pai, "superficie", width=LARGURA_BARRA)
        self.barra.grid(row=0, column=0, sticky="nsew")
        self.barra.grid_propagate(False)
        self.barra.grid_rowconfigure(1, weight=1)
        self.barra.grid_columnconfigure(0, weight=1)

        topo = C.quadro(self.barra, "transparent")
        topo.grid(row=0, column=0, sticky="ew", padx=ESP["sm"], pady=(ESP["sm"], 0))
        C.botao_icone(topo, "anterior", self.alternar_barra_pastas,
                      "Recolher o menu de pastas", tamanho=26).pack(side="left")
        C.rotulo(topo, "PASTAS", 10, "bold", "texto_suave").pack(side="left", padx=ESP["xs"])
        C.botao_icone(topo, "adicionar", lambda: self._nova_pasta(None),
                      "Nova pasta na raiz", tamanho=26).pack(side="right")

        self.arvore = C.rolavel(self.barra, "superficie")
        self.arvore.grid(row=1, column=0, sticky="nsew", padx=ESP["xs"], pady=ESP["xs"])

    # ------------------------------------------------------ recolher / abrir
    @property
    def barra_recolhida(self):
        return self.cfg.obter_bool("barra_pastas_recolhida", False)

    def alternar_barra_pastas(self, _=None):
        """Esconde a arvore para a estante ocupar a largura inteira.

        Quem organizou os livros uma vez passa a maior parte do tempo so
        procurando -- e ai a arvore vira 214 px de largura parada. Recolhida,
        a navegacao continua possivel pelo seletor de pastas, que e o mesmo
        que a janela estreita ja usava.
        """
        self.cfg.definir_bool("barra_pastas_recolhida", not self.barra_recolhida)
        self._aplicar_barra_pastas()
        # A largura util mudou em 214 px: cabe outra coluna de livros, ou uma
        # a menos. So da para recontar depois que o Tk refizer o layout.
        self.after(80, self._talvez_redesenhar)

    def _aplicar_barra_pastas(self):
        """Mostra a arvore, o botao de reabrir ou nada, conforme o caso."""
        # Em janela estreita quem manda e o modo compacto: a arvore nao cabe,
        # recolhida ou nao.
        if self._compacto:
            self.barra.grid_remove()
            self.btn_abrir_pastas.grid_remove()
            self.btn_opcoes_pasta.grid()
            return
        if self.barra_recolhida:
            self.barra.grid_remove()
            self.btn_abrir_pastas.grid()
            self.seletor_pasta.grid()
            self.btn_opcoes_pasta.grid()
            self._atualizar_seletor_compacto()
        else:
            self.btn_abrir_pastas.grid_remove()
            self.barra.grid()
            self.seletor_pasta.grid_remove()
            self.btn_opcoes_pasta.grid_remove()

    # -------------------------------------------------------------- conteudo
    def _construir_conteudo(self, pai):
        conteudo = C.quadro(pai, "fundo", raio=RAIO["md"])
        conteudo.grid(row=0, column=1, sticky="nsew")
        # Borda de "pode soltar" do arrastar-e-soltar (o CTkScrollableFrame
        # nao aceita border_color, entao a borda vai neste quadro de fora).
        conteudo.configure(border_width=0, border_color=T.destaque)
        self.conteudo = conteudo
        conteudo.grid_rowconfigure(1, weight=1)
        conteudo.grid_columnconfigure(0, weight=1)

        trilha = C.quadro(conteudo, "fundo", height=40)
        trilha.grid(row=0, column=0, sticky="ew", padx=ESP["lg"], pady=(ESP["md"], 0))
        trilha.grid_columnconfigure(1, weight=1)
        trilha.grid_propagate(False)

        # So aparece com a arvore recolhida: e o caminho de volta para ela.
        self.btn_abrir_pastas = C.botao_icone(
            trilha, "menu", self.alternar_barra_pastas, "Mostrar o menu de pastas",
            tamanho=26)
        self.btn_abrir_pastas.grid(row=0, column=0, padx=(0, ESP["sm"]))
        self.btn_abrir_pastas.grid_remove()

        self.faixa_trilha = C.quadro(trilha, "transparent")
        self.faixa_trilha.grid(row=0, column=1, sticky="w")

        direita = C.quadro(trilha, "transparent")
        direita.grid(row=0, column=2, sticky="e")

        # Seletor de pasta que substitui a arvore quando a janela fica estreita.
        self.seletor_pasta = C.seletor(direita, ["Todos os livros"],
                                       self._ao_escolher_pasta_compacta, largura=170)
        self.seletor_pasta.grid(row=0, column=0, padx=(0, ESP["xs"]))
        self.seletor_pasta.grid_remove()
        # Sem a arvore (meia tela ou menu recolhido) sumiam a ordenacao, o
        # "Nova pasta" e o renomear/mover/excluir da pasta aberta. Este botao
        # e o caminho para tudo isso.
        self.btn_opcoes_pasta = C.botao_icone(
            direita, "mais_opcoes", self._menu_compacto,
            "Nova pasta, ações da pasta aberta e ordenação", tamanho=30)
        self.btn_opcoes_pasta.grid(row=0, column=1, padx=(0, ESP["sm"]))
        self.btn_opcoes_pasta.grid_remove()

        self.switch_sub = ctk.CTkSwitch(
            direita, text="Incluir subpastas", command=self._alternar_subpastas,
            font=ctk.CTkFont(FONTE_UI, 11), text_color=T.texto_suave,
            progress_color=T.destaque, button_color=T.superficie,
            fg_color=T.superficie_alt, switch_width=34, switch_height=16)
        C.registrar_estilo(self.switch_sub, text_color="texto_suave",
                           progress_color="destaque", button_color="superficie",
                           fg_color="superficie_alt")
        if self.cfg.obter_bool("incluir_subpastas", True):
            self.switch_sub.select()
        self.switch_sub.grid(row=0, column=2)

        self.area = C.rolavel(conteudo, "fundo")
        self.area.grid(row=1, column=0, sticky="nsew", padx=ESP["lg"], pady=ESP["md"])

        self._construir_barra_selecao(conteudo)

    def _construir_barra_selecao(self, pai):
        """Barra de acoes em lote; so aparece com livros selecionados."""
        barra = C.quadro(pai, "superficie", raio=RAIO["md"])
        barra.configure(border_width=1, border_color=T.destaque)
        C.registrar_estilo(barra, border_color="destaque")
        barra.grid(row=2, column=0, sticky="ew", padx=ESP["lg"], pady=(0, ESP["sm"]))
        barra.grid_columnconfigure(0, weight=1)

        self.lbl_selecao = C.rotulo(barra, "", 12, "bold")
        self.lbl_selecao.grid(row=0, column=0, sticky="w", padx=ESP["md"], pady=ESP["sm"])

        self.btns_selecao = {}
        acoes = [
            ("mover", "Mover para pasta", self._mover_selecionados, "secundario", 140),
            ("lido", "Marcar como lido", self._marcar_selecionados_lidos, "secundario", 140),
            ("remover", "Remover da estante", self._remover_selecionados, "perigo", 150),
            ("cancelar", "Cancelar", self.limpar_selecao, "fantasma", 90),
        ]
        for coluna, (chave, texto, comando, variante, largura) in enumerate(acoes, 1):
            botao = C.botao(barra, texto, comando, largura=largura, altura=30,
                            variante=variante)
            botao.grid(row=0, column=coluna, padx=(0, ESP["sm"]), pady=ESP["sm"])
            botao._texto_cheio = texto
            botao._largura_cheia = largura
            self.btns_selecao[chave] = botao
        C.Tooltip(self.btns_selecao["lido"],
                  "Leva o progresso a 100% (última página)")
        self.barra_selecao = barra
        barra.grid_remove()

    # =====================================================================
    # DESENHO
    # =====================================================================
    def construir_interface(self):
        """Recarrega do banco e redesenha (chamado ao entrar na tela)."""
        self.controlador.title(f"{APP_NOME} {APP_VERSAO}")
        # Mede ANTES de desenhar: com a largura velha (ou a de 980 px do
        # primeiro desenho), a estante era montada duas vezes -- uma errada,
        # e outra quando o <Configure> chegava com a medida certa.
        try:
            self.update_idletasks()
            if self.winfo_width() > 1:
                self._ajustar_compacto()
        except Exception:
            pass
        self.ativar_atalhos()
        self.recarregar()

    def recarregar(self):
        self._existe_cache = {}
        self.livros = self._carregar_livros()
        self._desenhar_arvore()
        self._desenhar_trilha()
        if self._compacto or self.barra_recolhida:
            # Recolhida com janela larga o seletor tambem esta a vista: sem
            # isto, pasta criada nao aparecia nele e a excluida continuava.
            self._atualizar_seletor_compacto()
        self._desenhar()

    def _arquivo_existe(self, livro):
        """O arquivo do livro esta no lugar? Nunca espera por um disco lento.

        Disco local responde na hora e e consultado aqui mesmo. Unidade de
        rede, pendrive e compartilhamento podem levar SEGUNDOS por consulta
        (uma por livro, com a janela parada): ali vale a ultima resposta
        conhecida -- "existe", na primeira vez -- e a conferencia roda em
        segundo plano; se algo mudou, a estante e redesenhada.
        """
        caminho = livro.get("caminho_pdf") or ""
        existe = self._existe_cache.get(caminho)
        if existe is not None:
            return existe
        if _disco_rapido(caminho):
            existe = os.path.exists(caminho)
        else:
            existe = self._existe_conhecido.get(caminho, True)
            self._existe_pendentes.add(caminho)
            if not self._conferindo_arquivos:
                self._conferindo_arquivos = True
                self.after(30, self._conferir_arquivos)
        self._existe_cache[caminho] = existe
        return existe

    def _conferir_arquivos(self):
        pendentes, self._existe_pendentes = list(self._existe_pendentes), set()

        def conferir():
            achados = {c: os.path.exists(c) for c in pendentes}
            C.na_ui(lambda: self._arquivos_conferidos(achados), self)

        threading.Thread(target=conferir, name="estante-arquivos", daemon=True).start()

    def _arquivos_conferidos(self, achados):
        self._conferindo_arquivos = False
        mudou = any(self._existe_cache.get(c, e) != e for c, e in achados.items())
        self._existe_conhecido.update(achados)
        self._existe_cache.update(achados)
        try:
            if mudou and self.winfo_ismapped():
                self._desenhar()
        except Exception:
            pass

    def _carregar_livros(self):
        # Com filtro digitado a busca vale para a biblioteca inteira: procurar
        # um livro e mais urgente que respeitar a pasta aberta.
        if self.filtro.strip():
            return self.banco.obter_estante()
        if self.pasta_atual == TODOS:
            return self.banco.obter_estante()
        if self.pasta_atual == SOLTOS:
            return self.banco.obter_estante(soltos=True)

        ids = {int(self.pasta_atual)}
        if self.cfg.obter_bool("incluir_subpastas", True):
            ids |= self.pastas.descendentes(self.pasta_atual)
        return self.banco.obter_estante(ids_pasta=ids)

    # ------------------------------------------------------------- arvore
    def _desenhar_arvore(self):
        for widget in self.arvore.winfo_children():
            widget.destroy()
        C.limpar_registro_mortos()

        total = self.banco.contar_livros()
        self._linha_arvore(TODOS, "Todos os livros", "biblioteca", 0, total, False, None)

        soltos = self.pastas.contar_soltos()
        if soltos or self.pasta_atual == SOLTOS:
            self._linha_arvore(SOLTOS, "Sem pasta", "documento", 0, soltos, False, None)

        for pasta, profundidade in self.pastas.arvore():
            id_pasta = pasta["id_pasta"]
            # Nao desenha filhas de pastas fechadas.
            if not self._visivel_na_arvore(pasta):
                continue
            self._linha_arvore(
                id_pasta, pasta["nome"], "pasta", profundidade,
                self.pastas.contar_livros(id_pasta, recursivo=True),
                bool(pasta["n_filhas"]), pasta)

        if not self.pastas.listar_todas():
            C.rotulo(self.arvore,
                     "Crie pastas para separar seus livros\npor assunto, curso ou semestre.",
                     10, "normal", "texto_suave", wraplength=170,
                     justify="left").pack(padx=ESP["sm"], pady=ESP["md"])

    def _visivel_na_arvore(self, pasta):
        """Uma pasta so aparece se todos os ancestrais estiverem expandidos."""
        pai = pasta["id_pai"]
        while pai is not None:
            if pai not in self.expandidas:
                return False
            acima = self.pastas.obter(pai)
            pai = acima["id_pai"] if acima else None
        return True

    def _linha_arvore(self, chave, nome, icone, profundidade, contagem, tem_filhas, pasta):
        selecionada = self.pasta_atual == chave
        linha = C.quadro(self.arvore, "superficie_alt" if selecionada else "transparent",
                         raio=RAIO["sm"])
        linha.pack(fill="x", pady=1)
        if selecionada:
            C.registrar_estilo(linha, fg_color="superficie_alt")

        recuo = ESP["xs"] + profundidade * 12

        # Alvo de 24 px: a seta de 18 px era dificil de acertar.
        if tem_filhas:
            aberta = chave in self.expandidas
            seta = C.botao_icone(linha, "baixo" if aberta else "proximo",
                                 lambda c=chave: self._alternar_expansao(c),
                                 "Recolher" if aberta else "Expandir", tamanho=24, corpo=13)
            seta.pack(side="left", padx=(recuo, 0))
        else:
            C.quadro(linha, "transparent", width=24, height=24).pack(
                side="left", padx=(recuo, 0))

        # O icone vai num rotulo proprio: glifo e texto usam fontes diferentes
        # e nao cabem no mesmo widget.
        simbolo = ctk.CTkLabel(linha, text=icones.icone(icone), width=18,
                               text_color=T.destaque if selecionada else T.texto_suave,
                               font=ctk.CTkFont(icones.familia(), 13))
        C.registrar_estilo(simbolo, text_color="destaque" if selecionada else "texto_suave")
        simbolo.pack(side="left", padx=(0, 4))

        # Quanto mais fundo na arvore, menos espaco sobra para o nome antes de
        # ele passar por baixo da contagem.
        limite = max(10, 22 - profundidade * 3)
        botao = ctk.CTkButton(
            linha, text=self._encurtar(nome, limite), anchor="w", height=28,
            corner_radius=RAIO["sm"], fg_color="transparent",
            hover_color=T.borda, font=C.fonte(12, "bold" if selecionada else "normal"),
            text_color=T.texto,
            command=lambda c=chave: self.selecionar_pasta(c))
        C.registrar_estilo(botao, hover_color="borda", text_color="texto")
        botao.pack(side="left", fill="x", expand=True)
        if len(nome) > limite:
            C.Tooltip(botao, nome)

        C.rotulo(linha, str(contagem) if contagem else "", 10, "normal",
                 "texto_suave", ancora="e", width=24).pack(side="right", padx=(0, ESP["xs"]))

        if pasta is not None:
            for widget in (linha, botao):
                widget.bind("<Button-3>", lambda e, p=pasta: self._menu_pasta(p))

    def _alternar_expansao(self, chave):
        if chave in self.expandidas:
            self.expandidas.discard(chave)
        else:
            self.expandidas.add(chave)
        self._salvar_estado()
        self._desenhar_arvore()

    # ------------------------------------------------------------- trilha
    def _desenhar_trilha(self):
        for widget in self.faixa_trilha.winfo_children():
            widget.destroy()
        C.limpar_registro_mortos()

        if self.filtro.strip():
            C.rotulo(self.faixa_trilha, f"Resultados para “{self.filtro}” em toda a biblioteca",
                     12, "bold").pack(side="left")
            return

        if self.pasta_atual == TODOS:
            C.rotulo(self.faixa_trilha, "Todos os livros", 14, "bold").pack(side="left")
            return
        if self.pasta_atual == SOLTOS:
            C.rotulo(self.faixa_trilha, "Livros sem pasta", 14, "bold").pack(side="left")
            return

        trilha = self.pastas.caminho(self.pasta_atual)
        self._elo_trilha("Todos", TODOS)
        for indice, (id_pasta, nome) in enumerate(trilha):
            C.rotulo(self.faixa_trilha, "›", 12, "normal", "texto_suave").pack(
                side="left", padx=ESP["xs"])
            ultimo = indice == len(trilha) - 1
            self._elo_trilha(nome, id_pasta, ativo=ultimo)

    def _elo_trilha(self, nome, chave, ativo=False):
        if ativo:
            C.rotulo(self.faixa_trilha, nome, 14, "bold").pack(side="left")
            return
        botao = ctk.CTkButton(
            self.faixa_trilha, text=nome, height=24, corner_radius=RAIO["sm"],
            fg_color="transparent", hover_color=T.superficie_alt,
            text_color=T.texto_suave, font=ctk.CTkFont(FONTE_UI, 12),
            width=len(nome) * 7 + 12, command=lambda c=chave: self.selecionar_pasta(c))
        C.registrar_estilo(botao, hover_color="superficie_alt", text_color="texto_suave")
        botao.pack(side="left")

    # --------------------------------------------------------- grade central
    def _desenhar(self):
        for widget in self.area.winfo_children():
            widget.destroy()
        C.limpar_registro_mortos()
        self._visuais = {}
        self._leva = object()            # cancela o que faltava do desenho anterior

        itens = self._livros_visiveis()
        subpastas = ([] if self.filtro.strip() or self.pasta_atual in (TODOS, SOLTOS)
                     else self.pastas.filhas(self.pasta_atual))

        # Selecao so do que esta na tela: agir sobre um livro escondido pelo
        # filtro seria uma surpresa (e "Remover" apagaria o que nao se ve).
        self._ordem_visivel = [l["id_livro"] for l in itens]
        self.selecionados &= set(self._ordem_visivel)
        if self._ancora not in self.selecionados:
            self._ancora = None
        self._atualizar_barra_selecao()

        if not itens and not subpastas:
            self._estado_vazio_apropriado()
            return

        colunas = self._colunas()
        self._colunas_anteriores = colunas

        # Em meia tela a grade vira lista: o cartao em pe gasta a largura toda
        # com uma capa e mostra um livro de cada vez. Deitado, o mesmo espaco
        # mostra a estante inteira -- que e o ponto de ler em meia tela.
        if colunas <= 1 or self._compacto:
            self._desenhar_lista(subpastas, itens)
            self._atualizar_rodape(itens, subpastas)
            return

        # Colunas de conteudo com largura natural e uma coluna-sobra elastica no
        # fim: assim um unico livro fica encostado a esquerda em vez de flutuar
        # no meio da tela.
        self._zerar_colunas()
        for indice in range(colunas + 1):
            self.area.grid_columnconfigure(indice, weight=1 if indice == colunas else 0)
        self._colunas_config = colunas + 1

        posicao = 0
        retomar = self._livro_para_retomar(itens)
        if retomar is not None:
            self._faixa_continuar(retomar).grid(
                row=0, column=0, columnspan=colunas + 1, sticky="ew",
                padx=ESP["sm"], pady=(ESP["sm"], ESP["md"]))
            posicao = colunas               # a grade comeca na linha de baixo
        for pasta in subpastas:
            self._cartao_pasta(pasta).grid(row=posicao // colunas, column=posicao % colunas,
                                           padx=ESP["sm"], pady=ESP["sm"], sticky="nw")
            posicao += 1

        # As pastas terminam a linha antes de comecarem os livros.
        if subpastas and posicao % colunas:
            posicao += colunas - (posicao % colunas)

        def colocar(livro, vez, primeira=posicao):
            onde = primeira + vez
            self._cartao(livro).grid(row=onde // colunas, column=onde % colunas,
                                     padx=ESP["sm"], pady=ESP["sm"], sticky="nw")
        self._em_levas(itens, colocar)

        self._atualizar_rodape(itens, subpastas)

    # Livros desenhados na hora; o resto entra aos poucos.
    _PRIMEIRA_LEVA = 30
    _TEMPO_DA_LEVA = 0.03

    def _em_levas(self, itens, colocar):
        """Desenha os primeiros livros ja e os outros em pedacinhos.

        Cada cartao custa ~50 ms de janela parada: com 300 livros a estante
        congelava 15 s a cada volta da leitura ou livro fixado.
        """
        for vez, livro in enumerate(itens[:self._PRIMEIRA_LEVA]):
            colocar(livro, vez)
        faltam = list(enumerate(itens))[self._PRIMEIRA_LEVA:]
        if not faltam:
            return
        leva = self._leva
        faltam.reverse()

        def continuar():
            if leva is not self._leva or not C._existe(self):
                return
            if not self.winfo_ismapped():
                self.after(500, continuar)       # lendo um livro: a vez e dele
                return
            fim = time.monotonic() + self._TEMPO_DA_LEVA
            while faltam and time.monotonic() < fim:
                vez, livro = faltam.pop()
                colocar(livro, vez)
            if faltam:
                self.after(15, continuar)
        self.after(60, continuar)

    # ------------------------------------------------------ continuar lendo
    def _livro_para_retomar(self, itens):
        """O livro em que a pessoa parou -- so na visao geral, sem filtro.

        Abrir o programa e quase sempre para continuar o livro de ontem: ele
        ganha um lugar fixo no topo, em vez de ser procurado entre as capas.
        """
        if self.filtro.strip() or self.pasta_atual != TODOS or len(itens) < 3:
            return None
        candidatos = [l for l in itens
                      if (l.get("pagina_atual") or 0) > 0
                      and self._fracao_lida(l) < 0.995
                      and self._arquivo_existe(l)]
        if not candidatos:
            return None
        return max(candidatos, key=lambda l: l.get("data_ultimo_acesso") or "")

    def _faixa_continuar(self, livro):
        faixa = C.quadro(self.area, "superficie", raio=RAIO["lg"])
        faixa.configure(border_width=1, border_color=T.borda)
        C.registrar_estilo(faixa, fg_color="superficie", border_color="borda")
        abrir = lambda _=None: self.abrir_livro(livro)

        mini = self._miniatura(livro)
        if mini is not None:
            capa = ctk.CTkLabel(faixa, text="", image=mini, cursor="hand2")
            capa.pack(side="left", padx=(ESP["md"], ESP["sm"]), pady=ESP["md"])
            capa.bind("<Button-1>", abrir)

        C.botao(faixa, "Continuar", abrir, largura=128, altura=38).pack(
            side="right", padx=ESP["lg"])

        texto = C.quadro(faixa, "transparent")
        texto.pack(side="left", fill="x", expand=True, padx=ESP["sm"], pady=ESP["md"])
        C.rotulo(texto, "CONTINUAR LENDO", 10, "bold", "destaque").pack(anchor="w")
        titulo = C.rotulo(texto, self._encurtar(livro.get("titulo") or "Sem título", 90),
                          15, "bold", cursor="hand2")
        titulo.pack(anchor="w", fill="x")
        titulo.bind("<Button-1>", abrir)
        fracao = self._fracao_lida(livro)
        detalhe = self._info_progresso(livro, fracao)
        if livro.get("autor"):
            detalhe = f"{self._encurtar(livro['autor'], 50)}  ·  {detalhe}"
        C.rotulo(texto, detalhe, 11, "normal", "texto_suave").pack(anchor="w", fill="x")
        barra = C.BarraProgresso(texto, altura=4, fundo="superficie")
        barra.set(fracao)
        barra.pack(fill="x", pady=(ESP["sm"], 0))
        return faixa

    # ------------------------------------------------------------ modo lista
    def _zerar_colunas(self):
        """Tira o peso de todas as colunas que a grade ja usou.

        Antes so as colunas da grade NOVA eram zeradas: a coluna-sobra de
        uma grade mais larga (ex.: a 8, maximizado) continuava elastica, e a
        lista e o "Nenhum resultado" ficavam espremidos num canto.
        """
        for indice in range(max(self._colunas_config, 1) + 1):
            self.area.grid_columnconfigure(indice, weight=0)
        self._colunas_config = 0

    def _desenhar_lista(self, subpastas, itens):
        """Um item por linha, ocupando a largura toda."""
        self._zerar_colunas()
        self.area.grid_columnconfigure(0, weight=1)
        self._colunas_config = 1

        linha = 0
        for pasta in subpastas:
            self._linha_pasta(pasta).grid(row=linha, column=0, sticky="ew", pady=2)
            linha += 1
        self._em_levas(itens, lambda livro, vez, primeira=linha: self._linha_livro(livro).grid(
            row=primeira + vez, column=0, sticky="ew", pady=2))

    def _linha_pasta(self, pasta):
        id_pasta = pasta["id_pasta"]
        caixa = C.quadro(self.area, "superficie", raio=RAIO["sm"])
        caixa.grid_columnconfigure(1, weight=1)

        simbolo = ctk.CTkLabel(caixa, text=icones.icone("pasta"), width=32,
                               text_color=T.texto_suave, cursor="hand2",
                               font=ctk.CTkFont(icones.familia(), 18))
        C.registrar_estilo(simbolo, text_color="texto_suave")
        simbolo.grid(row=0, column=0, padx=(ESP["sm"], ESP["xs"]), pady=ESP["sm"])

        nome = C.rotulo(caixa, self._encurtar(pasta["nome"], 44), 12, "bold", ancora="w")
        nome.grid(row=0, column=1, sticky="ew")

        quantos = self.pastas.contar_livros(id_pasta, recursivo=True)
        C.rotulo(caixa, plural(quantos, "livro") if quantos else "vazia", 10, "normal",
                 "texto_suave", ancora="e").grid(row=0, column=2, padx=ESP["xs"])
        C.botao_icone(caixa, "mais_opcoes", lambda p=pasta: self._menu_pasta(p),
                      "Mais ações", tamanho=26).grid(row=0, column=3, padx=(0, ESP["xs"]))

        abrir = lambda _=None, c=id_pasta: self.selecionar_pasta(c)
        for widget in (caixa, simbolo, nome):
            widget.bind("<Button-1>", abrir)
            widget.bind("<Button-3>", lambda e, p=pasta: self._menu_pasta(p))
        self._realce_lista(caixa, (caixa, simbolo, nome))
        return caixa

    def _linha_livro(self, livro):
        existe = self._arquivo_existe(livro)
        caixa = C.quadro(self.area, "superficie", raio=RAIO["sm"])
        caixa.grid_columnconfigure(1, weight=1)

        miniatura = self._miniatura(livro)
        if miniatura is not None:
            capa = ctk.CTkLabel(caixa, text="", image=miniatura, cursor="hand2")
        else:
            capa = ctk.CTkLabel(caixa, text=_rotulo_formato(livro), width=LARGURA_MINIATURA,
                                height=ALTURA_MINIATURA, fg_color=T.superficie_alt,
                                corner_radius=RAIO["sm"], cursor="hand2",
                                text_color=T.texto_suave,
                                font=ctk.CTkFont(FONTE_UI, 10, "bold"))
            C.registrar_estilo(capa, fg_color="superficie_alt", text_color="texto_suave")
        capa.grid(row=0, column=0, rowspan=3, padx=(ESP["sm"], ESP["sm"]), pady=ESP["sm"])

        titulo = C.rotulo(caixa, self._encurtar(livro.get("titulo") or "Sem título", 60),
                          12, "bold", ancora="w")
        titulo.grid(row=0, column=1, sticky="ew", pady=(ESP["sm"], 0))

        legenda = self._legenda_do_livro(livro, existe)
        C.rotulo(caixa, self._encurtar(legenda, 60), 11, "normal",
                 "perigo" if not existe else "texto_suave", ancora="w").grid(
            row=1, column=1, sticky="ew")

        fracao = self._fracao_lida(livro)
        barra = C.BarraProgresso(caixa, altura=4, fundo="superficie")
        barra.set(fracao)
        barra.grid(row=2, column=1, sticky="ew", pady=(ESP["xs"], ESP["sm"]))

        C.rotulo(caixa, self._info_progresso(livro, fracao), 10, "normal", "texto_suave",
                 ancora="e").grid(row=0, column=2, rowspan=3, padx=ESP["xs"])
        if livro.get("fixado"):
            self._selo_fixado(caixa).grid(row=0, column=3, rowspan=3)
        C.botao_icone(caixa, "mais_opcoes", lambda: self._menu_livro(livro),
                      "Mais ações", tamanho=28).grid(row=0, column=4, rowspan=3,
                                                     padx=(0, ESP["xs"]))

        abrir = lambda _=None: self._clique_livro(livro)
        for widget in (caixa, capa, titulo):
            widget.bind("<Button-1>", abrir)
            widget.bind("<Button-3>", lambda e, l=livro: self._menu_livro(l))
        self._ligar_selecao(livro["id_livro"], (caixa, capa, titulo))
        self._realce_lista(caixa, (caixa, capa, titulo))
        caixa._modo_estante = "lista"
        self._visuais[livro["id_livro"]] = caixa
        self._pintar_selecao(livro["id_livro"])
        return caixa

    @staticmethod
    def _info_progresso(livro, fracao):
        total = livro.get("total_paginas") or 0
        return (f"{int(fracao * 100)}%  ·  pág. {(livro.get('pagina_atual') or 0) + 1}"
                f"{'/' + str(total) if total else ''}")

    def _selo_fixado(self, pai):
        """O livro fixado precisa SE MOSTRAR fixado: antes so a ordem dizia."""
        selo = ctk.CTkLabel(pai, text=icones.icone("fixado"), width=20,
                            text_color=T.texto_suave, font=C.fonte(12, "normal", icones.familia())
                            if icones.eh_icone("fixado") else C.fonte(12))
        C.registrar_estilo(selo, text_color="texto_suave")
        C.Tooltip(selo, "Fixado no topo")
        return selo

    def _legenda_do_livro(self, livro, existe):
        if not existe:
            return "Arquivo ausente"
        if self.filtro.strip() or self.pasta_atual == TODOS:
            local = self._nome_da_pasta(livro.get("id_pasta"))
            if local:
                return f"em {local}"
        legenda = livro.get("autor") or ""
        categoria = (livro.get("categoria") or "").strip()
        if categoria:
            return f"{categoria}  ·  {legenda}" if legenda else categoria
        return legenda

    @staticmethod
    def _realce_lista(caixa, widgets):
        # Na lista a selecao e marcada pela borda, entao o hover (fundo) nao
        # precisa saber dela.
        def entrar(_=None):
            caixa.configure(fg_color=T.superficie_alt)

        def sair(_=None):
            caixa.configure(fg_color=T.superficie)

        for widget in widgets:
            widget.bind("<Enter>", entrar, add=True)
            widget.bind("<Leave>", sair, add=True)

    def _miniatura(self, livro):
        """Capa pequena da linha, em cache separado do cartao da grade."""
        id_livro = livro["id_livro"]
        if id_livro in self.miniaturas:
            return self.miniaturas[id_livro]
        caminho = livro.get("caminho_capa")
        if not caminho or not os.path.exists(caminho):
            return None
        try:
            imagem = Image.open(caminho)
            ctk_img = ctk.CTkImage(light_image=imagem, dark_image=imagem,
                                   size=(LARGURA_MINIATURA, ALTURA_MINIATURA))
            self.miniaturas[id_livro] = ctk_img
            return ctk_img
        except Exception:
            return None

    def _atualizar_rodape(self, itens, subpastas):
        partes = []
        if subpastas:
            partes.append(plural(len(subpastas), "pasta"))
        partes.append(plural(len(itens), "livro"))
        faltando = sum(1 for l in itens if not self._arquivo_existe(l))
        if faltando:
            partes.append(f"{faltando} com arquivo ausente")
        self.rodape.configure(text="  ·  ".join(partes))

    def _estado_vazio_apropriado(self):
        if self.filtro.strip():
            self._estado_vazio("busca", "Nenhum resultado",
                               f"Nada corresponde a “{self.filtro}”.",
                               "Limpar filtro", self._limpar_filtro)
        elif isinstance(self.pasta_atual, int):
            nome = (self.pastas.obter(self.pasta_atual) or {}).get("nome", "esta pasta")
            self._estado_vazio(
                "pasta", f"“{nome}” está vazia",
                "Adicione PDFs e EPUBs direto aqui ou crie subpastas\npara separar por matéria.",
                "Adicionar livro nesta pasta", self.adicionar_livros)
        elif self.pasta_atual == SOLTOS:
            self._estado_vazio("confirmado", "Nenhum livro solto",
                               "Todos os seus livros já estão organizados em pastas.",
                               "Ver todos os livros", lambda: self.selecionar_pasta(TODOS))
        else:
            self._estado_vazio(
                "biblioteca", "Sua biblioteca está vazia",
                "Adicione um PDF ou EPUB e ele vira um livro refluído, pronto para ler\n"
                "em meia tela ao lado das suas outras janelas."
                + ("\nTambém dá para arrastar os arquivos para cá."
                   if getattr(self.controlador, "dnd_disponivel", False) else ""),
                "Adicionar primeiro livro", self.adicionar_livros)
        self.rodape.configure(text="")

    def _estado_vazio(self, icone, titulo, descricao, texto_botao, comando):
        caixa = C.quadro(self.area, "transparent")
        caixa.grid(row=0, column=0, pady=80)
        self._zerar_colunas()
        self.area.grid_columnconfigure(0, weight=1)
        self._colunas_config = 1
        simbolo = ctk.CTkLabel(caixa, text=icones.icone(icone), text_color=T.texto_suave,
                               font=ctk.CTkFont(icones.familia(), 44))
        C.registrar_estilo(simbolo, text_color="texto_suave")
        simbolo.pack()
        C.rotulo(caixa, titulo, 17, "bold", ancora="center").pack(pady=(ESP["md"], ESP["xs"]))
        C.rotulo(caixa, descricao, 12, "normal", "texto_suave", ancora="center",
                 justify="center").pack()
        C.botao(caixa, texto_botao, comando, largura=230, altura=38).pack(pady=ESP["xl"])

    # =====================================================================
    # LISTAGEM E ORDENACAO
    # =====================================================================
    def _livros_visiveis(self):
        termo = _sem_acento(self.filtro).strip()
        itens = self.livros
        if termo:
            itens = [l for l in itens
                     if termo in _sem_acento(l.get("titulo"))
                     or termo in _sem_acento(l.get("autor"))
                     or termo in _sem_acento(l.get("categoria"))
                     or termo in _sem_acento(os.path.basename(l.get("caminho_pdf") or ""))]

        ordem = self.cfg.obter("ordenacao_estante", "Recentes")
        if ordem == "Título":
            itens = sorted(itens, key=lambda l: _sem_acento(l.get("titulo")))
        elif ordem == "Progresso":
            itens = sorted(itens, key=self._fracao_lida, reverse=True)
        elif ordem == "Adicionados":
            itens = sorted(itens, key=lambda l: l.get("data_adicao") or "", reverse=True)
        else:
            itens = sorted(itens, key=lambda l: l.get("data_ultimo_acesso") or "",
                           reverse=True)
        # "Fixar no topo" vale em QUALQUER ordem (antes so em Recentes). A
        # ordenacao do Python e estavel: dentro de cada grupo a ordem
        # escolhida se mantem.
        return sorted(itens, key=lambda l: not l.get("fixado"))

    @staticmethod
    def _fracao_lida(livro):
        total = livro.get("total_paginas") or 0
        if total <= 1:
            return 0.0
        return min(1.0, ((livro.get("pagina_atual") or 0) + 1) / total)

    def _colunas(self):
        largura = 0
        for widget in (self.area, self):
            try:
                largura = widget.winfo_width()
            except Exception:
                largura = 0
            if largura > 50:
                break
        if largura <= 50:                    # ainda nao medido no primeiro desenho
            largura = 980
        # `winfo_width` devolve PIXEL DE TELA; `LARGURA_CARTAO` esta em unidades
        # do CustomTkinter, que ele multiplica pelo fator de escala ao desenhar.
        # Comparar os dois direto fazia caber uma coluna a mais do que cabe --
        # e o ultimo livro de cada linha aparecia cortado na borda da janela.
        try:
            escala = ctk.ScalingTracker.get_widget_scaling(self) or 1.0
        except Exception:
            escala = 1.0
        util = largura / escala - 2 * ESP["lg"] - LARGURA_ROLAGEM
        return max(1, int(util // (LARGURA_CARTAO + 2 * ESP["sm"])))

    # =====================================================================
    # CARTOES
    # =====================================================================
    def _cartao_pasta(self, pasta):
        id_pasta = pasta["id_pasta"]
        cartao = C.quadro(self.area, "superficie", raio=RAIO["md"], width=LARGURA_CARTAO)
        cartao.configure(border_width=1, border_color=T.superficie)
        C.registrar_estilo(cartao, fg_color="superficie")

        icone = ctk.CTkLabel(cartao, text=icones.icone("pasta"),
                             width=LARGURA_CARTAO - 24, height=76,
                             fg_color=T.superficie_alt, corner_radius=RAIO["sm"],
                             cursor="hand2", text_color=T.texto_suave,
                             font=ctk.CTkFont(icones.familia(), 34))
        C.registrar_estilo(icone, fg_color="superficie_alt")
        icone.pack(padx=ESP["sm"], pady=(ESP["sm"], ESP["xs"]))

        nome = C.rotulo(cartao, self._encurtar(pasta["nome"], 36), 11, "bold",
                        wraplength=LARGURA_CARTAO - 24, justify="left")
        nome.pack(fill="x", padx=ESP["sm"])

        total = self.pastas.contar_livros(id_pasta, recursivo=True)
        detalhe = plural(total, "livro")
        if pasta["n_filhas"]:
            detalhe += "  ·  " + plural(pasta["n_filhas"], "subpasta")
        C.rotulo(cartao, detalhe, 10, "normal", "texto_suave",
                 wraplength=LARGURA_CARTAO - 24, justify="left").pack(fill="x", padx=ESP["sm"])

        rodape = C.quadro(cartao, "transparent")
        rodape.pack(fill="x", padx=ESP["xs"], pady=(ESP["xs"], ESP["xs"]))
        C.botao_icone(rodape, "mais_opcoes", lambda p=pasta: self._menu_pasta(p),
                      "Renomear, mover ou excluir", tamanho=26).pack(side="right")

        abrir = lambda _=None: self.selecionar_pasta(id_pasta)
        for widget in (icone, nome):
            widget.bind("<Button-1>", abrir)
        for widget in (cartao, icone, nome):
            widget.bind("<Button-3>", lambda e, p=pasta: self._menu_pasta(p))
        self._realce(cartao, (cartao, icone, nome))
        return cartao

    def _cartao(self, livro):
        id_livro = livro["id_livro"]
        existe = self._arquivo_existe(livro)

        cartao = C.quadro(self.area, "superficie", raio=RAIO["md"], width=LARGURA_CARTAO)
        cartao.configure(border_width=1, border_color=T.superficie)
        C.registrar_estilo(cartao, fg_color="superficie")

        capa = self._capa(livro, id_livro)
        if capa is not None:
            widget_capa = ctk.CTkLabel(cartao, text="", image=capa, cursor="hand2")
        else:
            widget_capa = ctk.CTkLabel(
                cartao, text=_rotulo_formato(livro), width=LARGURA_CARTAO - 24, height=ALTURA_CAPA,
                fg_color=T.superficie_alt, corner_radius=RAIO["sm"], cursor="hand2",
                text_color=T.texto_suave, font=ctk.CTkFont(FONTE_UI, 22, "bold"))
            C.registrar_estilo(widget_capa, fg_color="superficie_alt", text_color="texto_suave")
        widget_capa.pack(padx=ESP["sm"], pady=(ESP["sm"], ESP["xs"]))

        titulo = livro.get("titulo") or "Sem título"
        # Duas linhas reservadas, com o texto no alto: titulo curto ou longo,
        # o autor e a barra de progresso caem na mesma altura em todo cartao.
        lbl_titulo = C.rotulo(cartao, self._encurtar(titulo, 40), 11, "bold",
                              ancora="nw", wraplength=LARGURA_CARTAO - 24, justify="left",
                              height=34)
        lbl_titulo.pack(fill="x", padx=ESP["sm"])

        # Quando a busca ignora as pastas, mostrar onde o livro mora evita
        # aquela pergunta de "mas em que pasta esse estava?".
        legenda = livro.get("autor") or ""
        categoria = (livro.get("categoria") or "").strip()
        if categoria:
            legenda = f"{categoria}  ·  {legenda}" if legenda else categoria
        if self.filtro.strip() or self.pasta_atual == TODOS:
            local = self._nome_da_pasta(livro.get("id_pasta"))
            if local:
                legenda = f"em {local}"
        if not existe:
            legenda = "Arquivo ausente"
        C.rotulo(cartao, self._encurtar(legenda, 28), 11, "normal",
                 "perigo" if not existe else "texto_suave",
                 ancora="w").pack(fill="x", padx=ESP["sm"])

        fracao = self._fracao_lida(livro)
        barra = C.BarraProgresso(cartao, altura=4, fundo="superficie")
        barra.set(fracao)
        barra.pack(fill="x", padx=ESP["sm"], pady=(ESP["sm"], ESP["xs"]))

        C.rotulo(cartao, self._info_progresso(livro, fracao), 10, "normal", "texto_suave",
                 ancora="w").pack(fill="x", padx=ESP["sm"])

        # Texto puro em vez de emoji: some a poluicao de cor no cartao.
        selos = []
        if livro.get("n_grifos"):
            selos.append(f"{livro['n_grifos']} grifos")
        if livro.get("n_notas"):
            selos.append(f"{livro['n_notas']} notas")
        if livro.get("n_favoritos"):
            selos.append(f"{livro['n_favoritos']} marcas")

        rodape = C.quadro(cartao, "transparent")
        rodape.pack(fill="x", padx=ESP["xs"], pady=(ESP["xs"], ESP["xs"]))
        C.botao_icone(rodape, "mais_opcoes", lambda: self._menu_livro(livro), "Mais ações",
                      tamanho=28).pack(side="right")
        if livro.get("fixado"):
            self._selo_fixado(rodape).pack(side="right")
        if selos:
            # Quebra em vez de alargar: "123 grifos · 45 notas · 12 marcas"
            # esticava o cartao alem da conta de colunas e cortava o ultimo.
            C.rotulo(rodape, " · ".join(selos), 10, "normal", "texto_suave",
                     wraplength=LARGURA_CARTAO - 70, justify="left").pack(
                side="left", padx=ESP["xs"])

        abrir = lambda _=None: self._clique_livro(livro)
        for widget in (widget_capa, lbl_titulo):
            widget.bind("<Button-1>", abrir)
        cartao.bind("<Double-Button-1>", abrir)
        for widget in (cartao, widget_capa, lbl_titulo):
            widget.bind("<Button-3>", lambda e, l=livro: self._menu_livro(l))
        self._ligar_selecao(id_livro, (cartao, widget_capa, lbl_titulo))
        self._realce(cartao, (cartao, widget_capa, lbl_titulo), id_livro)
        cartao._modo_estante = "grade"
        self._visuais[id_livro] = cartao
        self._pintar_selecao(id_livro)
        return cartao

    def _realce(self, cartao, widgets, id_livro=None):
        def entrar(_=None):
            cartao.configure(border_color=T.destaque)

        def sair(_=None):
            # Cartao selecionado mantem a borda de destaque ao perder o hover.
            if id_livro is not None and id_livro in self.selecionados:
                return
            cartao.configure(border_color=T.superficie)

        for widget in widgets:
            widget.bind("<Enter>", entrar, add=True)
            widget.bind("<Leave>", sair, add=True)

    def _nome_da_pasta(self, id_pasta):
        if not id_pasta:
            return ""
        pasta = self.pastas.obter(id_pasta)
        return pasta["nome"] if pasta else ""

    def _capa(self, livro, id_livro):
        if id_livro in self.capas:
            return self.capas[id_livro]
        caminho = livro.get("caminho_capa")
        if not caminho or not os.path.exists(caminho):
            return None
        try:
            # Moldura FIXA, com a capa inteira dentro e apoiada embaixo, como
            # livros numa prateleira. Com a altura seguindo a proporcao de
            # cada PDF, os cartoes de uma mesma linha tinham alturas
            # diferentes e titulo, autor e progresso nunca se alinhavam.
            largura, altura = LARGURA_CARTAO - 24, ALTURA_CAPA
            imagem = _capa_na_moldura(Image.open(caminho), largura, altura)
            ctk_img = ctk.CTkImage(light_image=imagem, dark_image=imagem,
                                   size=(largura, altura))
            self.capas[id_livro] = ctk_img
            return ctk_img
        except Exception:
            return None

    @staticmethod
    def _encurtar(texto, limite):
        texto = (texto or "").strip()
        return texto if len(texto) <= limite else texto[:limite - 1] + "…"

    # =====================================================================
    # PASTAS — ACOES
    # =====================================================================
    def selecionar_pasta(self, chave):
        self.pasta_atual = chave
        # Trocar de pasta e trocar de contexto: a selecao anterior nao vale.
        self.selecionados.clear()
        self._ancora = None
        # Com filtro digitado a busca ignora as pastas: clicar numa pasta
        # parecia nao fazer nada. Escolher uma pasta e sair da busca.
        if self.filtro:
            self._cancelar_filtro_agendado()
            self.entry_filtro.delete(0, "end")
            self.filtro = ""
        try:
            self.area._parent_canvas.yview_moveto(0)    # nova pasta comeca do topo
        except Exception:
            pass
        if isinstance(chave, int):
            # Abre a trilha ate a pasta escolhida para ela ficar visivel.
            for id_pasta, _ in self.pastas.caminho(chave)[:-1]:
                self.expandidas.add(id_pasta)
        self._salvar_estado()
        self.recarregar()

    def _nova_pasta(self, id_pai):
        def criar(nome):
            novo = self.pastas.criar(nome, id_pai)
            if id_pai is not None:
                self.expandidas.add(id_pai)
            self.selecionar_pasta(novo)
            C.Toast.mostrar(self, f"Pasta “{nome}” criada.", "ok", 1500)

        destino = self._nome_da_pasta(id_pai)
        Modais.pedir_texto(
            self, "Nova pasta",
            f"Dentro de “{destino}”" if destino else "Na raiz da biblioteca",
            "", criar, texto_ok="Criar")

    def _menu_pasta(self, pasta):
        Modais.menu_pasta(
            self, pasta,
            ao_abrir=lambda: self.selecionar_pasta(pasta["id_pasta"]),
            ao_nova_sub=lambda: self._nova_pasta(pasta["id_pasta"]),
            ao_renomear=lambda: self._renomear_pasta(pasta),
            ao_mover=lambda: self._mover_pasta(pasta),
            ao_excluir=lambda: self._excluir_pasta(pasta),
        )

    def _renomear_pasta(self, pasta):
        def aplicar(nome):
            self.pastas.renomear(pasta["id_pasta"], nome)
            self.recarregar()
            C.Toast.mostrar(self, "Pasta renomeada.", "ok", 1400)

        Modais.pedir_texto(self, "Renomear pasta", "Novo nome",
                           pasta["nome"], aplicar, texto_ok="Renomear")

    def _mover_pasta(self, pasta):
        def aplicar(destino):
            if self.pastas.mover(pasta["id_pasta"], destino):
                if destino is not None:
                    self.expandidas.add(destino)
                self.recarregar()
                C.Toast.mostrar(self, "Pasta movida.", "ok", 1400)
            else:
                C.Toast.mostrar(self, "Não dá para mover uma pasta para dentro dela mesma.",
                                "erro", 2600)

        proibidos = {pasta["id_pasta"]} | self.pastas.descendentes(pasta["id_pasta"])
        Modais.escolher_pasta(self, self.pastas, aplicar,
                              titulo=f"Mover “{pasta['nome']}” para",
                              excluir_ids=proibidos, atual=pasta["id_pai"])

    def _excluir_pasta(self, pasta):
        total = self.pastas.contar_livros(pasta["id_pasta"], recursivo=True)
        subpastas = len(self.pastas.descendentes(pasta["id_pasta"]))

        detalhes = []
        if subpastas:
            detalhes.append(plural(subpastas, "subpasta também será excluída",
                                   "subpastas também serão excluídas"))
        if total:
            detalhes.append(plural(total, "livro volta", "livros voltam") + " para “Sem pasta”")
        extra = ("\n\n" + "\n".join("• " + d for d in detalhes)) if detalhes else ""

        def confirmar():
            # As subpastas somem junto: se a aberta era uma delas, a estante
            # ficaria apontando para uma pasta inexistente (e adicionar PDF
            # ali falhava por chave estrangeira).
            alvos = {pasta["id_pasta"]} | set(self.pastas.descendentes(pasta["id_pasta"]))
            self.pastas.excluir(pasta["id_pasta"])
            if self.pasta_atual in alvos:
                self.pasta_atual = TODOS
            self.recarregar()
            C.Toast.mostrar(self, "Pasta excluída. Nenhum livro foi apagado.", "ok", 2200)

        Modais.confirmar(
            self, "Excluir pasta",
            f"“{pasta['nome']}” será removida da organização.{extra}\n\n"
            "Nenhum livro é apagado da biblioteca nem do disco.",
            texto_ok="Excluir pasta", perigo=True, ao_confirmar=confirmar)

    def _renomear_livro(self, livro):
        """Titulo escolhido a mao: PDFs sem metadado caem no nome do arquivo,
        que as vezes e so um numero."""
        def aplicar(nome):
            self.banco.definir_titulo(livro["id_livro"], nome)
            self.recarregar()
            C.Toast.mostrar(self, "Título atualizado.", "ok", 1400)

        Modais.pedir_texto(self, "Renomear livro", "Como ele aparece na estante",
                           livro.get("titulo") or "", aplicar,
                           texto_ok="Renomear", dica="Título do livro")

    def _definir_categoria(self, livro):
        """Camada 2: organiza a estante, nao muda a leitura."""
        def aplicar(valor):
            self.banco.definir_preferencia(livro["id_livro"], "categoria",
                                           "" if valor == "Sem categoria" else valor)
            self.recarregar()
            C.Toast.mostrar(self, "Categoria atualizada.", "ok", 1400)

        atual = normalizar_categoria(livro.get("categoria"))
        if not atual:
            atual = adivinhar_categoria(livro.get("titulo"), livro.get("autor"))
        Modais.escolher_da_lista(
            self, "Categoria do livro",
            "Serve para organizar e filtrar a estante. Não altera a leitura: "
            "quem manda na exibição é o tipo de renderização (Ctrl+P no leitor).",
            ["Sem categoria"] + [c for c in CATEGORIAS if c],
            atual if atual else "Sem categoria", aplicar)

    def _mover_livro(self, livro):
        self._mover_livros([livro])

    def _mover_livros(self, livros, ao_concluir=None):
        """Um livro (menu "⋯") ou varios (selecao) vao para a mesma pasta."""
        if not livros:
            return

        def aplicar(destino):
            for livro in livros:
                self.pastas.definir_pasta_do_livro(livro["id_livro"], destino)
            if ao_concluir:
                ao_concluir()
            self.recarregar()
            nome = self._nome_da_pasta(destino) or "Sem pasta"
            quantos = "Movido" if len(livros) == 1 else f"{len(livros)} livros movidos"
            C.Toast.mostrar(self, f"{quantos} para “{nome}”.", "ok", 1600)

        if len(livros) == 1:
            titulo = f"Mover “{self._encurtar(livros[0].get('titulo'), 34)}” para"
        else:
            titulo = f"Mover {len(livros)} livros para"
        # Pasta atual marcada so se todos ja moram na mesma.
        atuais = {livro.get("id_pasta") for livro in livros}
        Modais.escolher_pasta(self, self.pastas, aplicar, titulo=titulo,
                              atual=atuais.pop() if len(atuais) == 1 else None,
                              permitir_raiz=True)

    def _alternar_subpastas(self):
        self.cfg.definir_bool("incluir_subpastas", bool(self.switch_sub.get()))
        self.recarregar()

    def _ao_escolher_pasta_compacta(self, rotulo):
        chave = self._mapa_compacto.get(rotulo)
        if chave is not None:
            self.selecionar_pasta(chave)

    def _atualizar_seletor_compacto(self):
        rotulos = ["Todos os livros"]
        self._mapa_compacto = {"Todos os livros": TODOS}
        if self.pastas.contar_soltos():
            rotulos.append("Sem pasta")
            self._mapa_compacto["Sem pasta"] = SOLTOS
        for pasta, profundidade in self.pastas.arvore():
            rotulo = f"{'   ' * profundidade}{pasta['nome']}"
            # Duas subpastas "Provas" em pais diferentes teriam o mesmo
            # rotulo e o dicionario abriria a errada: desempata com espacos
            # invisiveis no fim, que nao mudam o que se ve.
            while rotulo in self._mapa_compacto:
                rotulo += " "
            rotulos.append(rotulo)
            self._mapa_compacto[rotulo] = pasta["id_pasta"]

        self.seletor_pasta.configure(values=rotulos)
        atual = next((r for r, c in self._mapa_compacto.items() if c == self.pasta_atual),
                     "Todos os livros")
        self.seletor_pasta.set(atual)

    # =====================================================================
    # LIVROS — ACOES
    # =====================================================================
    def abrir_livro(self, livro):
        caminho = livro.get("caminho_pdf") or ""
        if not os.path.exists(caminho):
            self._arquivo_ausente(livro)
            return
        # Senha lembrada pode deixar de servir (banco copiado de outra conta
        # do Windows, arquivo trocado por outro com senha nova): pergunta de
        # novo aqui, porque o leitor so sabe dizer "nao foi possivel abrir".
        if not self.desbloquear(caminho):
            return
        self.controlador.mostrar_tela("leitor", livro["id_livro"])

    def _arquivo_ausente(self, livro):
        def relocalizar():
            novo = filedialog.askopenfilename(
                parent=self.winfo_toplevel(),
                title=f"Localizar “{livro.get('titulo')}”",
                filetypes=TIPOS_ARQUIVO)
            if not novo:
                return

            def aplicar():
                if not mesmo_arquivo:
                    # Outra edicao: o indice de busca, o OCR e o sumario
                    # montado eram do arquivo antigo -- Ctrl+F e o assistente
                    # responderiam com paginas que nao existem mais.
                    antigo = livro.get("caminho_pdf")
                    threading.Thread(
                        target=lambda: apagar_caches(livro["id_livro"], antigo),
                        daemon=True).start()
                self.banco.definir_caminho(livro["id_livro"], novo)
                try:
                    meta = self.pdf_service.extrair_metadados(novo)
                    self.banco.definir_total_paginas(livro["id_livro"],
                                                     meta["total_paginas"])
                except Exception:
                    pass
                self.recarregar()
                C.Toast.mostrar(self, "Caminho atualizado.", "ok")

            # Grifos sao offsets de caractere: apontar para outra edicao
            # espalharia todos no lugar errado sem ninguem perceber.
            mesmo_arquivo = self.pdf_service.gerar_id_unico(novo) == livro["id_livro"]
            if mesmo_arquivo:
                aplicar()
            else:
                Modais.confirmar(
                    self, "Arquivo diferente",
                    "Este arquivo não é idêntico ao original (outra edição ou "
                    "arquivo modificado).\n\nGrifos e marcações podem cair em "
                    "lugares errados. Usar mesmo assim?",
                    texto_ok="Usar este arquivo", ao_confirmar=aplicar)

        Modais.confirmar(
            self, "Arquivo não encontrado",
            f"O arquivo de “{livro.get('titulo')}” não está mais em:\n\n"
            f"{livro.get('caminho_pdf')}\n\n"
            "Você pode apontar o novo local do arquivo sem perder grifos e notas.",
            texto_ok="Localizar arquivo", ao_confirmar=relocalizar)

    def adicionar_livros(self):
        caminhos = filedialog.askopenfilenames(
            parent=self.winfo_toplevel(), title="Escolher livros (PDF ou EPUB)", filetypes=TIPOS_ARQUIVO)
        if not caminhos:
            return
        self.importar_arquivos(caminhos)

    def desbloquear(self, caminho) -> bool:
        """Garante que um PDF protegido possa ser aberto; pede a senha se preciso.

        True se o arquivo nao tem senha, ja tinha uma lembrada que funciona,
        ou o usuario acertou agora. A senha nova fica na memoria da sessao e,
        cifrada com DPAPI, no banco -- reabrir o livro nao pergunta de novo.
        """
        if not self.pdf_service.precisa_senha(caminho):
            return True
        senha = C.pedir_senha(self, os.path.basename(caminho),
                              lambda s: self.pdf_service.testar_senha(caminho, s))
        if senha is None:
            return False
        self.pdf_service.lembrar_senha(caminho, senha)
        try:
            if not self.banco.definir_senha(self.pdf_service.gerar_id_unico(caminho), senha):
                print("[Estante] DPAPI indisponivel: senha lembrada so nesta sessao.")
        except Exception as erro:
            print(f"[Estante] Nao foi possivel guardar a senha: {erro}")
        return True

    def importar_arquivos(self, caminhos):
        """Adiciona arquivos a pasta aberta (botao "Adicionar" e arrastar-soltar).

        UM arquivo por volta do laco do Tk, com progresso e "Parar". Antes o
        laco inteiro rodava de uma vez: ler metadados e capa abre cada
        arquivo, e um EPUB ainda e paginado inteiro -- com 20 livros o
        Windows mostrava "Nao respondendo" sem dizer nada por minutos.
        """
        # O pedido de senha espera a resposta com o resto da janela viva: um
        # segundo "Adicionar" ou outro arrasto nesse meio tempo nao pode
        # comecar uma importacao paralela.
        if self._importando:
            C.Toast.mostrar(self, "Ainda adicionando os livros anteriores…", "info", 1600)
            return
        caminhos = list(caminhos)
        livros = [c for c in caminhos if eh_livro(c)]
        ignorados = len(caminhos) - len(livros)
        if not livros:
            C.Toast.mostrar(self, "Nada a adicionar: só PDF e EPUB entram na estante."
                            if ignorados else "Nada a adicionar.", "info", 2200)
            return
        self._importando = {
            "fila": livros, "total": len(livros), "feitos": 0,
            # Os novos livros caem na pasta que esta aberta -- e o
            # comportamento esperado de qualquer gerenciador de arquivos.
            "destino": self.pasta_atual if isinstance(self.pasta_atual, int) else None,
            "novos": 0, "repetidos": 0, "protegidos": 0, "epubs": 0,
            "ignorados": ignorados, "falhas": [], "cancelado": False,
        }
        self.rodape.grid_remove()
        self.faixa_importacao.grid()
        try:
            self.configure(cursor="watch")
        except Exception:
            pass
        self.after(1, self._importar_proximo)

    def _cancelar_importacao(self):
        if self._importando:
            self._importando["cancelado"] = True
            self.lbl_importacao.configure(text="Parando depois deste arquivo…")

    def _importar_proximo(self):
        estado = self._importando
        if not estado:
            return
        if estado["cancelado"] or not estado["fila"]:
            self._concluir_importacao()
            return
        caminho = estado["fila"].pop(0)
        estado["feitos"] += 1
        nome = os.path.basename(caminho)
        self.lbl_importacao.configure(
            text=f"Adicionando {estado['feitos']}/{estado['total']} — "
                 f"{self._encurtar(nome, 60)}")
        self.barra_importacao.set((estado["feitos"] - 1) / max(1, estado["total"]))
        try:
            # Pinta o rotulo ANTES do trabalho pesado deste arquivo.
            self.update_idletasks()
        except Exception:
            pass
        self._importar_um(caminho, estado)
        self.after(1, self._importar_proximo)

    def _importar_um(self, caminho, estado):
        if not os.path.exists(caminho):
            estado["falhas"].append((os.path.basename(caminho), "arquivo não encontrado"))
            return
        try:
            id_livro = self.pdf_service.gerar_id_unico(caminho)
            if self.banco.existe(id_livro):
                # So reaponta se o arquivo conhecido sumiu: importar uma copia
                # (pendrive, Downloads) nao pode tirar a estante do original.
                atual = (self.banco.obter_livro(id_livro) or {}).get("caminho_pdf") or ""
                if not os.path.exists(atual):
                    self.banco.definir_caminho(id_livro, caminho)
                estado["repetidos"] += 1
                return
            if not self.desbloquear(caminho):
                estado["protegidos"] += 1
                return
            meta = self.pdf_service.extrair_metadados(caminho)
            capa = self.pdf_service.extrair_capa(caminho, id_livro)
            self.banco.adicionar_livro(id_livro, caminho, capa, meta["titulo"],
                                       meta["autor"], meta["total_paginas"],
                                       id_pasta=estado["destino"])
            estado["novos"] += 1
            if caminho.lower().endswith(".epub"):
                # Pagina o EPUB agora, em outro processo: e o que faz ele
                # abrir na hora depois, sem travar a leitura.
                preparar_epub(caminho)
                estado["epubs"] += 1
        except Exception as erro:
            print(f"[Estante] Falha ao adicionar {caminho}: {erro}")
            estado["falhas"].append((os.path.basename(caminho), C.mensagem_erro(erro)))

    def _concluir_importacao(self):
        estado = self._importando
        self._importando = False
        try:
            self.configure(cursor="")
        except Exception:
            pass
        self.faixa_importacao.grid_remove()
        self.rodape.grid()
        self.recarregar()

        partes = []
        if estado["novos"]:
            nome = self._nome_da_pasta(estado["destino"])
            partes.append(plural(estado["novos"], "adicionado") + (f" em “{nome}”" if nome else ""))
        if estado["repetidos"]:
            partes.append(f"{estado['repetidos']} já na estante")
        if estado["protegidos"]:
            partes.append(plural(estado["protegidos"], "protegido") + " por senha")
        if estado["falhas"]:
            partes.append(f"{len(estado['falhas'])} com erro")
        if estado["ignorados"]:
            partes.append(plural(estado["ignorados"], "ignorado (não é PDF nem EPUB)",
                                  "ignorados (não são PDF nem EPUB)"))
        if estado["cancelado"] and estado["fila"]:
            partes.append(plural(len(estado["fila"]), "não adicionado", "não adicionados")
                          + ": importação parada")
        if estado["epubs"]:
            partes.append("EPUB sendo preparado em segundo plano (alguns segundos)")
        C.Toast.mostrar(self, "  ·  ".join(partes) or "Nada a fazer",
                        "ok" if estado["novos"] else "info", 2600)

        if estado["falhas"]:
            # O motivo de cada falha, em vez de so "N com erro" (o detalhe
            # ia para o console, que ninguem ve no programa instalado).
            linhas = [f"• {self._encurtar(nome, 44)} — {motivo}"
                      for nome, motivo in estado["falhas"][:8]]
            if len(estado["falhas"]) > 8:
                linhas.append(f"• e mais {len(estado['falhas']) - 8}")
            Modais.aviso(self, "Alguns arquivos não entraram",
                         "\n".join(linhas))

    def _menu_livro(self, livro):
        Modais.menu_livro(
            self, livro, self._nome_da_pasta(livro.get("id_pasta")),
            ao_abrir=lambda: self.abrir_livro(livro),
            ao_renomear=lambda: self._renomear_livro(livro),
            ao_categorizar=lambda: self._definir_categoria(livro),
            ao_mover=lambda: self._mover_livro(livro),
            ao_fixar=lambda: self._fixar(livro),
            ao_abrir_pasta=lambda: self._abrir_pasta_arquivo(livro),
            ao_recriar_capa=lambda: self._recriar_capa(livro),
            ao_remover=lambda: self._remover(livro),
        )

    def _fixar(self, livro):
        fixado = self.banco.alternar_fixado(livro["id_livro"])
        self.recarregar()
        C.Toast.mostrar(self, "Fixado no topo." if fixado else "Desafixado.", "ok", 1400)

    def _abrir_pasta_arquivo(self, livro):
        caminho = livro.get("caminho_pdf") or ""
        pasta = os.path.dirname(caminho)
        if not os.path.isdir(pasta):
            C.Toast.mostrar(self, "Pasta indisponível.", "erro")
            return
        try:
            if sys.platform == "win32":
                if os.path.exists(caminho):
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(caminho)])
                else:
                    os.startfile(pasta)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", pasta])
            else:
                subprocess.Popen(["xdg-open", pasta])
        except Exception as erro:
            C.Toast.mostrar(self, f"Não foi possível abrir: {C.mensagem_erro(erro)}", "erro")

    def _recriar_capa(self, livro):
        caminho = livro.get("caminho_pdf") or ""
        if not os.path.exists(caminho):
            self._arquivo_ausente(livro)
            return
        try:
            capa = self.pdf_service.extrair_capa(caminho, livro["id_livro"], forcar=True)
        except Exception as erro:
            print(f"[Estante] Falha ao recriar a capa: {erro}")
            capa = None
        if not capa:
            # Antes dizia "Capa atualizada." mesmo quando nada mudava.
            C.Toast.mostrar(self, "Não deu para gerar a capa deste arquivo "
                                  "(protegido ou danificado?).", "erro", 2600)
            return
        # Sem gravar o caminho, um livro cuja capa apontava para um
        # arquivo morto continuava mostrando o marcador "PDF".
        self.banco.atualizar_metadados(
            livro["id_livro"], livro.get("titulo") or "", livro.get("autor") or "",
            livro.get("total_paginas") or 0, capa)
        self.capas.pop(livro["id_livro"], None)
        self.miniaturas.pop(livro["id_livro"], None)
        self.recarregar()
        C.Toast.mostrar(self, "Capa atualizada.", "ok", 1400)

    def _remover(self, livro):
        self._remover_livros([livro])

    def _remover_livros(self, livros, ao_concluir=None):
        """Remove um ou varios livros com UMA confirmacao so."""
        if not livros:
            return

        def confirmar():
            for livro in livros:
                self.banco.remover_livro(livro["id_livro"])
                self.capas.pop(livro["id_livro"], None)
                self.miniaturas.pop(livro["id_livro"], None)
            # Indice, OCR e EPUB paginado sao caches do Lumina, nao o livro:
            # o arquivo original no disco nunca e tocado.
            restos = [(l["id_livro"], l.get("caminho_pdf")) for l in livros]
            threading.Thread(
                target=lambda: [apagar_caches(i, c) for i, c in restos],
                daemon=True).start()
            if ao_concluir:
                ao_concluir()
            self.recarregar()
            C.Toast.mostrar(self, "Livro removido da biblioteca." if len(livros) == 1
                            else f"{len(livros)} livros removidos da biblioteca.", "ok")

        if len(livros) == 1:
            alvo = f"“{livros[0].get('titulo')}” sai"
        else:
            nomes = "\n".join("• " + self._encurtar(l.get("titulo") or "Sem título", 48)
                              for l in livros[:4])
            resto = f"\n• e mais {len(livros) - 4}" if len(livros) > 4 else ""
            alvo = f"{len(livros)} livros saem"
            alvo = f"{nomes}{resto}\n\n{alvo}"
        Modais.confirmar(
            self, "Remover da biblioteca",
            f"{alvo} da estante junto com seus grifos, "
            "marcadores e anotações.\n\nO arquivo original não é apagado do disco.",
            texto_ok="Remover", perigo=True, ao_confirmar=confirmar)

    # =====================================================================
    # SELECAO MULTIPLA
    # =====================================================================
    def _ligar_selecao(self, id_livro, widgets):
        # Tk escolhe o binding mais especifico: com Ctrl ou Shift apertado o
        # <Button-1> comum (abrir o livro) nao dispara.
        for widget in widgets:
            widget.bind("<Control-Button-1>",
                        lambda e, i=id_livro: self.clique_selecao(i, "ctrl"))
            widget.bind("<Shift-Button-1>",
                        lambda e, i=id_livro: self.clique_selecao(i, "shift"))

    def _clique_livro(self, livro):
        """Clique simples: abre o livro -- ou, com selecao ativa, marca/desmarca.

        Em modo de selecao abrir o livro no meio do caminho jogaria fora o
        que ja foi escolhido; marcar e o que a pessoa espera.
        """
        if self.selecionados:
            self.clique_selecao(livro["id_livro"], "ctrl")
        else:
            self.abrir_livro(livro)

    def clique_selecao(self, id_livro, modo="ctrl"):
        """modo 'ctrl' alterna um livro; 'shift' seleciona o intervalo desde a ancora."""
        if modo == "shift" and self._ancora in self._ordem_visivel \
                and id_livro in self._ordem_visivel:
            a = self._ordem_visivel.index(self._ancora)
            b = self._ordem_visivel.index(id_livro)
            inicio, fim = min(a, b), max(a, b)
            mudados = set(self._ordem_visivel[inicio:fim + 1])
            self.selecionados |= mudados
        else:
            mudados = {id_livro}
            if id_livro in self.selecionados:
                self.selecionados.discard(id_livro)
            else:
                self.selecionados.add(id_livro)
            self._ancora = id_livro
        # Repinta so o que mudou: redesenhar a estante inteira a cada clique
        # recriaria todas as capas.
        for chave in mudados:
            self._pintar_selecao(chave)
        self._atualizar_barra_selecao()
        return "break"

    def limpar_selecao(self):
        antigos = set(self.selecionados)
        self.selecionados.clear()
        self._ancora = None
        for chave in antigos:
            self._pintar_selecao(chave)
        self._atualizar_barra_selecao()

    def _pintar_selecao(self, id_livro):
        widget = self._visuais.get(id_livro)
        if widget is None:
            return
        try:
            if not widget.winfo_exists():
                return
            marcado = id_livro in self.selecionados
            if getattr(widget, "_modo_estante", "") == "grade":
                widget.configure(border_width=2 if marcado else 1,
                                 border_color=T.destaque if marcado else T.superficie)
            else:
                widget.configure(border_width=2 if marcado else 0,
                                 border_color=T.destaque if marcado else T.superficie)
        except Exception:
            pass

    def _atualizar_barra_selecao(self):
        barra = getattr(self, "barra_selecao", None)
        if barra is None:
            return
        quantos = len(self.selecionados)
        if not quantos:
            barra.grid_remove()
            return
        self.lbl_selecao.configure(
            text="1 selecionado" if quantos == 1 else f"{quantos} selecionados")
        # Em meia tela os rotulos inteiros empurrariam os botoes para fora.
        curtos = {"mover": "Mover", "lido": "Lido", "remover": "Remover", "cancelar": "✕"}
        for chave, botao in self.btns_selecao.items():
            if self._compacto:
                botao.configure(text=curtos[chave], width=40 if chave == "cancelar" else 70)
            else:
                botao.configure(text=botao._texto_cheio, width=botao._largura_cheia)
        barra.grid()

    def _livros_selecionados(self):
        return [l for l in self.livros if l["id_livro"] in self.selecionados]

    def _mover_selecionados(self):
        self._mover_livros(self._livros_selecionados(), ao_concluir=self.limpar_selecao)

    def _remover_selecionados(self):
        self._remover_livros(self._livros_selecionados(), ao_concluir=self.limpar_selecao)

    def _marcar_selecionados_lidos(self):
        livros = self._livros_selecionados()
        if not livros:
            return
        ids = [l["id_livro"] for l in livros]
        # Fotografia ANTES: marcar como lido leva a posicao de leitura para a
        # ultima pagina, e um clique errado apagava onde cada livro estava.
        antes = self.banco.posicoes_de_leitura(ids)
        marcados = self.banco.marcar_como_lido(ids)
        sem_paginas = len(livros) - marcados
        self.limpar_selecao()
        self.recarregar()
        mensagem = (plural(marcados, "livro marcado como lido.",
                           "livros marcados como lidos.") if marcados
                    else "Nenhum livro marcado.")
        if sem_paginas:
            mensagem += f"  ·  {sem_paginas} sem contagem de páginas"

        def desfazer():
            self.banco.restaurar_posicoes(antes)
            self.recarregar()
            C.Toast.mostrar(self, "Posições de leitura restauradas.", "ok", 1600)

        C.Toast.mostrar(self, mensagem, "ok" if marcados else "info", 1800,
                        acao=("Desfazer", desfazer) if marcados else None)

    def _ao_esc_selecao(self, evento=None):
        if not self.selecionados or getattr(self.controlador, "tela_ativa", None) != "estante":
            return
        # Esc dentro de um modal (escolher pasta, confirmar) fecha o modal;
        # nao pode desfazer a selecao que ele esta usando.
        try:
            if evento is not None and evento.widget.winfo_toplevel() is not self.winfo_toplevel():
                return
        except Exception:
            pass
        self.limpar_selecao()

    # =====================================================================
    # ARRASTAR E SOLTAR
    # =====================================================================
    def _ligar_arrastar_soltar(self):
        """Aceita PDFs/EPUBs arrastados do Explorer sobre a estante.

        Depende do tkdnd (pacote tkinterdnd2) carregado pela janela principal;
        sem ele a estante funciona igual, so sem arrastar.
        """
        if not getattr(self.controlador, "dnd_disponivel", False):
            return
        try:
            from tkinterdnd2 import COPY, DND_FILES
            self._acao_dnd = COPY
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<DropEnter>>", self._ao_arrastar_entrar)
            self.dnd_bind("<<DropPosition>>", lambda e: self._acao_dnd)
            self.dnd_bind("<<DropLeave>>", self._ao_arrastar_sair)
            self.dnd_bind("<<Drop>>", self._ao_soltar)
        except Exception as erro:
            print(f"[Estante] Arrastar e soltar indisponivel: {erro}")

    def _ao_arrastar_entrar(self, _=None):
        self._mostrar_sobreposicao()
        return self._acao_dnd

    def _ao_arrastar_sair(self, _=None):
        self._esconder_sobreposicao()

    def _ao_soltar(self, evento):
        self._esconder_sobreposicao()
        try:
            caminhos = list(self.tk.splitlist(evento.data))
        except Exception:
            caminhos = []
        # Fora do evento: o Explorer fica esperando o drop terminar, e o
        # pedido de senha de um PDF protegido o deixaria congelado.
        self.after(20, lambda: self._importar_soltos(caminhos))
        return self._acao_dnd

    def _importar_soltos(self, caminhos):
        # Percorrer a pasta solta (os.walk) fora da thread da janela: numa
        # pasta grande ou de rede a estante ficava congelada ate o fim.
        def percorrer():
            try:
                arquivos = self._expandir_soltos(caminhos)
                veio_pasta = any(os.path.isdir(c) for c in caminhos)
            except Exception:
                arquivos, veio_pasta = [c for c in caminhos if eh_livro(c)], False
            C.na_ui(lambda: self._soltos_percorridos(arquivos, veio_pasta), self)

        if any(not eh_livro(c) for c in caminhos):
            try:
                self.configure(cursor="watch")
            except Exception:
                pass
            threading.Thread(target=percorrer, name="estante-soltos", daemon=True).start()
        else:
            self._soltos_percorridos(list(caminhos), False)

    def _soltos_percorridos(self, arquivos, veio_pasta):
        try:
            self.configure(cursor="")
        except Exception:
            pass
        if veio_pasta and len(arquivos) > LIMITE_SEM_CONFIRMAR:
            # Soltar a pasta errada (Documentos inteiros) importava centenas
            # de livros de uma vez, sem chance de voltar atras.
            Modais.confirmar(
                self, "Adicionar muitos livros?",
                f"A pasta solta tem {len(arquivos)} livros (PDF/EPUB), contando as "
                "subpastas. Adicionar todos à estante?",
                texto_ok=f"Adicionar {len(arquivos)}",
                ao_confirmar=lambda: self.importar_arquivos(arquivos))
            return
        self.importar_arquivos(arquivos)

    @staticmethod
    def _expandir_soltos(caminhos):
        """Arquivos soltos + livros dentro de pastas soltas (recursivo)."""
        saida = []
        for caminho in caminhos:
            if os.path.isdir(caminho):
                for raiz, _, arquivos in os.walk(caminho):
                    saida.extend(os.path.join(raiz, nome) for nome in sorted(arquivos)
                                 if eh_livro(nome))
            else:
                saida.append(caminho)
        return saida

    def _mostrar_sobreposicao(self):
        """Destaque de "pode soltar": borda na area dos livros + aviso no rodape.

        Nada de widget novo por cima: no Windows cada widget Tk e uma janela
        propria, e criar uma sob o cursor no meio do arrasto pode fazer o OLE
        trocar de alvo (sai/entra em laco, piscando).
        """
        if self._sobreposicao is not None:
            return
        destino = self._nome_da_pasta(self.pasta_atual) if isinstance(self.pasta_atual, int) \
            else ""
        self._sobreposicao = self.rodape.cget("text")
        try:
            self.conteudo.configure(border_width=2, border_color=T.destaque)
        except Exception:
            pass
        self.rodape.configure(text=f"Solte para adicionar em “{destino}”" if destino
                              else "Solte para adicionar à estante (PDF ou EPUB)")

    def _esconder_sobreposicao(self):
        if self._sobreposicao is None:
            return
        try:
            self.conteudo.configure(border_width=0)
        except Exception:
            pass
        self.rodape.configure(text=self._sobreposicao)
        self._sobreposicao = None

    def refletir_celular(self, internet):
        """Chamado por ui/celular.py quando o acesso pela internet liga ou
        desliga: o icone de celular fica aceso enquanto estiver ligado."""
        C.marcar_ativo(self.btn_celular, bool(internet))

    def _abrir_ler_no_celular(self):
        # Import tardio: o servidor e o leitor web so entram na memoria de
        # quem usa o recurso.
        try:
            from ui.celular import abrir_ler_no_celular
            abrir_ler_no_celular(self)
        except Exception as erro:
            C.Toast.mostrar(self, f"Não foi possível abrir: {C.mensagem_erro(erro)}", "erro")

    def _abrir_configuracoes(self):
        Modais.abrir_configuracoes(self, self.cfg, ao_mudar_tema=self.controlador.aplicar_tema)

    # =====================================================================
    # EVENTOS
    # =====================================================================
    def _ao_filtrar(self, _=None):
        # Espera a pessoa parar de digitar: cada tecla (ate Shift e as setas)
        # destruia e recriava todos os cartoes -- com 200 livros, segundos
        # de janela parada por letra.
        self._cancelar_filtro_agendado()
        self._agendado_filtro = self.after(250, self._aplicar_filtro)

    def _cancelar_filtro_agendado(self):
        if self._agendado_filtro:
            try:
                self.after_cancel(self._agendado_filtro)
            except Exception:
                pass
            self._agendado_filtro = None

    def _aplicar_filtro(self):
        self._agendado_filtro = None
        texto = self.entry_filtro.get()
        if texto == self.filtro:
            return                         # seta, Shift, Ctrl: nada mudou
        anterior = bool(self.filtro.strip())
        self.filtro = texto
        # Entrar ou sair do modo de busca muda o conjunto carregado do banco.
        if bool(self.filtro.strip()) != anterior:
            self.recarregar()
        else:
            self._desenhar_trilha()
            self._desenhar()

    def _abrir_primeiro(self, _=None):
        """Enter no filtro: aplica ja e abre o primeiro resultado."""
        self._cancelar_filtro_agendado()
        self._aplicar_filtro()
        itens = self._livros_visiveis()
        if itens and self.filtro.strip():
            self.abrir_livro(itens[0])
        return "break"

    def _esc_no_filtro(self, _=None):
        if self.entry_filtro.get():
            self._limpar_filtro()
            return "break"
        return None

    def _limpar_filtro(self):
        self._cancelar_filtro_agendado()
        self.entry_filtro.delete(0, "end")
        self.filtro = ""
        self.recarregar()

    # =====================================================================
    # ATALHOS (so com a estante na tela)
    # =====================================================================
    def ativar_atalhos(self):
        """Liga os atalhos da biblioteca na janela. O main desliga ao abrir
        um livro -- o leitor tem os seus, e os dois nao podem se misturar."""
        self.desativar_atalhos()
        raiz = self.winfo_toplevel()
        self._ligacoes = {
            "<Control-o>": lambda e: self._fora_de_campo(e, self.adicionar_livros),
            "<Control-f>": lambda e: self._focar_filtro(),
            "<Control-a>": lambda e: self._fora_de_campo(e, self.selecionar_todos),
            "<Delete>": lambda e: self._fora_de_campo(e, self._remover_selecionados),
            "<F1>": lambda e: self.abrir_atalhos(),
        }
        self._ligacoes = C.com_caps_lock(self._ligacoes)
        for sequencia, funcao in self._ligacoes.items():
            raiz.bind(sequencia, funcao)

    def desativar_atalhos(self):
        raiz = self.winfo_toplevel()
        for sequencia in self._ligacoes:
            try:
                raiz.unbind(sequencia)
            except Exception:
                pass
        self._ligacoes = {}

    def _modal_aberto(self, evento):
        try:
            return evento.widget.winfo_toplevel() is not self.winfo_toplevel()
        except Exception:
            return False

    def _fora_de_campo(self, evento, acao):
        """Atalho que nao vale dentro de um campo de texto (la, Ctrl+A e
        Delete sao do campo) nem com um modal na frente."""
        if self._modal_aberto(evento) or isinstance(evento.widget, tk.Entry):
            return None
        if getattr(self.controlador, "tela_ativa", "estante") != "estante":
            return None
        acao()
        return "break"

    def _focar_filtro(self):
        if getattr(self.controlador, "tela_ativa", "estante") != "estante":
            return None
        self.entry_filtro.focus_set()
        try:
            self.entry_filtro.select_range(0, "end")
        except Exception:
            pass
        return "break"

    def selecionar_todos(self):
        if not self._ordem_visivel:
            return
        self.selecionados = set(self._ordem_visivel)
        for chave in self._ordem_visivel:
            self._pintar_selecao(chave)
        self._atualizar_barra_selecao()

    def abrir_atalhos(self):
        Modais.abrir_configuracoes(self, self.cfg, ao_mudar_tema=self.controlador.aplicar_tema,
                                   aba="Atalhos")
        return "break"

    # =====================================================================
    # MENU COMPACTO (sem a arvore)
    # =====================================================================
    def _menu_compacto(self):
        """Pastas e ordenacao quando a arvore nao esta a vista."""
        menu = tk.Menu(self, tearoff=0, background=T.superficie, foreground=T.texto,
                       activebackground=T.superficie_alt, activeforeground=T.texto,
                       font=(FONTE_UI, 10))
        aberta = self.pastas.obter(self.pasta_atual) if isinstance(self.pasta_atual, int) \
            else None
        if aberta:
            menu.add_command(label="Nova subpasta aqui",
                             command=lambda: self._nova_pasta(aberta["id_pasta"]))
        menu.add_command(label="Nova pasta na raiz", command=lambda: self._nova_pasta(None))
        if aberta:
            menu.add_separator()
            menu.add_command(label=f"Renomear “{self._encurtar(aberta['nome'], 28)}”",
                             command=lambda: self._renomear_pasta(aberta))
            menu.add_command(label="Mover esta pasta…", command=lambda: self._mover_pasta(aberta))
            menu.add_command(label="Excluir esta pasta…",
                             command=lambda: self._excluir_pasta(aberta))
        menu.add_separator()
        ordem_atual = self.cfg.obter("ordenacao_estante", "Recentes")
        submenu = tk.Menu(menu, tearoff=0, background=T.superficie, foreground=T.texto,
                          activebackground=T.superficie_alt, activeforeground=T.texto,
                          font=(FONTE_UI, 10))
        for ordem in ORDENACOES:
            submenu.add_command(label=("✓  " if ordem == ordem_atual else "     ") + ordem,
                                command=lambda o=ordem: self._escolher_ordem(o))
        menu.add_cascade(label="Ordenar por", menu=submenu)
        try:
            x = self.btn_opcoes_pasta.winfo_rootx()
            y = self.btn_opcoes_pasta.winfo_rooty() + self.btn_opcoes_pasta.winfo_height()
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _escolher_ordem(self, ordem):
        self.seletor_ordem.set(ordem)
        self._ao_ordenar(ordem)

    def _ao_ordenar(self, valor):
        self.cfg.definir("ordenacao_estante", valor)
        self._desenhar()

    def _ao_redimensionar(self, evento=None):
        # `CTkFrame.bind` liga o evento ao canvas interno, nunca a este frame.
        if self._agendado_layout:
            try:
                self.after_cancel(self._agendado_layout)
            except Exception:
                pass
        self._agendado_layout = self.after(160, self._talvez_redesenhar)

    def _talvez_redesenhar(self):
        self._agendado_layout = None
        mudou_modo = self._ajustar_compacto()
        if mudou_modo or self._colunas() != self._colunas_anteriores:
            self._desenhar()

    def _ajustar_compacto(self):
        """Em meia tela o cabecalho perde o supérfluo e a arvore vira seletor."""
        # Em unidades do CustomTkinter, nao em pixels de tela: os widgets
        # crescem com a escala, e a 150% uma meia tela de 1920 px (640
        # logicos) mantinha a arvore de 214 e espremia o resto.
        largura = self.winfo_width() / (C.escala_de(self) or 1.0)
        compacto = largura < LIMIAR_COMPACTO
        if compacto == self._compacto:
            return False
        self._compacto = compacto

        if compacto:
            self.lbl_marca.pack_forget()
            self.seletor_ordem.grid_remove()
            self.btn_adicionar.configure(text="＋", width=40)
            self.entry_filtro.configure(placeholder_text="Filtrar…")
            # A trilha sairia por baixo do seletor; o proprio seletor ja diz
            # em que pasta voce esta.
            self.faixa_trilha.grid_remove()
            self._atualizar_seletor_compacto()
            self.seletor_pasta.grid()
        else:
            self.lbl_marca.pack(side="left")
            self.seletor_ordem.grid()
            self.btn_adicionar.configure(text="＋  Adicionar livro", width=150)
            self.entry_filtro.configure(placeholder_text="Filtrar por título ou autor…")
            self.faixa_trilha.grid()
        # Quem decide entre arvore, botao de reabrir e nada e um lugar so --
        # senao o modo compacto e o recolhimento manual se desfariam um ao
        # outro conforme a ordem em que acontecessem.
        self._aplicar_barra_pastas()
        self._atualizar_barra_selecao()
        return True

    def aplicar_tema(self):
        # Escondida (o tema foi trocado no leitor), redesenhar agora e
        # trabalho jogado fora: construir_interface recarrega ao voltar.
        if self.winfo_ismapped():
            self.recarregar()
