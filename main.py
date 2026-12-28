# main.py
"""Lumina — PDF refluido para leitura em tela dividida.

O foco do aplicativo e ocupar meia tela ao lado de outra janela de trabalho.
Por isso a janela sabe se encaixar sozinha, ficar sempre visivel e virar uma
coluna estreita, tudo por teclado.
"""
import os
import sys

# Processo auxiliar: paginar um EPUB e sair, sem janela (ver
# services/pdf_service.py, preparar_epub). Fica antes de tudo para nao
# carregar a interface a toa.
if __name__ == "__main__" and len(sys.argv) >= 4 and sys.argv[1] == "--paginar-epub":
    try:
        import pyi_splash
        pyi_splash.close()
    except Exception:
        pass
    from services.pdf_service import converter_epub
    converter_epub(sys.argv[2], sys.argv[3])
    from services.preparo import analisar
    analisar([sys.argv[3]])
    sys.exit(0)

# Processo auxiliar: analisar os livros da estante com o computador livre
# (ver services/preparo.py).
if __name__ == "__main__" and len(sys.argv) >= 2 and sys.argv[1] == "--analisar-livros":
    try:
        import pyi_splash
        pyi_splash.close()
    except Exception:
        pass
    from services.preparo import analisar_estante
    analisar_estante()
    sys.exit(0)

