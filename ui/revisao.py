# ui/revisao.py
"""Revisao espacada dos grifos e estatisticas de leitura.

Grifar e o primeiro passo; lembrar e o que importa. Cada grifo vira um cartao
(frente: o trecho grifado; verso: a nota da pagina, se houver) e volta no dia
certo pelo algoritmo SM-2 -- o mesmo do Anki --, ou, com historico suficiente,
pelos intervalos ajustados a memoria da pessoa. A aba de estatisticas mostra
o habito: dias seguidos, minutos por dia e o ritmo de leitura.

A logica mora em `services/revisao.py`; aqui so ha a interface.
"""
import threading
import tkinter as tk

import customtkinter as ctk

import ui.componentes as C
from core.texto import plural
from configuracoes import ESP, FONTE_UI, RAIO, T
import services.revisao as revisao

# Notas do SM-2 (0..5) por botao. "Errei" reinicia o cartao; os outros
# espacam cada vez mais.
_BOTOES_NOTA = (("Errei", 1, "#E5534B"), ("Difícil", 3, "#D4A72C"),
                ("Bom", 4, "#3FB950"), ("Fácil", 5, "#3FD3F2"))


def _formatar_tempo(segundos):
    minutos = int(segundos // 60)
    if minutos >= 60:
        return f"{minutos // 60}h {minutos % 60:02d}min"
    return f"{minutos} min"


class JanelaRevisao(C.Janela):
    """Janela de revisao + estatisticas. `ao_ir_para(id_livro, pagina)` abre
    o trecho original de um cartao no leitor."""

    def __init__(self, master, ao_ir_para=None, id_livro=None):
        super().__init__(master)
        # Mesmo caminho dos outros modais: centraliza sobre a janela, cabe no
        # monitor (escala incluida) e acompanha o "sempre no topo" -- antes
        # abria no canto e, com a janela fixada, nascia atras dela.
        C.preparar_modal(self, "Revisão e estatísticas", 560, 640, master.winfo_toplevel())
        self.minsize(420, 480)
        self.ao_ir_para = ao_ir_para
        self.id_livro = id_livro
        self.cartoes = []
        self.atual = None

        self.abas = ctk.CTkTabview(self, fg_color=T.superficie,
                                   segmented_button_selected_color=T.destaque,
                                   segmented_button_selected_hover_color=T.destaque,
                                   text_color=T.texto)
        self.abas.pack(fill="both", expand=True, padx=ESP["md"], pady=ESP["md"])
        self._aba_rev = self.abas.add("Revisar")
        self._aba_est = self.abas.add("Estatísticas")
        self._montar_revisao()
        self._montar_estatisticas_vazio()
        for tecla, nota in (("1", 1), ("2", 3), ("3", 4), ("4", 5)):
            self.bind(tecla, lambda e, n=nota: self._responder(n))
        self.bind("<space>", lambda e: self._mostrar_verso())
        self.after(50, self._carregar)

    # ------------------------------------------------------------ revisao
    def _montar_revisao(self):
        aba = self._aba_rev
        self.lbl_fila = C.rotulo(aba, "Carregando…", 12, "bold")
        self.lbl_fila.pack(fill="x", padx=ESP["sm"], pady=(ESP["sm"], 2))
        self.lbl_origem = C.rotulo(aba, "", 10, "normal", "texto_suave")
        self.lbl_origem.pack(fill="x", padx=ESP["sm"])

        self.caixa_frente = ctk.CTkTextbox(aba, wrap="word", height=170,
                                           fg_color=T.superficie_alt, text_color=T.texto,
                                           font=ctk.CTkFont("Georgia", 15),
                                           corner_radius=RAIO["sm"], border_width=0)
        self.caixa_frente.pack(fill="both", expand=True, padx=ESP["sm"], pady=ESP["sm"])
        self.caixa_verso = ctk.CTkTextbox(aba, wrap="word", height=110,
                                          fg_color=T.superficie_alt, text_color=T.texto_suave,
                                          font=ctk.CTkFont(FONTE_UI, 12),
                                          corner_radius=RAIO["sm"], border_width=0)

        self.linha_acoes = C.quadro(aba, "transparent")
        self.linha_acoes.pack(fill="x", padx=ESP["sm"], pady=(0, ESP["sm"]))
        self.btn_mostrar = C.botao(self.linha_acoes, "Mostrar resposta  (espaço)",
                                   self._mostrar_verso, largura=220)
        self.btn_mostrar.pack(side="left")
        self.btn_ir = C.botao(self.linha_acoes, "Abrir no livro", self._ir_para_origem,
                              largura=130, variante="secundario")
        self.btn_ir.pack(side="right")

        self.linha_notas = C.quadro(aba, "transparent")
        for indice, (rotulo, nota, cor) in enumerate(_BOTOES_NOTA):
            botao = ctk.CTkButton(self.linha_notas, text=f"{rotulo}  ({indice + 1})",
                                  width=110, height=34, corner_radius=RAIO["sm"],
                                  fg_color=cor, hover_color=cor, text_color="#0A0F1C",
                                  font=ctk.CTkFont(FONTE_UI, 12, "bold"),
                                  command=lambda n=nota: self._responder(n))
            botao.pack(side="left", expand=True, fill="x", padx=2)

    def _carregar(self):
        def trabalhador():
            try:
                revisao.sincronizar_grifos()
                cartoes = revisao.cartoes_para_hoje(limite=50)
                estat = revisao.estatisticas(30)
            except Exception as erro:
                cartoes, estat = None, None
                print(f"[Revisao] {erro}")
            # Pela fila da interface: `self.after` chamado desta thread e o
            # tipo de coisa que de vez em quando derruba o Tk.
            C.na_ui(lambda: self._carregado(cartoes, estat), self)
        threading.Thread(target=trabalhador, daemon=True).start()

    def _carregado(self, cartoes, estat):
        if not C._existe(self):
            return
        if cartoes is None:
            # Falha ao ler o banco nao e "tudo revisado".
            self.lbl_fila.configure(text="Não foi possível carregar os cartões.")
            self.lbl_origem.configure(text="Feche esta janela e abra de novo (Ctrl+R).")
            self._escrever(self.caixa_frente, "")
            self.btn_mostrar.configure(state="disabled")
            self.btn_ir.configure(state="disabled")
            return
        self.cartoes = list(cartoes)
        self._proximo()
        if estat is not None:
            self._montar_estatisticas(estat)

    def _proximo(self):
        self.caixa_verso.pack_forget()
        self.linha_notas.pack_forget()
        self.btn_mostrar.configure(state="normal")
        if not self.cartoes:
            # A fila vem em lotes de 50: com 120 vencidos, a janela dizia
            # "tudo revisado" depois do primeiro lote. So acabou quando o
            # banco tambem nao tem mais nenhum para hoje.
            try:
                self.cartoes = list(revisao.cartoes_para_hoje(limite=50))
            except Exception as erro:
                print(f"[Revisao] {erro}")
        if not self.cartoes:
            self.atual = None
            self.lbl_fila.configure(text="Tudo revisado por hoje.")
            self.lbl_origem.configure(text="Novos grifos viram cartões sozinhos e voltam "
                                           "no dia certo.")
            self._escrever(self.caixa_frente, "Nenhum cartão pendente. ✓")
            self.btn_mostrar.configure(state="disabled")
            self.btn_ir.configure(state="disabled")
            return
        self.atual = self.cartoes.pop(0)
        restantes = len(self.cartoes) + 1
        self.lbl_fila.configure(text=plural(restantes, "cartão", "cartões") + " para hoje"
                                     + ("  ·  novo" if self.atual.novo else ""))
        origem = self.atual.titulo_livro or ""
        if self.atual.pagina is not None and origem:
            origem += f"  ·  página {self.atual.pagina + 1}"
        self.lbl_origem.configure(text=origem)
        self.btn_ir.configure(state="normal" if self.atual.id_livro else "disabled")
        self._escrever(self.caixa_frente, self.atual.frente or "(sem texto)")

    def _mostrar_verso(self):
        if self.atual is None or self.linha_notas.winfo_ismapped():
            return
        verso = self.atual.verso or "Sem nota nesta página. Lembrou do contexto?"
        self._escrever(self.caixa_verso, verso)
        self.caixa_verso.pack(fill="x", padx=ESP["sm"], pady=(0, ESP["sm"]),
                              before=self.linha_acoes)
        self.linha_notas.pack(fill="x", padx=ESP["sm"], pady=(0, ESP["md"]))
        self.btn_mostrar.configure(state="disabled")

    def _responder(self, nota):
        if self.atual is None or not self.linha_notas.winfo_ismapped():
            return
        try:
            revisao.registrar_resposta(self.atual.id_cartao, nota)
        except Exception as erro:
            print(f"[Revisao] {erro}")
            # A resposta nao foi guardada: avisar e manter o cartao, em vez de
            # seguir como se tivesse dado certo.
            C.Toast.mostrar(self, "Não foi possível guardar a resposta. "
                                  f"Tente de novo. ({C.mensagem_erro(erro)})", "erro")
            return
        if nota < 3:
            # Errou: volta ainda nesta sessao, no fim da fila.
            self.cartoes.append(self.atual)
        self._proximo()

    def _ir_para_origem(self):
        if self.atual and self.atual.id_livro and self.ao_ir_para:
            self.ao_ir_para(self.atual.id_livro, self.atual.pagina or 0)

    @staticmethod
    def _escrever(caixa, texto):
        caixa.configure(state="normal")
        caixa.delete("1.0", "end")
        caixa.insert("1.0", texto)
        caixa.configure(state="disabled")

    # ------------------------------------------------------- estatisticas
    def _montar_estatisticas_vazio(self):
        C.rotulo(self._aba_est, "Calculando…", 12, "normal", "texto_suave").pack(
            pady=ESP["lg"])

    def _montar_estatisticas(self, est):
        for filho in self._aba_est.winfo_children():
            filho.destroy()
        aba = C.rolavel(self._aba_est, "superficie")
        aba.pack(fill="both", expand=True)

        cartoes = C.quadro(aba, "transparent")
        cartoes.pack(fill="x", padx=ESP["sm"], pady=ESP["sm"])
        ritmo = (f"{est.paginas_por_hora:.0f} pág/h" if est.paginas_por_hora
                 else "—")
        for i, (titulo, valor) in enumerate((
                ("Dias seguidos", f"{est.sequencia_atual}"),
                ("Recorde", f"{est.maior_sequencia}"),
                ("30 dias", _formatar_tempo(est.total_segundos)),
                ("Ritmo", ritmo))):
            caixa = C.quadro(cartoes, "superficie_alt", raio=RAIO["sm"])
            caixa.grid(row=0, column=i, sticky="nsew", padx=3)
            cartoes.grid_columnconfigure(i, weight=1)
            C.rotulo(caixa, valor, 18, "bold", ancora="center").pack(pady=(ESP["sm"], 0))
            C.rotulo(caixa, titulo, 10, "normal", "texto_suave", ancora="center").pack(
                pady=(0, ESP["sm"]))

        self._montar_meta(aba, est)

        C.rotulo(aba, "Minutos por dia (30 dias)", 11, "bold").pack(
            fill="x", padx=ESP["sm"], pady=(ESP["md"], 2))
        grafico = tk.Canvas(aba, height=130, highlightthickness=0,
                            bg=T.superficie)
        grafico.pack(fill="x", padx=ESP["sm"])
        self._grafico = grafico
        grafico.bind("<Configure>", lambda e: self._desenhar_barras(
            grafico, est.dias, est.meta_minutos))

        if est.cartoes_pendentes:
            C.rotulo(aba, plural(est.cartoes_pendentes, "cartão esperando", "cartões esperando")
                     + " revisão.",
                     10, "normal", "texto_suave").pack(fill="x", padx=ESP["sm"],
                                                         pady=(ESP["sm"], 0))
        # Discreto, em uma frase: se os intervalos ja seguem a memoria da
        # pessoa (modelo treinado no historico dela) ou ainda o SM-2 padrao.
        agendamento = getattr(est, "agendamento", None)
        if agendamento is not None and agendamento.texto:
            C.rotulo(aba, agendamento.texto, 10, "normal", "texto_suave", wraplength=480,
                     justify="left").pack(fill="x", padx=ESP["sm"],
                                          pady=(2 if est.cartoes_pendentes else ESP["sm"], 0))
        if est.por_livro:
            C.rotulo(aba, "Por livro", 11, "bold").pack(fill="x", padx=ESP["sm"],
                                                        pady=(ESP["md"], 2))
            maior = max(1, est.por_livro[0].segundos)
            for item in est.por_livro[:8]:
                linha = C.quadro(aba, "transparent")
                linha.pack(fill="x", padx=ESP["sm"], pady=1)
                # Livro que saiu da estante: o diario so tem o id (um hash).
                titulo = ("Livro removido da estante" if item.titulo == item.id_livro
                          else item.titulo or "Livro")
                C.rotulo(linha, titulo[:42], 10).pack(side="left")
                C.rotulo(linha, f"{_formatar_tempo(item.segundos)} · {item.paginas} pág.",
                         10, "normal", "texto_suave").pack(side="right")
                barra = C.BarraProgresso(aba, altura=4)
                barra.pack(fill="x", padx=ESP["sm"], pady=(0, 4))
                barra.set(item.segundos / maior)
        elif not est.total_segundos:
            C.rotulo(aba, "As estatísticas começam a contar a partir de agora.",
                     10, "normal", "texto_suave").pack(fill="x", padx=ESP["sm"],
                                                         pady=ESP["md"])

    # ---------------------------------------------------------- meta diaria
    @staticmethod
    def _rotulo_meta(minutos):
        return "Sem meta" if not minutos else f"{minutos} min"

    def _montar_meta(self, aba, est):
        """Meta de minutos por dia: seletor, progresso de hoje e quantos dias
        da janela a cumpriram."""
        caixa = C.quadro(aba, "superficie_alt", raio=RAIO["sm"])
        caixa.pack(fill="x", padx=ESP["sm"], pady=(ESP["sm"], 0))
        topo = C.quadro(caixa, "transparent")
        topo.pack(fill="x", padx=ESP["sm"], pady=(ESP["sm"], 2))
        C.rotulo(topo, "Meta diária de leitura", 11, "bold").pack(side="left")

        opcoes = list(revisao.METAS_DIARIAS)
        if est.meta_minutos not in opcoes:      # valor gravado fora da lista
            opcoes = sorted(opcoes + [est.meta_minutos])
        rotulos = {self._rotulo_meta(m): m for m in opcoes}
        seletor = ctk.CTkOptionMenu(
            topo, values=list(rotulos), width=110, height=28,
            fg_color=T.superficie, button_color=T.superficie,
            button_hover_color=T.borda, text_color=T.texto,
            dropdown_fg_color=T.superficie_alt, dropdown_text_color=T.texto,
            dropdown_hover_color=T.borda, font=ctk.CTkFont(FONTE_UI, 11),
            command=lambda escolhido: self._trocar_meta(est, rotulos[escolhido]))
        seletor.set(self._rotulo_meta(est.meta_minutos))
        seletor.pack(side="right")

        self._lbl_meta = C.rotulo(caixa, "", 10, "normal", "texto_suave", wraplength=480,
                                  justify="left")
        self._lbl_meta.pack(fill="x", padx=ESP["sm"])
        self._barra_meta = C.BarraProgresso(caixa, altura=6, fundo="superficie_alt",
                                            trilho="superficie")
        self._barra_meta.pack(fill="x", padx=ESP["sm"], pady=(4, ESP["sm"]))
        self._pintar_meta(est)

    def _pintar_meta(self, est):
        meta = est.meta_minutos
        minutos_hoje = int(est.segundos_hoje // 60)
        if not meta:
            self._lbl_meta.configure(
                text=f"Hoje: {minutos_hoje} min. Escolha uma meta para acompanhar o hábito "
                     "— o Lumina avisa quando ela for cumprida.")
            self._barra_meta.set(0)
            return
        cumpridos = revisao.dias_com_meta(est.dias, meta)
        situacao = ("Meta de hoje cumprida ✓" if revisao.meta_cumprida(meta, est.segundos_hoje)
                    else f"Hoje: {minutos_hoje} de {meta} min")
        self._lbl_meta.configure(
            text=f"{situacao}  ·  cumprida em {plural(cumpridos, 'dia')} dos últimos "
                 f"{len(est.dias)}")
        self._barra_meta.set(min(1.0, est.segundos_hoje / (meta * 60)))

    def _trocar_meta(self, est, minutos):
        try:
            est.meta_minutos = revisao.definir_meta_diaria(minutos)
        except Exception as erro:
            print(f"[Revisao] {erro}")
            return
        self._pintar_meta(est)
        self._desenhar_barras(self._grafico, est.dias, est.meta_minutos)

    @staticmethod
    def _desenhar_barras(canvas, dias, meta_minutos=0):
        canvas.delete("all")
        largura = max(1, canvas.winfo_width())
        altura = max(1, canvas.winfo_height())
        if not dias:
            return
        maximo = max(60, meta_minutos * 60, max(d.segundos for d in dias))
        passo = largura / len(dias)
        cor = T.destaque
        apagada = T.borda
        for i, dia in enumerate(dias):
            h = (dia.segundos / maximo) * (altura - 18)
            x0 = i * passo + passo * 0.18
            x1 = (i + 1) * passo - passo * 0.18
            canvas.create_rectangle(x0, altura - 14 - max(2, h), x1, altura - 14,
                                    fill=cor if dia.segundos else apagada, width=0)
        if meta_minutos:
            # Linha da meta: quais dias passaram dela se ve de relance.
            y = altura - 14 - (meta_minutos * 60 / maximo) * (altura - 18)
            canvas.create_line(0, y, largura, y, fill=T.texto_suave, dash=(3, 3))
            canvas.create_text(largura - 2, y - 2, anchor="se", text=f"meta {meta_minutos} min",
                               fill=T.texto_suave, font=(FONTE_UI, 8))
        # Rotulos em texto_suave: na cor da borda davam 1,3:1 -- invisiveis.
        canvas.create_text(2, altura - 2, anchor="sw", text=f"{dias[0].data[8:10]}/{dias[0].data[5:7]}",
                           fill=T.texto_suave, font=(FONTE_UI, 9))
        canvas.create_text(largura - 2, altura - 2, anchor="se", text="hoje",
                           fill=T.texto_suave, font=(FONTE_UI, 9))
