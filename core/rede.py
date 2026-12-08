# core/rede.py
"""`requests` carregado so no primeiro uso.

Importar `requests` (e, com ele, urllib3, ssl, certifi, idna...) custa de 0,7
a 0,8 s e acontecia na abertura do programa, antes de a estante aparecer --
para algo que so e usado quando a pessoa consulta o dicionario ou a IA.

Uso: `from core.rede import requests` no lugar de `import requests`. O objeto
se comporta como o modulo (`requests.get`, `requests.Timeout`, ...).
"""


class _RequestsTardio:
    def __getattr__(self, nome):
        import requests as modulo
        valor = getattr(modulo, nome)
        # Guarda no proprio objeto: a segunda consulta nao passa mais por aqui.
        setattr(self, nome, valor)
        return valor


requests = _RequestsTardio()
