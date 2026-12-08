# ui/componentes.py
"""Widgets reutilizaveis e sistema de repintura por tema.

Cada widget criado aqui se registra com o mapa "propriedade -> token de cor".
Quando o tema muda, `repintar_tudo()` percorre o registro e reconfigura tudo --
por isso trocar de tema repinta o aplicativo inteiro sem reconstruir telas.
"""
import queue
import sys
import threading
import tkinter as tk

import customtkinter as ctk

import ui.icones as icones
from configuracoes import (ESP, FONTE_UI, RAIO, T, fundo_legivel,
                           texto_sobre)
from core.erros import mensagem_amigavel

# Reexportado para as telas: `C.mensagem_erro(erro)`. Atribuicao (e nao
# `import ... as`) para o pyflakes nao acusar import sem uso.
mensagem_erro = mensagem_amigavel

# [(widget, {propriedade: token}), ...]
_REGISTRO = []


# ------------------------------------------------------------ THREAD DO TK
# O Tk nao e seguro entre threads: `widget.after(0, ...)` chamado de uma
# thread de trabalho funciona quase sempre -- e de vez em quando derruba o
# programa com "main thread is not in main loop" ou trava a janela. O caminho
# seguro e uma fila: a thread de trabalho so enfileira, e a thread do Tk
# esvazia a fila de tempos em tempos.
_FILA_UI = queue.Queue()
_RAIZ_UI = {"raiz": None}


def iniciar_fila_ui(raiz):
    """Liga a fila de tarefas vindas de outras threads (uma vez, no App)."""
    if _RAIZ_UI["raiz"] is not None:
        return
    _RAIZ_UI["raiz"] = raiz

    def drenar():
        for _ in range(200):           # nunca prende a thread num lote infinito
            try:
                funcao = _FILA_UI.get_nowait()
            except queue.Empty:
                break
            try:
                funcao()
            except Exception as erro:
                print(f"[UI] Tarefa vinda de outra thread falhou: {erro}")
        try:
            raiz.after(40, drenar)
        except Exception:
            pass

    raiz.after(40, drenar)


def com_caps_lock(ligacoes):
    """Acrescenta as variantes que o Caps Lock exige aos atalhos Ctrl/Alt+letra.

    Com o Caps Lock ligado a tecla chega como "F", e `<Control-f>` nao casa:
    nenhum Ctrl+letra respondia. Para cada `<Control-f>` entra `<Control-F>`
    (e `<Control-Shift-l>` para cada `<Control-Shift-L>`), sem sobrepor um
    atalho que ja exista com esse nome.
    """
    import re
    completo = dict(ligacoes)
    for sequencia, funcao in ligacoes.items():
        achado = re.fullmatch(r"<((?:Control|Alt)-)(Shift-)?([A-Za-z])>", sequencia)
        if achado:
            prefixo, shift, letra = achado.groups()
            completo.setdefault(f"<{prefixo}{shift or ''}{letra.swapcase()}>", funcao)
    return completo


def na_ui(funcao, widget=None):
    """Executa `funcao` na thread do Tk, chamada de QUALQUER thread."""
    if threading.current_thread() is threading.main_thread():
        alvo = widget or _RAIZ_UI["raiz"]
        try:
            alvo.after(0, funcao)
        except Exception:
            funcao()
        return
    if _RAIZ_UI["raiz"] is not None:
        _FILA_UI.put(funcao)
        return
    # Sem a fila (scripts, testes): o melhor que da para fazer.
    try:
        widget.after(0, funcao)
    except Exception:
        pass


# ------------------------------------------------------------------ FONTES
# Uma CTkFont por (familia, tamanho, peso). Cada rotulo criava a sua: com a
# estante redesenhada a cada tecla do filtro, eram milhares de objetos Tk.
_FONTES = {}


def fonte(tamanho=12, peso="normal", familia=FONTE_UI):
    chave = (familia, int(tamanho), peso)
    existente = _FONTES.get(chave)
    if existente is None:
        existente = _FONTES[chave] = ctk.CTkFont(familia, int(tamanho), peso)
    return existente


