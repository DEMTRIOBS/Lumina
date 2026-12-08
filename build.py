# build.py
"""Gera o executavel unico (Lumina.exe) a partir do codigo-fonte.

Uso:
    venv\\Scripts\\activate
    python build.py                 # so o executavel portatil
    python build.py --instalador    # + dist/LuminaSetup-<versao>.exe (Inno Setup 6)

O resultado fica em  dist/Lumina.exe  e roda em qualquer Windows 10/11
sem Python instalado. Os dados do usuario (biblioteca, grifos, notas) ficam em
%APPDATA%/Lumina, entao atualizar o .exe nunca apaga a estante.
"""
import os
import shutil
import subprocess
import sys

RAIZ = os.path.dirname(os.path.abspath(__file__))
NOME = "Lumina"


def passo(texto):
    print(f"\n=== {texto} ===")


def preparar_icone():
    """Cria app.ico multi-resolucao a partir do simbolo da marca."""
    passo("Gerando icone")
    destino = os.path.join(RAIZ, "app.ico")
    try:
        sys.path.insert(0, RAIZ)
        from core.branding import salvar_icone
        if not salvar_icone(destino):
            print("  logo nao encontrado; o executavel usara o icone padrao")
            return None
        print(f"  {destino}")
        return destino
    except Exception as erro:
        print(f"  falhou: {erro}")
        return None


def preparar_splash():
    """Imagem exibida pelo bootloader enquanto o executavel se descompacta.

    Sem ela, o modo arquivo-unico fica 2-4 s sem nenhum sinal de vida e o
    usuario clica duas vezes achando que travou.
    """
    passo("Gerando splash")
    destino = os.path.join(RAIZ, "splash.png")
    try:
        from PIL import Image, ImageDraw, ImageFont

        sys.path.insert(0, RAIZ)
        from core.branding import (COR_FUNDO_ARTE, COR_FUNDO_MARCA, COR_TEXTO_ARTE,
                                   carregar_arte, carregar_logo)

        arte = carregar_arte(452)
        if arte is not None:
            # A propria arte e o splash: so ganha a faixa "carregando", na
            # cor do fundo claro dela.
            largura, altura = arte.width, arte.height + 34
            fundo = Image.new("RGBA", (largura, altura), COR_FUNDO_ARTE)
            fundo.alpha_composite(arte, (0, 0))
            desenho = ImageDraw.Draw(fundo)
            try:
                fonte = ImageFont.truetype("segoeui.ttf", 12)
            except Exception:
                fonte = ImageFont.load_default()
            texto = "carregando…"
            caixa = desenho.textbbox((0, 0), texto, font=fonte)
            desenho.text(((largura - (caixa[2] - caixa[0])) // 2, arte.height + 8),
                         texto, font=fonte, fill=COR_TEXTO_ARTE)
            fundo.convert("RGB").save(destino)
            print(f"  {destino}")
            return destino

        largura, altura = 380, 300
        fundo = Image.new("RGBA", (largura, altura), COR_FUNDO_MARCA + (255,))
        desenho = ImageDraw.Draw(fundo)
        desenho.rectangle([0, 0, largura - 1, altura - 1], outline="#2C3560", width=1)

        logo = carregar_logo(128)
        if logo is not None:
            fundo.alpha_composite(logo, ((largura - 128) // 2, 46))

        for texto, tamanho, cor, y in (("Lumina", 22, "#E8EDF5", 196),
                                       ("carregando…", 12, "#8A9AB4", 234)):
            try:
                fonte = ImageFont.truetype("segoeui.ttf", tamanho)
            except Exception:
                fonte = ImageFont.load_default()
            caixa = desenho.textbbox((0, 0), texto, font=fonte)
            desenho.text(((largura - (caixa[2] - caixa[0])) // 2, y), texto,
                         font=fonte, fill=cor)

        fundo.convert("RGB").save(destino)
        print(f"  {destino}")
        return destino
    except Exception as erro:
        print(f"  falhou: {erro}")
        return None


def limpar():
    passo("Limpando builds anteriores")
    for pasta in ("build", "dist"):
        caminho = os.path.join(RAIZ, pasta)
        if os.path.isdir(caminho):
            shutil.rmtree(caminho, ignore_errors=True)
            print(f"  removido {pasta}/")


def compilar():
    passo("Compilando com PyInstaller (leva alguns minutos)")
    comando = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
               "leitor.spec"]
    resultado = subprocess.run(comando, cwd=RAIZ)
    return resultado.returncode == 0


def localizar_iscc():
    """Compilador do Inno Setup: PATH ou as pastas de instalacao padrao."""
    achado = shutil.which("ISCC") or shutil.which("iscc")
    if achado:
        return achado
    candidatos = []
    for variavel in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variavel)
        if base:
            sub = ("Programs", "Inno Setup 6") if variavel == "LOCALAPPDATA" else ("Inno Setup 6",)
            candidatos.append(os.path.join(base, *sub, "ISCC.exe"))
    return next((c for c in candidatos if os.path.exists(c)), None)


def gerar_instalador():
    """dist/LuminaSetup-<versao>.exe. Opcional: sem Inno Setup, so avisa --
    o Lumina.exe portatil ja esta pronto e o build nao deve falhar por isso."""
    passo("Gerando instalador (Inno Setup)")
    iscc = localizar_iscc()
    if not iscc:
        print("  Inno Setup 6 nao encontrado; instalador nao gerado.")
        print("  Instale com:  winget install JRSoftware.InnoSetup")
        print("  (ou baixe em https://jrsoftware.org/isdl.php) e rode de novo.")
        return True
    sys.path.insert(0, RAIZ)
    from configuracoes import APP_VERSAO
    script = os.path.join(RAIZ, "installer", "lumina.iss")
    resultado = subprocess.run([iscc, f"/DAppVersion={APP_VERSAO}", script], cwd=RAIZ)
    if resultado.returncode != 0:
        print("  ISCC falhou; leia a saida acima.")
        return False
    print(f"  {os.path.join(RAIZ, 'dist', f'LuminaSetup-{APP_VERSAO}.exe')}")
    return True


def main():
    os.chdir(RAIZ)
    preparar_icone()
    tem_splash = preparar_splash()

    if not tem_splash:
        print("\nAviso: sem splash.png o leitor.spec falha. Abortando.")
        return 1

    limpar()
    if not compilar():
        print("\nBuild FALHOU. Leia a saida do PyInstaller acima.")
        return 1

    executavel = os.path.join(RAIZ, "dist", f"{NOME}.exe")
    if os.path.exists(executavel):
        tamanho = os.path.getsize(executavel) / (1024 * 1024)
        passo("Pronto")
        print(f"  {executavel}  ({tamanho:.1f} MB)")
        print("\n  Pode copiar esse arquivo sozinho para qualquer PC Windows.")
        if "--instalador" in sys.argv[1:] and not gerar_instalador():
            return 1
        return 0

    print("\nBuild terminou mas o .exe nao foi encontrado.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