# Processo auxiliar: reconhecer (OCR) um livro escaneado inteiro para o cache
# em disco, em prioridade baixa (ver services/ocr.py, reconhecer_livro).
if __name__ == "__main__" and len(sys.argv) >= 3 and sys.argv[1] == "--ocr-livro":
    try:
        import pyi_splash
        pyi_splash.close()
    except Exception:
        pass
    from services.ocr import reconhecer_livro
    reconhecer_livro(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
    sys.exit(0)

# Revezamento do Python entre as tarefas: 1 ms em vez de 5 ms. A janela fala
# com o Tk a cada desenho e, com uma tarefa de fundo ocupada (indice, sumario,
# figuras), cada volta esperava ate 5 ms -- um redesenho virava segundos de
# tela parada num livro grande. Medido: 8 s -> 1,6 s no pior momento.
sys.setswitchinterval(0.001)

import tkinter as tk  # noqa: E402

import customtkinter as ctk

import ui.componentes as C
from configuracoes import (ALTURA_MINIMA, APP_NOME, APP_VERSAO, LARGURA_MINIMA,
                           TEMA_PERSONALIZADO, T, montar_tema)
from core.branding import (COR_BORDA_ARTE, COR_FUNDO_ARTE, COR_TEXTO_ARTE, carregar_arte,
                           carregar_logo, garantir_icone)
from database.biblioteca import BancoBiblioteca
from database.config import BancoConfig
from database.pastas import BancoPastas
from database.sqlite_db import fechar_conexao, inicializar_banco
from services.pdf_service import PDFService, eh_livro
from ui.estante import TelaEstante
from ui.leitor import TelaLeitor

# Largura do "modo coluna", em pixels fisicos de tela.
LARGURA_COLUNA_DOCK = 500

# Arrastar PDFs do Explorer para a estante (tkinterdnd2). Opcional: se o
# pacote ou a DLL do tkdnd faltarem, o app abre normalmente, sem arrastar.
try:
    from tkinterdnd2 import TkinterDnD as _TkinterDnD
    _MixinDnD = _TkinterDnD.DnDWrapper
except Exception:
    _TkinterDnD = None

    class _MixinDnD:
        pass


def _fechar_splash_do_executavel():
    """Fecha a tela de abertura do bootloader do PyInstaller.

    Ela cobre o app ate ser fechada explicitamente; fora do .exe o modulo
    simplesmente nao existe.
    """
    try:
        import pyi_splash
        pyi_splash.close()
    except Exception:
        pass


class App(ctk.CTk, _MixinDnD):

    def __init__(self):
        super().__init__()
        self.withdraw()                     # so aparece depois de tudo pronto
        self.dnd_disponivel = False
        if _TkinterDnD is not None:
            try:
                _TkinterDnD._require(self)
                self.dnd_disponivel = True
            except Exception as erro:
                print(f"[App] Arrastar e soltar indisponivel: {erro}")

        # Fila para as threads de trabalho falarem com a interface sem chamar
        # o Tk de fora da thread dele (ver ui/componentes.py, na_ui).
        C.iniciar_fila_ui(self)

        # Backup agendado em Configuracoes > Sobre: a troca do banco so pode
        # acontecer aqui, antes da primeira conexao.
        restauracao = None
        try:
            from services import backup
            restauracao = backup.aplicar_restauracao_pendente()
        except Exception as erro:
            restauracao = ("erro", str(erro))
        self._restauracao = restauracao

        try:
            inicializar_banco()
        except Exception as erro:
            self._banco_inacessivel(erro)
        self.banco_config = BancoConfig()

        self._definir_tema_ativo()
        ctk.set_appearance_mode(T.modo)

        splash = Splash(self)

        self.title(f"{APP_NOME} {APP_VERSAO}")
        self.minsize(LARGURA_MINIMA, ALTURA_MINIMA)
        self.configure(fg_color=T.fundo)
        self._aplicar_icone()

        self.banco = BancoBiblioteca()
        self.pastas = BancoPastas()
        self.pdf_service = PDFService()

        self._deco = None
        self._sempre_no_topo = self.banco_config.obter_bool("sempre_no_topo", False)

        self.container = ctk.CTkFrame(self, fg_color=T.fundo, corner_radius=0)
        C.registrar_estilo(self.container, fg_color="fundo")
        self.container.pack(fill="both", expand=True)

        splash.avancar("Lendo a biblioteca…")
        self._completar_metadados(splash)

        splash.avancar("Montando a biblioteca…")
        self.telas = {
            "estante": TelaEstante(self.container, self, self.banco,
                                   self.pdf_service, self.banco_config,
                                   self.pastas),
            "leitor": TelaLeitor(self.container, self, self.banco,
                                 self.pdf_service, self.banco_config),
        }
        self.tela_ativa = None

        splash.avancar("Quase lá…")
        self._ligar_atalhos_globais()
        self.protocol("WM_DELETE_WINDOW", self._ao_fechar)
        self.mostrar_tela("estante")

        if self._sempre_no_topo:
            self.attributes("-topmost", True)
        self._aplicar_opacidade(self.banco_config.obter_float("opacidade", 1.0))

        # O CustomTkinter faz seu proprio withdraw/deiconify para pintar a barra
        # de titulo escura. Uma janela em estado `withdrawn` ignora pedidos de
        # redimensionamento, entao a geometria so pode ser aplicada depois que
        # essas chamadas pendentes terminarem -- caso contrario o encaixe em
        # tela dividida simplesmente nao acontece.
        self.after(30, lambda: self._exibir(splash))

    def _exibir(self, splash):
        _fechar_splash_do_executavel()
        self.deiconify()
        self.update_idletasks()
        self._restaurar_janela()
        self.lift()
        self.focus_force()
        splash.fechar()
        if self.banco_config.obter_bool("primeira_execucao", True):
            self.after(700, self._boas_vindas)
        if self._restauracao is not None:
            self.after(900, self._avisar_restauracao)
        # A lista de vozes vem de um PowerShell (ate segundos). Aquecida aqui,
        # em segundo plano, abrir Configuracoes nao congela a janela.
        try:
            from services import voz
            self.after(1500, voz.preaquecer_vozes)
        except Exception:
            pass
        # "Abrir com > Lumina" ou arrastar um PDF sobre o .exe.
        pdfs = [a for a in sys.argv[1:] if eh_livro(a)]
        if pdfs:
            self.after(200, lambda: self.abrir_arquivos(pdfs))
        # Daqui em diante, uma segunda copia do programa entrega os arquivos
        # a esta janela e sai (ver core/instancia.py).
        try:
            from core import instancia
            instancia.escutar(lambda arquivos: C.na_ui(
                lambda: self._chamado_por_outra_copia(arquivos), self))
        except Exception as erro:
            print(f"[App] Instancia unica indisponivel: {erro}")
        # Leitor de celular deixado ligado da ultima vez: sobe junto, para o
        # atalho da tela inicial do telefone funcionar sem abrir janela
        # nenhuma aqui. So importa o modulo se for o caso (custa na abertura).
        if self.banco_config.obter_bool("celular_ligado", False):
            self.after(1200, self._religar_celular)
        # Atualizacao: alguns segundos depois de abrir, para a consulta de
        # rede nao competir com o carregamento do livro. (Da 2.6 a 2.10 esta
        # linha ficou por engano dentro de _religar_celular: sem o leitor de
        # celular ligado, o Lumina nunca procurava versao nova sozinho.)
        self.after(5000, self._verificar_atualizacao)
        self.after(15000, self._preparar_livros)

    def _preparar_livros(self):
        """Deixa a estante pronta para abrir rapido, em segundo plano."""
        from services import preparo
        preparo.preparar_estante([l.get("caminho_pdf") or ""
                                  for l in self.banco.obter_estante()])

    def _religar_celular(self):
        try:
            from ui import celular
            celular.ligar_se_estava_ligado()
            if celular.internet_ficou_para_tras():
                celular.faixa_da_internet(self)
        except Exception as erro:
            print(f"[App] Leitor de celular nao religou: {erro}")

    # A verificacao rodava so na abertura: quem deixa o Lumina aberto por dias
    # (ele vive ao lado de outras janelas) ficava semanas sem ver versao nova.
    # Agora ela e reagendada de hora em hora; `deve_verificar` continua
    # deixando passar no maximo uma consulta de rede por dia.
    _REVER_ATUALIZACAO_MS = 60 * 60 * 1000

    def _verificar_atualizacao(self):
        try:
            from services import atualizacao
            from ui.modais import Modais

            def mostrar(novidade):
                # Uma faixa so: a de ontem, ainda aberta, da lugar a de hoje.
                anterior = getattr(self, "_faixa_atualizacao", None)
                if C._existe(anterior):
                    anterior.destroy()
                self._faixa_atualizacao = Modais.faixa_atualizacao(self, novidade)

            def encontrou(novidade):
                # Chega na thread de rede: a faixa e montada na thread do Tk.
                C.na_ui(lambda: mostrar(novidade), self)

            atualizacao.verificacao_automatica(self.banco_config, encontrou)
        except Exception as erro:
            print(f"[App] Verificacao de atualizacao falhou: {erro}")
        try:
            self.after(self._REVER_ATUALIZACAO_MS, self._verificar_atualizacao)
        except Exception:
            pass

    def _chamado_por_outra_copia(self, arquivos):
        """Outra copia foi aberta: esta vem para a frente e abre o que veio."""
        try:
            if self.state() == "iconic":
                self.deiconify()
            self.lift()
            self.focus_force()
            # O Windows nao deixa uma janela roubar o foco: piscar "no topo"
            # e o jeito aceito de traze-la para a frente das outras.
            if not self._sempre_no_topo:
                self.attributes("-topmost", True)
                self.after(120, lambda: self.attributes("-topmost", False))
        except Exception:
            pass
        livros = [a for a in arquivos if eh_livro(a)]
        if livros:
            self.abrir_arquivos(livros)

    def abrir_arquivos(self, caminhos):
        """Varios de uma vez ("Abrir com" numa selecao): todos entram na
        estante e o primeiro abre. Antes so o primeiro era considerado."""
        caminhos = list(caminhos)
        if not caminhos:
            return
        for extra in caminhos[1:]:
            self._registrar_arquivo(extra, avisar=False)
        self.abrir_arquivo(caminhos[0])

    def abrir_arquivo(self, caminho):
        """Adiciona o PDF a estante (se ainda nao estiver) e abre na leitura."""
        id_livro = self._registrar_arquivo(caminho)
        if id_livro:
            self.mostrar_tela("leitor", id_livro)

    def _registrar_arquivo(self, caminho, avisar=True):
        """Garante o livro na estante. Devolve o id (ou None se nao deu)."""
        caminho = os.path.abspath(caminho)
        if not os.path.exists(caminho):
            if avisar:
                C.Toast.mostrar(self, "Arquivo não encontrado.", "erro")
            return None
        try:
            id_livro = self.pdf_service.gerar_id_unico(caminho)
            # PDF protegido: pede a senha (e a lembra, cifrada) em vez de recusar.
            if not self.telas["estante"].desbloquear(caminho):
                return None
            if self.banco.existe(id_livro):
                # So reaponta se o arquivo conhecido sumiu: abrir uma copia
                # pelo "Abrir com" nao tira a estante do original.
                atual = (self.banco.obter_livro(id_livro) or {}).get("caminho_pdf") or ""
                if not os.path.exists(atual):
                    self.banco.definir_caminho(id_livro, caminho)
            else:
                meta = self.pdf_service.extrair_metadados(caminho)
                capa = self.pdf_service.extrair_capa(caminho, id_livro)
                self.banco.adicionar_livro(id_livro, caminho, capa, meta["titulo"],
                                           meta["autor"], meta["total_paginas"])
        except Exception as erro:
            if avisar:
                C.Toast.mostrar(self, f"Não foi possível abrir: {C.mensagem_erro(erro)}", "erro")
            return None
        return id_livro

    def _completar_metadados(self, splash):
        """Preenche titulo, autor e capa de livros vindos da versao antiga.

        A base v1 guardava so o caminho do arquivo, entao esses livros
        apareceriam sem nome nenhum na estante nova.
        """
        # Sem titulo, sem capa valida ou sem contagem de paginas: livros
        # vindos da v1 tem titulo (o nome do arquivo) mas nada mais.
        pendentes = [l for l in self.banco.obter_estante()
                     if os.path.exists(l.get("caminho_pdf") or "")
                     and (not (l.get("titulo") or "").strip()
                          or not (l.get("total_paginas") or 0)
                          or not os.path.exists(l.get("caminho_capa") or ""))]
        for indice, livro in enumerate(pendentes, 1):
            splash.avancar(f"Lendo metadados… ({indice}/{len(pendentes)})")
            try:
                meta = self.pdf_service.extrair_metadados(livro["caminho_pdf"])
                capa = livro.get("caminho_capa")
                if not capa or not os.path.exists(capa):
                    capa = self.pdf_service.extrair_capa(livro["caminho_pdf"],
                                                         livro["id_livro"])
                # Titulo/autor ja escolhidos (ou renomeados a mao) sao mantidos.
                # A contagem tambem: quando a extracao falha (senha de outra
                # conta, arquivo preso pelo OneDrive) ela volta 0, e gravar
                # esse 0 por cima do valor bom zerava o progresso do livro.
                self.banco.atualizar_metadados(
                    livro["id_livro"],
                    (livro.get("titulo") or "").strip() or meta["titulo"],
                    (livro.get("autor") or "").strip() or meta["autor"],
                    meta["total_paginas"] or livro.get("total_paginas") or 0, capa)
            except Exception as erro:
                print(f"[App] Metadados pendentes falharam: {erro}")

    # =====================================================================
    # JANELA
    # =====================================================================
    def _aplicar_icone(self):
        caminho = garantir_icone()
        if caminho and sys.platform == "win32":
            try:
                self.iconbitmap(caminho)
            except Exception:
                pass
        else:
            imagem = carregar_logo(64)
            if imagem is not None:
                try:
                    from PIL import ImageTk
                    self._icone = ImageTk.PhotoImage(imagem)
                    self.iconphoto(True, self._icone)
                except Exception:
                    pass

    # ------------------------------------------------------ escala e medidas
    # Armadilha do CustomTkinter: `geometry()` multiplica LARGURA e ALTURA pelo
    # fator de DPI, mas deixa X e Y como estao. Misturar as duas unidades fazia
    # a janela nascer maior que a tela e o encaixe cair no lugar errado -- logo,
    # todo posicionamento aqui trabalha em pixels fisicos e converte no fim.
    def _escala(self):
        try:
            from customtkinter.windows.widgets.scaling.scaling_tracker import \
                ScalingTracker
            return ScalingTracker.get_window_scaling(self) or 1.0
        except Exception:
            return 1.0

    def _decoracao(self):
        """(borda_lateral, altura_do_titulo) em pixels fisicos.

        `geometry(+x+y)` posiciona a moldura externa, mas largura/altura valem
        para a area de cliente. Sem descontar a moldura, a janela encaixada
        ultrapassa a area util e some atras da barra de tarefas.
        """
        if self._deco is not None:
            return self._deco
        padrao = (8, 31)
        try:
            self.update_idletasks()
            bruto = self.wm_geometry()
            _, _, resto = bruto.partition("+")
            x, _, y = resto.partition("+")
            dx = self.winfo_rootx() - int(x)
            dy = self.winfo_rooty() - int(y)
            self._deco = (dx, dy) if 0 <= dx <= 40 and 0 <= dy <= 110 else padrao
        except Exception:
            self._deco = padrao
        return self._deco

    def _posicionar(self, x, y, largura, altura):
        """Encaixa a MOLDURA da janela no retangulo (pixels fisicos) informado."""
        borda, titulo = self._decoracao()
        escala = self._escala() or 1.0
        cliente_l = max(240, largura - 2 * borda)
        cliente_a = max(240, altura - titulo - borda)
        self.geometry(f"{int(cliente_l / escala)}x{int(cliente_a / escala)}"
                      f"+{int(x)}+{int(y)}")

    def _area_util(self):
        """Area de trabalho em pixels fisicos, sem a barra de tarefas.

        E a area do MONITOR ONDE A JANELA ESTA -- com dois monitores, encaixar
        a esquerda no secundario nao pode jogar a janela para o principal.
        """
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

                user32 = ctypes.windll.user32
                user32.MonitorFromWindow.restype = ctypes.c_void_p
                user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, wintypes.DWORD]
                user32.GetParent.restype = ctypes.c_void_p
                hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
                monitor = user32.MonitorFromWindow(hwnd, 2)   # DEFAULTTONEAREST
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor),
                                                      ctypes.byref(info)):
                    r = info.rcWork
                    return (r.left, r.top, r.right - r.left, r.bottom - r.top)
            except Exception:
                pass
            try:
                import ctypes
                from ctypes import wintypes
                retangulo = wintypes.RECT()
                # SPI_GETWORKAREA = 0x0030
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0,
                                                              ctypes.byref(retangulo), 0):
                    return (retangulo.left, retangulo.top,
                            retangulo.right - retangulo.left,
                            retangulo.bottom - retangulo.top)
            except Exception:
                pass
        escala = self._escala() or 1.0
        return (0, 0, int(self.winfo_screenwidth() * escala),
                int(self.winfo_screenheight() * escala))

    def _restaurar_janela(self):
        salva = self.banco_config.obter("geometria", "")
        if salva and self._geometria_visivel(salva):
            self.geometry(salva)
        else:
            self._centralizar()

    def _geometria_visivel(self, geometria):
        """Descarta posicoes de um monitor que nao existe mais."""
        try:
            _, _, resto = geometria.partition("+")
            if not resto:
                return False
            x, _, y = resto.partition("+")
            x, y = int(x), int(y)
        except Exception:
            return False
        if sys.platform == "win32":
            # Vale qualquer monitor conectado, nao so o principal: quem le no
            # segundo monitor quer reabrir la.
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                user32.MonitorFromPoint.restype = ctypes.c_void_p
                user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
                # Um ponto da barra de titulo precisa estar num monitor.
                return bool(user32.MonitorFromPoint(wintypes.POINT(x + 80, y + 15), 0))
            except Exception:
                pass
        base_x, base_y, largura, altura = self._area_util()
        return (base_x - 60 <= x <= base_x + largura - 150
                and base_y - 20 <= y <= base_y + altura - 120)

    def _centralizar(self):
        """Tamanho inicial proporcional a tela, nunca maior que a area util."""
        x, y, largura, altura = self._area_util()
        alvo_l = min(1180, int(largura * 0.72))
        alvo_a = min(880, int(altura * 0.92))
        self._posicionar(x + (largura - alvo_l) // 2,
                         y + max(0, (altura - alvo_a) // 2 - 10), alvo_l, alvo_a)

    # ------------------------------------------------------- tela dividida
    def encaixar(self, lado):
        """Ocupa metade da tela — o gesto central do uso em tela dividida."""
        self.state("normal")
        x, y, largura, altura = self._area_util()
        metade = largura // 2
        self._posicionar(x if lado == "esquerda" else x + metade, y, metade, altura)
        C.Toast.mostrar(self, f"Encaixado à {lado}", "info", 1200)

    def modo_coluna(self):
        """Faixa estreita na borda direita, sempre visivel: leitura de apoio."""
        self.state("normal")
        x, y, largura, altura = self._area_util()
        # Nunca mais estreita que o minsize (que o CustomTkinter multiplica
        # pela escala): a 150%+ a janela recusava encolher e vazava da tela.
        minimo = int(LARGURA_MINIMA * self._escala()) + 2 * self._decoracao()[0]
        coluna = max(minimo, min(LARGURA_COLUNA_DOCK, largura // 3))
        self._posicionar(x + largura - coluna, y, coluna, altura)
        if not self._sempre_no_topo:
            self.alternar_sempre_no_topo()
        C.Toast.mostrar(self, "Modo coluna — Ctrl+Shift+↓ volta ao normal", "info", 2000)

    def maximizar(self):
        if sys.platform == "win32":
            self.state("zoomed")
        else:
            self._posicionar(*self._area_util())

    def restaurar(self):
        self.state("normal")
        self._centralizar()

    def alternar_sempre_no_topo(self):
        self._sempre_no_topo = not self._sempre_no_topo
        self.attributes("-topmost", self._sempre_no_topo)
        self.banco_config.definir_bool("sempre_no_topo", self._sempre_no_topo)
        return self._sempre_no_topo

    def ajustar_opacidade(self, delta):
        atual = self.banco_config.obter_float("opacidade", 1.0)
        novo = max(0.45, min(1.0, round(atual + delta, 2)))
        self._aplicar_opacidade(novo)
        self.banco_config.definir("opacidade", novo)
        C.Toast.mostrar(self, f"Opacidade: {int(novo * 100)}%", "info", 1100)

    def _aplicar_opacidade(self, valor):
        try:
            self.attributes("-alpha", max(0.45, min(1.0, float(valor))))
        except Exception:
            pass

    # =====================================================================
    # TEMA
    # =====================================================================
    def _definir_tema_ativo(self):
        """Tema nomeado ou paleta derivada das cores escolhidas pelo usuario."""
        nome = self.banco_config.obter("tema", "Escuro")
        if nome == TEMA_PERSONALIZADO:
            T.definir(nome, montar_tema(
                self.banco_config.obter("cor_papel", "#1E1E1E"),
                self.banco_config.obter("cor_texto", "#D4D4D4"),
                self.banco_config.obter("cor_destaque", "#569CD6")))
        else:
            T.definir(nome)

    def aplicar_tema(self, nome=None):
        if nome:
            self.banco_config.definir("tema", nome)
        self._definir_tema_ativo()
        ctk.set_appearance_mode(T.modo)
        self.configure(fg_color=T.fundo)
        C.repintar_tudo()
        for tela in self.telas.values():
            if hasattr(tela, "aplicar_tema"):
                try:
                    tela.aplicar_tema()
                except Exception as erro:
                    print(f"[App] Falha ao repintar tela: {erro}")

    # =====================================================================
    # NAVEGACAO ENTRE TELAS
    # =====================================================================
    def mostrar_tela(self, nome, id_livro=None):
        # Os atalhos da estante (Ctrl+O, Delete, Ctrl+A...) nao podem valer
        # dentro do leitor; ao voltar, construir_interface religa.
        estante = self.telas.get("estante")
        if nome != "estante" and estante is not None:
            estante.desativar_atalhos()

        if nome == "leitor" and id_livro:
            # Abrir um livro grande leva um instante: o cursor de espera diz
            # que o clique foi recebido (antes, a janela so parecia travada).
            try:
                self.configure(cursor="watch")
                self.update_idletasks()
            except Exception:
                pass

        for tela in self.telas.values():
            tela.pack_forget()

        self.tela_ativa = nome
        tela = self.telas[nome]
        tela.pack(fill="both", expand=True)

        if nome == "estante":
            self.title(f"{APP_NOME} {APP_VERSAO}")
            tela.construir_interface()
        elif nome == "leitor" and id_livro:
            try:
                tela.carregar_livro(id_livro)
            finally:
                try:
                    self.configure(cursor="")
                except Exception:
                    pass

    # =====================================================================
    # ATALHOS GLOBAIS
    # =====================================================================
    def _ligar_atalhos_globais(self):
        atalhos = {
            "<F11>": lambda e: self._no_leitor(lambda t: t.alternar_modo_foco()),
            "<Escape>": self._ao_escape,
            "<Control-t>": lambda e: self._alternar_topo_com_aviso(),
            # Num campo de texto, Ctrl+Shift+setas estende a selecao por
            # palavra -- nao pode arremessar a janela.
            "<Control-Shift-Left>": lambda e: None if self._em_campo(e)
            else self.encaixar("esquerda"),
            "<Control-Shift-Right>": lambda e: None if self._em_campo(e)
            else self.encaixar("direita"),
            "<Control-Shift-Up>": lambda e: self.maximizar(),
            "<Control-Shift-Down>": lambda e: self.restaurar(),
            "<Alt-c>": lambda e: self.modo_coluna(),
            "<Control-bracketleft>": lambda e: self.ajustar_opacidade(-0.05),
            "<Control-bracketright>": lambda e: self.ajustar_opacidade(0.05),
            "<Control-q>": lambda e: self._ao_fechar(),
        }
        for sequencia, funcao in C.com_caps_lock(atalhos).items():
            self.bind(sequencia, funcao)

    @staticmethod
    def _em_campo(evento):
        return isinstance(evento.widget, tk.Entry)

    def _no_leitor(self, acao):
        if self.tela_ativa == "leitor":
            acao(self.telas["leitor"])

    def _ao_escape(self, _=None):
        if self.tela_ativa == "leitor":
            leitor = self.telas["leitor"]
            if leitor.sair_modo_foco():
                return
            if leitor.barra_busca.winfo_ismapped():
                leitor.alternar_busca()
                return
            leitor._fechar_popover()

    def _alternar_topo_com_aviso(self):
        if self.tela_ativa == "leitor":
            self.telas["leitor"].alternar_sempre_no_topo()
        else:
            ativo = self.alternar_sempre_no_topo()
            C.Toast.mostrar(self, "Sempre visível: ligado" if ativo
                            else "Sempre visível: desligado", "ok" if ativo else "info", 1400)

    # =====================================================================
    # BOAS-VINDAS E ENCERRAMENTO
    # =====================================================================
    def _boas_vindas(self):
        from ui.modais import Modais
        self.banco_config.definir_bool("primeira_execucao", False)
        Modais.aviso(
            self.telas["estante"], f"Bem-vindo ao {APP_NOME}",
            "Adicione um PDF ou EPUB e ele vira um livro refluído: parágrafos remontados, "
            "cabeçalhos removidos e tipografia que você controla.\n\n"
            "Feito para tela dividida:\n"
            "  Ctrl+Shift+←/→   encaixa em metade da tela\n"
            "  Alt+C            vira uma coluna estreita à direita\n"
            "  Ctrl+T           mantém sobre as outras janelas\n"
            "  F11              modo foco, só o texto\n\n"
            "F1 mostra a lista completa de atalhos. O tema fica em Configurações.")

    def _banco_inacessivel(self, erro):
        """Banco corrompido ou preso por outro programa: sem isto a janela
        simplesmente nao aparecia, sem mensagem nenhuma."""
        from tkinter import messagebox

        from configuracoes import ARQUIVO_BANCO
        _fechar_splash_do_executavel()
        messagebox.showerror(
            APP_NOME,
            "Não foi possível abrir a biblioteca.\n\n"
            f"{C.mensagem_erro(erro)}\n\n"
            f"Arquivo: {ARQUIVO_BANCO}\n\n"
            "Se outro Lumina estiver aberto, feche-o e tente de novo. Se o problema "
            "continuar, renomeie esse arquivo para o Lumina começar uma biblioteca "
            "nova (seus livros não são apagados) e restaure um backup em "
            "Configurações → Sobre.")
        self.destroy()
        sys.exit(1)

    def _fechar_janelas_filhas(self):
        """Dispara o fechamento de cada janela auxiliar aberta.

        Destruir a janela principal nao chama o WM_DELETE_WINDOW das filhas:
        a anotacao em edicao (Ctrl+N) e a chave de API recem-colada, que so
        sao gravadas ao fechar o modal, sumiam sem aviso.
        """
        def percorrer(widget):
            for filho in list(widget.winfo_children()):
                percorrer(filho)
                if isinstance(filho, tk.Toplevel):
                    try:
                        comando = filho.protocol("WM_DELETE_WINDOW")
                        if comando:
                            filho.tk.call(comando)
                    except Exception as erro:
                        print(f"[App] Janela auxiliar nao fechou direito: {erro}")
        percorrer(self)

    def _avisar_restauracao(self):
        from core.texto import plural
        from ui.modais import Modais
        situacao, detalhe = self._restauracao
        self._restauracao = None
        if situacao == "ok":
            Modais.aviso(
                self.telas["estante"], "Backup restaurado",
                f"A biblioteca do backup está no lugar: {plural(detalhe.get('livros', 0), 'livro')}"
                f", {plural(detalhe.get('grifos', 0), 'grifo')} e "
                f"{plural(detalhe.get('notas', 0), 'anotação', 'anotações')}.\n\n"
                "Livro cujo arquivo não está neste computador aparece na estante com a "
                "opção de localizar o arquivo — progresso e grifos continuam com ele.\n\n"
                "A biblioteca anterior ficou guardada na pasta de dados "
                "(meu_leitor.antes-da-restauracao.db).")
        else:
            Modais.aviso(self.telas["estante"], "A restauração não foi aplicada",
                         f"{detalhe}\n\nSua biblioteca continua como estava.")

    def _ao_fechar(self, _=None):
        # Cada etapa isolada: uma falha ao salvar a geometria nao pode impedir
        # de gravar o progresso, nem deixar o servidor de IA (600 MB) vivo.
        try:
            if self.state() not in ("zoomed", "iconic"):
                self.banco_config.definir("geometria", self.geometry())
        except Exception as erro:
            print(f"[App] Erro ao salvar janela: {erro}")
        try:
            self._fechar_janelas_filhas()
        except Exception as erro:
            print(f"[App] Erro ao fechar janelas auxiliares: {erro}")
        try:
            # Reconhecimento de livro escaneado em fundo: para junto. As
            # paginas prontas ficam no disco e ele retoma na proxima abertura.
            from services import ocr
            ocr.encerrar_processos()
        except Exception:
            pass
        try:
            leitor = self.telas.get("leitor")
            if leitor is not None:
                leitor.descarregar()
        except Exception as erro:
            print(f"[App] Erro ao fechar o livro: {erro}")
        try:
            from ia import local
            local.encerrar()
        except Exception as erro:
            print(f"[App] Erro ao encerrar IA local: {erro}")
        try:
            from core import instancia
            instancia.encerrar()
        except Exception:
            pass
        try:
            # So para o servidor se o modulo chegou a ser carregado.
            celular = sys.modules.get("ui.celular")
            if celular is not None:
                celular.parar_servidor()
        except Exception as erro:
            print(f"[App] Erro ao parar o leitor de celular: {erro}")
        try:
            fechar_conexao()
        finally:
            self.destroy()


# =========================================================================
# SPLASH
# =========================================================================
class Splash:
    """Tela de abertura com a arte da marca, exibida enquanto o banco carrega."""

    def __init__(self, mestre):
        self.janela = None
        try:
            self.janela = tk.Toplevel(mestre)
            self.janela.overrideredirect(True)
            self.janela.configure(background=T.fundo)
            self.janela.attributes("-topmost", True)

            arte = carregar_arte(452)
            # Com a arte, o splash e a propria arte (fundo claro da marca,
            # em qualquer tema) com o status embaixo; sem ela, simbolo + nome.
            fundo = COR_FUNDO_ARTE if arte is not None else T.fundo
            largura = 454 if arte is not None else 340
            altura = (arte.height + 46) if arte is not None else 300
            x = (self.janela.winfo_screenwidth() - largura) // 2
            y = (self.janela.winfo_screenheight() - altura) // 2
            self.janela.geometry(f"{largura}x{altura}+{x}+{y}")
            self.janela.configure(background=fundo)

            moldura = tk.Frame(self.janela,
                               background=COR_BORDA_ARTE if arte is not None else T.borda)
            moldura.pack(fill="both", expand=True)
            interior = tk.Frame(moldura, background=fundo)
            interior.pack(fill="both", expand=True, padx=1, pady=1)

            from PIL import ImageTk
            if arte is not None:
                self._foto = ImageTk.PhotoImage(arte)
                tk.Label(interior, image=self._foto, background=fundo,
                         borderwidth=0).pack()
            else:
                imagem = carregar_logo(128)
                if imagem is not None:
                    self._foto = ImageTk.PhotoImage(imagem)
                    tk.Label(interior, image=self._foto, background=fundo).pack(pady=(46, 14))
                tk.Label(interior, text=APP_NOME, background=fundo, foreground=T.texto,
                         font=("Segoe UI", 16, "bold")).pack()
                tk.Label(interior, text=f"versão {APP_VERSAO}", background=fundo,
                         foreground=T.texto_suave, font=("Segoe UI", 9)).pack(pady=(2, 18))

            self.status = tk.Label(interior, text="Iniciando…", background=fundo,
                                   foreground=COR_TEXTO_ARTE if arte is not None
                                   else T.texto_suave, font=("Segoe UI", 9))
            self.status.pack(pady=(4 if arte is not None else 0, 10))
            self.janela.update()
        except Exception:
            self.janela = None

    def avancar(self, texto):
        if self.janela is None:
            return
        try:
            self.status.configure(text=texto)
            self.janela.update()
        except Exception:
            pass

    def fechar(self):
        if self.janela is None:
            return
        try:
            self.janela.destroy()
        except Exception:
            pass
        self.janela = None


def main():
    # Ja existe um Lumina aberto nesta biblioteca? Ele recebe os arquivos (ou
    # so vem para a frente) e esta copia termina aqui, antes de criar janela.
    try:
        from core import instancia
        if instancia.entregar_ou_assumir([a for a in sys.argv[1:] if eh_livro(a)]):
            _fechar_splash_do_executavel()
            return
    except Exception as erro:
        print(f"[App] Instancia unica indisponivel: {erro}")
    # Sem console no .exe, erro nenhum deixava rastro (ver core/registro.py).
    from core import registro
    registro.ligar()
    registro.anotar(f"--- {APP_NOME} {APP_VERSAO} aberto")
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("dark-blue")
    app = App()
    registro.ligar(app)
    app.mainloop()


if __name__ == "__main__":
    main()