_fonte = fonte          # dentro de botao(), "fonte" e o nome do parametro


# ---------------------------------------------------------------- MONITOR
def area_util_em(x, y):
    """(x, y, largura, altura) da area de trabalho do monitor que contem o
    ponto, em pixels fisicos -- sem a barra de tarefas. None fora do Windows.

    `winfo_screenwidth` so conhece o monitor PRINCIPAL: com a janela no
    segundo monitor, dicas e modais eram empurrados para o outro.
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        monitor = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
            r = info.rcWork
            return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


def _area_ou_tela(widget, x, y):
    area = area_util_em(x, y)
    if area is not None:
        return area
    return (0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight())


def escala_de(widget):
    """Fator de escala do CustomTkinter (pixels fisicos por unidade logica)."""
    try:
        return ctk.ScalingTracker.get_window_scaling(widget.winfo_toplevel()) or 1.0
    except Exception:
        return 1.0

# Cores do livro da marca, da esquerda para a direita: ciano e azul das
# paginas da esquerda, violeta da lombada, laranja e ambar das da direita. A
# barra de progresso as usa: e a assinatura da marca dentro da leitura.
GRADIENTE_MARCA = ("#5CCBEE", "#4C74D1", "#6A58DC", "#EE9A72", "#FBC98A")


def _hex_rgb(cor):
    cor = cor.lstrip("#")
    return tuple(int(cor[i:i + 2], 16) for i in (0, 2, 4))


def _cor_no_gradiente(fracao, paradas=GRADIENTE_MARCA):
    paradas = [_hex_rgb(c) for c in paradas]
    fracao = max(0.0, min(1.0, fracao))
    trecho = fracao * (len(paradas) - 1)
    i = min(int(trecho), len(paradas) - 2)
    t = trecho - i
    a, b = paradas[i], paradas[i + 1]
    return tuple(int(round(a[k] + (b[k] - a[k]) * t)) for k in range(3))


class BarraProgresso(tk.Canvas):
    """Barra de progresso com o gradiente da marca e pontas arredondadas.

    Mesma interface usada do CTkProgressBar (`set`, `bind`), entao entra no
    lugar dele sem mudar quem a usa. Desenhada com PIL em 3x e reduzida: o
    Tk nao suaviza bordas, e uma barra de 5 px ficava serrilhada.
    """

    def __init__(self, pai, altura=5, fundo="superficie", trilho="superficie_alt"):
        # width=1: o Canvas pede ~380 px por padrao e alargava o cartao da
        # estante; quem decide a largura e o fill/sticky de quem o posiciona.
        super().__init__(pai, height=altura, width=1, highlightthickness=0, bd=0,
                         background=_resolver(fundo))
        self._altura = altura
        self._fundo = fundo
        self._trilho = trilho
        self._fracao = 0.0
        self._foto = None
        self._largura_desenhada = None
        self.bind("<Configure>", lambda e: self._desenhar(), add="+")
        registrar_estilo(self, background=fundo)
        _BARRAS.append(self)

    def set(self, fracao):
        fracao = max(0.0, min(1.0, float(fracao or 0)))
        if abs(fracao - self._fracao) < 1e-4 and self._foto is not None:
            return
        self._fracao = fracao
        self._desenhar()

    def get(self):
        return self._fracao

    def _desenhar(self):
        try:
            from PIL import Image, ImageDraw, ImageTk
            largura = max(4, self.winfo_width())
            altura = self._altura
            f = 3
            w, h = largura * f, altura * f
            imagem = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            desenho = ImageDraw.Draw(imagem)
            desenho.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2,
                                      fill=_hex_rgb(_resolver(self._trilho)) + (255,))
            cheio = int(w * self._fracao)
            if cheio > 0:
                faixa = Image.new("RGBA", (w, h))
                linha = ImageDraw.Draw(faixa)
                for x in range(0, w, 2):
                    linha.line([(x, 0), (x, h)], fill=_cor_no_gradiente(x / max(1, w - 1)) + (255,),
                               width=2)
                mascara = Image.new("L", (w, h), 0)
                ImageDraw.Draw(mascara).rounded_rectangle(
                    [0, 0, max(h, cheio) - 1, h - 1], radius=h // 2, fill=255)
                imagem.paste(faixa, (0, 0), mascara)
            imagem = imagem.resize((largura, altura), Image.Resampling.LANCZOS)
            self._foto = ImageTk.PhotoImage(imagem)
            self.delete("all")
            self.create_image(0, 0, image=self._foto, anchor="nw")
        except Exception:
            pass

    def repintar(self):
        try:
            self.configure(background=_resolver(self._fundo))
        except Exception:
            pass
        self._desenhar()


_BARRAS = []


def registrar_estilo(widget, **mapa):
    """Associa propriedades do widget a tokens do tema."""
    _REGISTRO.append((widget, mapa))
    return widget


def _resolver(token):
    # Token calculado na hora (ex.: cor que depende de o botao estar ligado).
    if callable(token):
        return token()
    if isinstance(token, str) and token.startswith("#"):
        return token
    if isinstance(token, tuple):
        return token
    return getattr(T, token)


def repintar_tudo():
    vivos = []
    for widget, mapa in _REGISTRO:
        try:
            if not widget.winfo_exists():
                continue
        except Exception:
            continue
        vivos.append((widget, mapa))
        try:
            widget.configure(**{prop: _resolver(token) for prop, token in mapa.items()})
        except Exception:
            pass
    _REGISTRO[:] = vivos
    vivas = []
    for barra in _BARRAS:
        if _existe(barra):
            barra.repintar()
            vivas.append(barra)
    _BARRAS[:] = vivas


def limpar_registro_mortos():
    _REGISTRO[:] = [(w, m) for w, m in _REGISTRO if _existe(w)]
    # As barras mortas seguravam a PhotoImage e, pelo master, o cartao
    # destruido inteiro: a memoria crescia a cada redesenho da estante.
    _BARRAS[:] = [b for b in _BARRAS if _existe(b)]


def _existe(widget):
    try:
        return bool(widget.winfo_exists())
    except Exception:
        return False


# --------------------------------------------------------------------- TOOLTIP

class Tooltip:
    """Dica flutuante. Essencial agora que a barra vira so icones em tela estreita."""

    _ativo = None

    def __init__(self, widget, texto, atraso=420):
        self.widget = widget
        self.texto = texto
        self.atraso = atraso
        self._janela = None
        self._agendado = None
        widget.bind("<Enter>", self._agendar)
        widget.bind("<Leave>", self._cancelar)
        widget.bind("<ButtonPress>", self._cancelar)

    def definir_texto(self, texto):
        self.texto = texto

    def _agendar(self, _=None):
        self._cancelar()
        self._agendado = self.widget.after(self.atraso, self._mostrar)

    def _cancelar(self, _=None):
        if self._agendado:
            try:
                self.widget.after_cancel(self._agendado)
            except Exception:
                pass
            self._agendado = None
        self._esconder()

    def _mostrar(self):
        if self._janela or not self.texto:
            return
        try:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        except Exception:
            return

        if Tooltip._ativo is not None:
            Tooltip._ativo._esconder()
        Tooltip._ativo = self

        self._janela = tk.Toplevel(self.widget)
        self._janela.wm_overrideredirect(True)
        self._janela.attributes("-topmost", True)
        try:
            self._janela.attributes("-alpha", 0.97)
        except Exception:
            pass
        quadro = tk.Frame(self._janela, background=T.borda)
        quadro.pack()
        rotulo = tk.Label(quadro, text=self.texto, background=T.superficie_alt,
                          foreground=T.texto, font=(FONTE_UI, 9), padx=9, pady=5,
                          justify="left")
        rotulo.pack(padx=1, pady=1)
        self._janela.update_idletasks()
        largura = self._janela.winfo_width()
        altura = self._janela.winfo_height()
        # Prende a dica dentro do MONITOR onde esta o botao: junto da borda
        # direita (as setas flutuantes ficam la) ela aparecia cortada, e no
        # segundo monitor ia parar no principal.
        ax, ay, aw, ah = _area_ou_tela(self._janela, x, y)
        pos_x = max(ax + 6, min(x - largura // 2, ax + aw - largura - 6))
        pos_y = y
        if pos_y + altura > ay + ah - 6:
            # Sem espaco embaixo: a dica sobe para cima do botao.
            try:
                pos_y = self.widget.winfo_rooty() - altura - 8
            except Exception:
                pos_y = ay + ah - altura - 6
        pos_y = max(ay + 6, pos_y)
        self._janela.wm_geometry(f"+{int(pos_x)}+{int(pos_y)}")

    def _esconder(self):
        if self._janela:
            try:
                self._janela.destroy()
            except Exception:
                pass
            self._janela = None
        if Tooltip._ativo is self:
            Tooltip._ativo = None


# --------------------------------------------------------------------- BOTOES

def botao(pai, texto, comando, largura=130, altura=34, variante="primario",
          icone=None, fonte=None, ancora="center"):
    """variante: primario | secundario | fantasma | perigo"""
    # Preenchimento ajustado para o texto do botao passar de 4,5:1: o
    # violeta do Escuro com texto branco dava 3,3 e o vermelho do "perigo",
    # 3,8. O token continua o mesmo para quem o usa como cor de texto.
    estilos = {
        "primario":   (lambda: fundo_legivel(T.destaque, T.texto_destaque),
                       lambda: fundo_legivel(T.destaque_hover, T.texto_destaque),
                       "texto_destaque"),
        "secundario": ("superficie_alt", "borda", "texto"),
        "fantasma":   ("transparent", "superficie_alt", "texto"),
        # Hover proprio: antes o vermelho virava o violeta do destaque bem
        # na hora do clique -- a acao destrutiva perdia a cor de perigo.
        "perigo":     (lambda: fundo_legivel(T.perigo, "#FFFFFF"),
                       lambda: fundo_legivel(T.perigo_hover, "#FFFFFF"),
                       "#FFFFFF"),
    }
    fundo, hover, cor_texto = estilos.get(variante, estilos["primario"])
    rotulo = f"{icone}  {texto}" if icone and texto else (icone or texto)

    widget = ctk.CTkButton(
        pai, text=rotulo, command=comando, width=largura, height=altura,
        corner_radius=RAIO["sm"], anchor=ancora,
        fg_color="transparent" if fundo == "transparent" else _resolver(fundo),
        hover_color=_resolver(hover),
        text_color=_resolver(cor_texto),
        font=fonte or _fonte(12, "bold"),
    )
    mapa = {"hover_color": hover, "text_color": cor_texto}
    if fundo != "transparent":
        mapa["fg_color"] = fundo
    registrar_estilo(widget, **mapa)
    return widget


def botao_icone(pai, chave, comando, dica="", tamanho=36, ativo=False, corpo=15):
    """Botao quadrado so com icone -- base da barra compacta.

    `chave` e um nome semantico de `ui.icones` (ex.: "busca"); qualquer outro
    texto e desenhado como esta, na fonte da interface.
    """
    simbolo = icones.icone(chave)
    familia = icones.familia() if icones.eh_icone(chave) else FONTE_UI

    widget = ctk.CTkButton(
        pai, text=simbolo, command=comando, width=tamanho, height=tamanho,
        corner_radius=RAIO["sm"],
        fg_color=T.destaque if ativo else "transparent",
        hover_color=T.superficie_alt,
        text_color=T.texto_destaque if ativo else T.texto,
        font=ctk.CTkFont(familia, corpo),
    )
    widget._ativo = bool(ativo)
    # Cor do icone tambem acompanha o tema: antes so o hover era repintado e,
    # no tema claro, os icones continuavam claros sobre fundo branco.
    registrar_estilo(
        widget, hover_color="superficie_alt",
        text_color=lambda w=widget: T.texto_destaque if getattr(w, "_ativo", False) else T.texto,
        fg_color=lambda w=widget: T.destaque if getattr(w, "_ativo", False) else "transparent")
    if dica:
        widget._dica = Tooltip(widget, dica)
    return widget


def trocar_icone(widget, chave):
    """Troca o glifo de um botao de icone mantendo a fonte correta."""
    try:
        widget.configure(text=icones.icone(chave))
    except Exception:
        pass


def marcar_ativo(widget, ativo):
    """Alterna a aparencia de um botao-icone entre ligado e desligado."""
    try:
        widget._ativo = bool(ativo)
        widget.configure(
            fg_color=T.destaque if ativo else "transparent",
            text_color=T.texto_destaque if ativo else T.texto,
        )
    except Exception:
        pass


# --------------------------------------------------------------------- ROTULOS

def rotulo(pai, texto, tamanho=12, peso="normal", cor="texto", ancora="w", **kwargs):
    # Piso de 10 px: as fontes do CustomTkinter sao em PIXEL, e os rotulos
    # de 9 px (legendas, contadores) ficavam abaixo do legivel a 100%.
    widget = ctk.CTkLabel(pai, text=texto, anchor=ancora,
                          font=fonte(max(10, tamanho), peso),
                          text_color=getattr(T, cor), **kwargs)
    registrar_estilo(widget, text_color=cor)
    return widget


def quadro(pai, cor="superficie", raio=0, **kwargs):
    widget = ctk.CTkFrame(pai, fg_color="transparent" if cor == "transparent" else getattr(T, cor),
                          corner_radius=raio, **kwargs)
    if cor != "transparent":
        registrar_estilo(widget, fg_color=cor)
    return widget


def separador(pai, vertical=False):
    if vertical:
        widget = ctk.CTkFrame(pai, width=1, fg_color=T.borda, corner_radius=0)
        widget.pack(side="left", fill="y", padx=ESP["sm"], pady=ESP["sm"])
    else:
        widget = ctk.CTkFrame(pai, height=1, fg_color=T.borda, corner_radius=0)
        widget.pack(fill="x", pady=ESP["sm"])
    registrar_estilo(widget, fg_color="borda")
    return widget


def campo(pai, placeholder="", largura=200, altura=32, **kwargs):
    widget = ctk.CTkEntry(
        pai, placeholder_text=placeholder, width=largura, height=altura,
        corner_radius=RAIO["sm"], fg_color=T.superficie_alt, border_color=T.borda,
        text_color=T.texto, placeholder_text_color=T.texto_suave,
        font=ctk.CTkFont(FONTE_UI, 12), **kwargs)
    registrar_estilo(widget, fg_color="superficie_alt", border_color="borda",
                     text_color="texto", placeholder_text_color="texto_suave")
    return widget


def seletor(pai, valores, comando=None, largura=180, valor=None):
    widget = ctk.CTkOptionMenu(
        pai, values=list(valores), command=comando, width=largura, height=32,
        corner_radius=RAIO["sm"], fg_color=T.superficie_alt, button_color=T.superficie_alt,
        button_hover_color=T.borda, text_color=T.texto, dropdown_fg_color=T.superficie,
        dropdown_text_color=T.texto, dropdown_hover_color=T.superficie_alt,
        font=ctk.CTkFont(FONTE_UI, 12), dropdown_font=ctk.CTkFont(FONTE_UI, 12))
    if valor:
        widget.set(valor)
    registrar_estilo(widget, fg_color="superficie_alt", button_color="superficie_alt",
                     button_hover_color="borda", text_color="texto",
                     dropdown_fg_color="superficie", dropdown_text_color="texto",
                     dropdown_hover_color="superficie_alt")
    return widget


def rolavel(pai, cor="superficie", **kwargs):
    widget = ctk.CTkScrollableFrame(
        pai, fg_color=getattr(T, cor), corner_radius=0,
        scrollbar_button_color=T.borda, scrollbar_button_hover_color=T.texto_suave,
        **kwargs)
    registrar_estilo(widget, fg_color=cor, scrollbar_button_color="borda",
                     scrollbar_button_hover_color="texto_suave")
    return widget


# ----------------------------------------------------------------------- TOAST

class Toast:
    """Confirmacao discreta no rodape. Substitui o silencio total da v1:
    grifar, salvar nota ou copiar nao davam nenhum retorno visual."""

    _atual = None

    @staticmethod
    def cores(tipo):
        """(fundo, texto) do aviso. Texto preto ou branco conforme o fundo:
        branco sobre o verde do Alto Contraste dava 1,3:1 -- invisivel."""
        if tipo == "ok":
            fundo = T.sucesso
        elif tipo == "erro":
            fundo = fundo_legivel(T.perigo, "#FFFFFF")
        else:
            return T.superficie_alt, T.texto
        return fundo, texto_sobre(fundo)

    @staticmethod
    def mostrar(mestre, mensagem, tipo="info", duracao=2200, acao=None):
        """`acao=(rotulo, comando)` poe um botao no aviso -- e o "Desfazer"
        das acoes que mexem em varios livros de uma vez."""
        try:
            raiz = mestre.winfo_toplevel()
        except Exception:
            return
        Toast.fechar()

        cor, cor_texto = Toast.cores(tipo)
        # Quebra dentro da janela: em meia tela ou no modo coluna, um aviso
        # longo saia cortado nas duas pontas.
        try:
            largura = int(raiz.winfo_width() / escala_de(raiz))
        except Exception:
            largura = 600
        quebra = max(180, min(620, largura - 64 - 2 * ESP["lg"]))
        longo = len(mensagem) > 70

        caixa = ctk.CTkFrame(raiz, fg_color=cor,
                             corner_radius=RAIO["lg"] if longo else RAIO["pill"],
                             border_width=1, border_color=T.borda)
        if acao:
            quebra = max(150, quebra - 100)
        ctk.CTkLabel(caixa, text=mensagem, text_color=cor_texto, wraplength=quebra,
                     justify="center", font=fonte(12, "bold")).pack(
            side="left", padx=(ESP["lg"], ESP["sm"] if acao else ESP["lg"]), pady=ESP["sm"])
        if acao:
            rotulo_acao, comando = acao

            def executar():
                Toast.fechar(caixa)
                comando()

            ctk.CTkButton(caixa, text=rotulo_acao, command=executar, width=86, height=26,
                          corner_radius=RAIO["sm"], fg_color="transparent",
                          hover_color=T.borda if tipo == "info" else cor,
                          border_width=1, border_color=cor_texto, text_color=cor_texto,
                          font=fonte(12, "bold")).pack(side="left", padx=(0, ESP["md"]),
                                                       pady=ESP["xs"])
        caixa.place(relx=0.5, rely=0.94, anchor="s")
        Toast._atual = caixa
        # Tempo para LER: 2,6 s nao bastavam para um resumo de importacao.
        duracao = min(9000, max(duracao, 55 * len(mensagem), 7000 if acao else 0))
        raiz.after(duracao, lambda: Toast.fechar(caixa))

    @staticmethod
    def fechar(alvo=None):
        caixa = alvo or Toast._atual
        if caixa is None:
            return
        if alvo is not None and Toast._atual is not alvo:
            return
        try:
            caixa.destroy()
        except Exception:
            pass
        if alvo is None or Toast._atual is alvo:
            Toast._atual = None


# ------------------------------------------------------------------ TOPLEVEL

class Janela(ctk.CTkToplevel):
    """Janela filha (modal, revisao) com o simbolo do Lumina na barra de titulo.

    O CTkToplevel troca o icone pelo do CustomTkinter 200 ms depois de aberto,
    a menos que alguem ja tenha chamado `iconbitmap` -- por isso na criacao.
    Toda janela filha do programa nasce daqui, e nao do CTkToplevel direto.
    """

    _icone = None

    def __init__(self, *args, **opcoes):
        super().__init__(*args, **opcoes)
        if sys.platform != "win32":
            return
        try:
            if Janela._icone is None:
                from core.branding import garantir_icone
                Janela._icone = garantir_icone() or ""
            if Janela._icone:
                self.iconbitmap(Janela._icone)
        except Exception:
            pass        # sem icone a janela abre igual


def preparar_modal(modal, titulo, largura, altura, pai=None):
    """Centraliza sobre a janela principal, aplica tema e garante que o modal
    fique VISIVEL na frente.

    Historico: a versao anterior chamava `grab_set()` 120 ms apos criar a
    janela. Nesse instante o CustomTkinter ainda estava fazendo seu proprio
    withdraw/deiconify para pintar a barra de titulo escura, entao o modal
    reaparecia ATRAS da janela principal -- com o grab ativo, todo clique era
    engolido e o aplicativo parecia travado. Agora usamos `transient()`, que
    prende a janela acima da dona pelo gerenciador de janelas, e nao capturamos
    mais o mouse: se algo der errado, o pior caso e um modal atras, nunca um
    aplicativo congelado.
    """
    modal.title(titulo)
    modal.configure(fg_color=T.fundo)
    modal.resizable(True, True)
    modal.minsize(320, 220)

    raiz = None
    if pai is not None:
        try:
            raiz = pai.winfo_toplevel()
            _posicionar_modal(modal, raiz, largura, altura)
        except Exception:
            modal.geometry(f"{largura}x{altura}")
    else:
        modal.geometry(f"{largura}x{altura}")

    if raiz is not None:
        try:
            modal.transient(raiz)
        except Exception:
            pass

    modal.bind("<Escape>", lambda e: fechar_modal(modal))
    modal.protocol("WM_DELETE_WINDOW", lambda: fechar_modal(modal))
    modal.after(250, lambda: _apresentar_modal(modal, raiz))
    return modal


def _posicionar_modal(modal, raiz, largura, altura):
    """Centraliza sobre a dona, DENTRO da area util do monitor dela.

    Duas armadilhas da versao anterior: (1) `geometry()` do CustomTkinter
    multiplica largura e altura pela escala mas nao x e y, e a conta de
    centralizar misturava as duas unidades -- a 150%, Configuracoes nascia
    com 180 px fora da tela; (2) nada limitava a altura a area util, e em
    1366x768 os botoes ficavam atras da barra de tarefas.
    """
    escala = escala_de(raiz)
    pai_x, pai_y = raiz.winfo_rootx(), raiz.winfo_rooty()
    pai_w, pai_h = raiz.winfo_width(), raiz.winfo_height()
    ax, ay, aw, ah = _area_ou_tela(raiz, pai_x + pai_w // 2, pai_y + pai_h // 2)
    titulo = int(32 * escala)              # barra de titulo do Windows
    largura_px = min(largura * escala, aw - 16)
    altura_px = min(altura * escala, ah - titulo - 16)
    x = pai_x + (pai_w - largura_px) // 2
    y = pai_y + (pai_h - altura_px) // 3
    x = max(ax, min(x, ax + aw - largura_px))
    y = max(ay, min(y, ay + ah - altura_px - titulo))
    modal.geometry(f"{max(1, int(largura_px / escala))}x{max(1, int(altura_px / escala))}"
                   f"+{int(x)}+{int(y)}")
    modal._lumina_geo = {"escala": escala, "area": (ax, ay, aw, ah), "titulo": titulo,
                         "x": int(x), "y": int(y), "largura": largura_px,
                         "altura": altura_px}


def ajustar_ao_conteudo(modal, corpo, folga=None):
    """Cresce o modal ate caber `corpo` inteiro (nunca encolhe).

    Os modais tinham altura fixa: as boas-vindas tinham 228 px de texto em
    202 uteis, e o botao "Entendi" ficava com ZERO pixels. Medir o que o
    conteudo pede resolve para qualquer texto, escala e traducao.
    """
    geo = getattr(modal, "_lumina_geo", None)
    if geo is None:
        return
    try:
        modal.update_idletasks()
        escala = geo["escala"]
        folga = (2 * ESP["xl"] if folga is None else folga) * escala
        pedida = corpo.winfo_reqheight() + folga
        if pedida <= geo["altura"] + 2:
            return
        ax, ay, aw, ah = geo["area"]
        altura_px = min(pedida, ah - geo["titulo"] - 16)
        y = max(ay, min(geo["y"], ay + ah - altura_px - geo["titulo"]))
        modal.geometry(f"{int(geo['largura'] / escala)}x{int(altura_px / escala)}"
                       f"+{geo['x']}+{int(y)}")
        geo.update(altura=altura_px, y=int(y))
    except Exception:
        pass


def _apresentar_modal(modal, raiz, tentativa=0):
    """Traz o modal para a frente, esperando ele existir de fato na tela."""
    try:
        if not modal.winfo_exists():
            return
        # Enquanto o CustomTkinter refaz a janela, ela nao e "viewable" e um
        # lift() aqui nao teria efeito nenhum.
        if not modal.winfo_viewable() and tentativa < 10:
            modal.after(90, lambda: _apresentar_modal(modal, raiz, tentativa + 1))
            return

        modal.lift()
        # Se a janela principal esta fixada acima de todas, o modal precisa
        # acompanhar -- caso contrario nasce escondido atras dela.
        if raiz is not None and bool(raiz.attributes("-topmost")):
            modal.attributes("-topmost", True)
        modal.focus_force()
    except Exception:
        pass


def fechar_modal(modal):
    try:
        modal.grab_release()
    except Exception:
        pass
    try:
        modal.destroy()
    except Exception:
        pass


# ----------------------------------------------------------------- SENHA

def pedir_senha(pai, nome_arquivo, validar):
    """Pergunta a senha de um PDF protegido e ESPERA a resposta.

    `validar(senha) -> bool` e chamado a cada tentativa; senha errada mantem a
    janela aberta com o aviso, para tentar de novo. Devolve a senha aceita ou
    None se o usuario desistir (Cancelar, Esc ou fechar a janela).

    E sincrono (wait_window) de proposito: quem chama esta no meio de um laco
    adicionando varios arquivos, e cada um precisa da resposta antes de seguir.
    """
    modal = Janela(pai)
    preparar_modal(modal, "Arquivo protegido", 440, 250, pai.winfo_toplevel())
    resultado = {"senha": None}

    corpo = quadro(modal, "transparent")
    corpo.pack(fill="both", expand=True, padx=ESP["xl"], pady=ESP["xl"])
    rotulo(corpo, "Arquivo protegido por senha", 16, "bold").pack(fill="x")
    nome = nome_arquivo if len(nome_arquivo) <= 52 else nome_arquivo[:51] + "…"
    rotulo(corpo, f"Digite a senha de “{nome}”.\nEla fica guardada cifrada nesta conta "
                  "do Windows.", 11, "normal", "texto_suave", justify="left").pack(
        fill="x", pady=(2, ESP["md"]))

    entrada = campo(corpo, "Senha", largura=380, altura=36, show="•")
    entrada.pack(fill="x")
    modal.after(320, lambda: entrada.focus_set() if _existe(entrada) else None)

    aviso = rotulo(corpo, "", 11, "normal", "perigo")
    aviso.pack(fill="x", pady=(ESP["xs"], 0))

    def confirmar(_=None):
        senha = entrada.get()
        if not senha:
            aviso.configure(text="Digite a senha.")
            return
        if not validar(senha):
            aviso.configure(text="Senha incorreta. Tente de novo.")
            entrada.delete(0, "end")
            entrada.focus_set()
            return
        resultado["senha"] = senha
        fechar_modal(modal)

    acoes = quadro(corpo, "transparent")
    acoes.pack(side="bottom", fill="x", pady=(ESP["md"], 0))
    botao(acoes, "Abrir", confirmar, largura=130).pack(side="right")
    botao(acoes, "Cancelar", lambda: fechar_modal(modal), largura=110,
          variante="secundario").pack(side="right", padx=ESP["sm"])
    modal.bind("<Return>", confirmar)
    ajustar_ao_conteudo(modal, corpo)
    modal.wait_window()
    return resultado["senha"]
