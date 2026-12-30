from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Stop:
    id: int
    name: str
    address: str            # como será exibido ao entregador
    query: str              # o que vai para o geocodificador
    code: str = ""          # código de rastreio (único por entrega)
    status: str = "pendente"  # pendente | ok | revisar | descartado | risco
    lat: float | None = None
    lon: float | None = None
    precision: str = ""     # exato | aproximado | manual
    side: str = ""          # referência do lado da rua no mapa offline: numero | lado | estimada
    reason: str = ""        # motivo quando status == revisar
    zone: str = ""
    pages: list[int] = field(default_factory=list)  # páginas desta entrega no PDF original (intimações)
    src_query: str = ""     # consulta como veio da lista (a chave da memória de endereços corrigidos)
    src: int = 0            # de qual arquivo enviado veio (posição na lista de envio)
    file: str = ""          # nome desse arquivo
    cep: str = ""           # CEP citado na lista (8 algarismos), usado pelo mapa offline
    city: str = ""          # cidade fora de Porto Alegre citada no endereço: nunca é procurada no mapa
    note: str = ""          # aviso para conferir a posição (ex.: rua deduzida pelo CEP)
    risk: str = ""          # zona de risco que pegou esta entrega (riskzones.py)
    risk_pick: str = ""     # decisão da revisão, só para o dia: "incluir" | "excluir"
    unread: bool = False    # intimação que não pôde ser lida: entra na revisão sem endereço
    found: tuple | None = None   # posição achada mas duvidosa (lat, lon, precisão, lado, aviso): só vale se o operador aceitar
    apart: bool = False     # não lida marcada como "Vai separada"
    before_discard: tuple | None = None   # como estava antes do descarte, para o desfazer (não vai para a tela)

    def __post_init__(self):
        if not self.src_query:
            self.src_query = self.query

    def public(self) -> dict:
        return {
            "id": self.id, "name": self.name, "address": self.address, "code": self.code, "file": self.file,
            "status": self.status, "lat": self.lat, "lon": self.lon,
            "precision": self.precision, "reason": self.reason, "zone": self.zone, "note": self.note,
            "risk": self.risk, "risk_pick": self.risk_pick, "unread": self.unread, "apart": self.apart,
            "suggested": self.status == "revisar" and self.found is not None,
            "pages": [p + 1 for p in self.pages],  # numeração do PDF original, começando em 1
        }


def pending_unread(s: Stop) -> bool:
    """Intimação não lida que ainda espera o operador (sem endereço localizado nem descarte)."""
    return s.unread and s.status == "revisar" and s.lat is None


@dataclass
class RawEntry:
    name: str
    address: str
    complement: str = ""   # apto/bloco: só para exibição, não vai ao geocodificador
    code: str = ""
    pages: list[int] = field(default_factory=list)
    query: str = ""        # consulta para o mapa, quando difere do endereço (via interna de condomínio)


@dataclass
class ExtractReport:
    method: str = ""                      # tabela | modelo salvo | ia-local | ia-anthropic | heuristica
    rows_read: int = 0
    masked: dict[str, int] = field(default_factory=dict)
    dropped_columns: list[str] = field(default_factory=list)
    skipped_lines: int = 0
    duplicates: int = 0                   # linhas com código de rastreio repetido dentro do arquivo
    blank_pages: int = 0                  # páginas do PDF sem texto, imagem ou desenho
    notes: list[str] = field(default_factory=list)
