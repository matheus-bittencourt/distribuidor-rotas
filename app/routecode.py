"""Código de letras de cada rota: o mesmo no envelope, na tela, no mapa, na folha, nas mensagens e no CSV."""


def code(i: int) -> str:
    """Posição da rota na lista -> letra, como nas colunas de uma planilha: 0 é A, 25 é Z, 26 é AA."""
    letters = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        letters = chr(ord("A") + r) + letters
    return letters
