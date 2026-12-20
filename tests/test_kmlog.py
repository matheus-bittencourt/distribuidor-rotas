import pytest
from app import kmlog


def _day(date, *rows):
    return kmlog.KmDay(date=date, saved_at=f"{date}T18:00:00",
                       rows=[kmlog.KmRow(name=n, km=km, deliveries=e, stops=p, start=s, calc=c) for n, km, e, p, s, c in rows])


def _log():
    return kmlog.KmLog(days=[
        _day("2026-12-01", ("Ana", 30, 15, 14, "casa", "ruas"), ("Zé", 20, 10, 9, "ponto", "ruas")),
        _day("2026-12-02", ("Ana", 40, 20, 18, "ponto", "ruas"), ("ze", 25, 12, 11, "ponto", "estimativa")),
        _day("2026-12-03", ("Ana", 50, 25, 22, "ponto", "ruas")),
    ])


def test_arquivo_ausente_ou_corrompido_volta_vazio():
    assert kmlog.load().days == []
    kmlog.PATH.write_text("[1, 2", encoding="utf-8")
    assert kmlog.load().days == []


def test_registrar_o_mesmo_dia_substitui_e_mantem_a_ordem():
    assert kmlog.record(_day("2026-12-02", ("Ana", 40, 20, 18, "ponto", "ruas"))) is False
    kmlog.record(_day("2026-12-01", ("Ana", 30, 15, 14, "casa", "ruas")))
    assert kmlog.record(_day("2026-12-02", ("Ana", 50, 22, 19, "ponto", "ruas"))) is True
    days = kmlog.load().days
    assert [d.date for d in days] == ["2026-12-01", "2026-12-02"] and days[1].rows[0].km == 50


def test_data_invalida_e_recusada():
    with pytest.raises(ValueError):
        kmlog.KmDay(date="2026-13-45", saved_at="x", rows=[])
    with pytest.raises(ValueError):
        kmlog.KmDay(date="2026-W01-1", saved_at="x", rows=[])      # forma ISO de semana: a data tem de vir como AAAA-MM-DD


def test_resumo_por_entregador_separa_casa_e_ponto_e_marca_estimados():
    s = kmlog.summarize(_log())
    assert s["days"] == 3 and s["estimated_days"] == 1
    ana = next(d for d in s["drivers"] if d["name"] == "Ana")
    assert (ana["days"], ana["km"], ana["km_per_day"], ana["deliveries"], ana["km_per_delivery"]) == (3, 120.0, 40.0, 60, 2.0)
    assert ana["home"] == {"days": 1, "km_per_day": 30.0} and ana["point"] == {"days": 2, "km_per_day": 45.0}
    ze = next(d for d in s["drivers"] if d["name"] == "Zé")      # "ze" e "Zé" são a mesma pessoa
    assert ze["days"] == 2 and ze["km"] == 45.0
    assert s["total"] == {"km": 165.0, "deliveries": 82, "driver_days": 5}
    assert ana["estimated_days"] == 0 and ze["estimated_days"] == 1


def test_periodo_filtra_por_data_inclusive():
    s = kmlog.summarize(_log(), "2026-12-02", "2026-12-02")
    assert s["days"] == 1 and s["from"] == "2026-12-02" and s["total"]["driver_days"] == 2


def test_remover_um_dia_e_esquecer_tudo():
    for d in _log().days:
        kmlog.record(d)
    assert kmlog.remove("2026-12-02") is True and kmlog.remove("2026-12-02") is False
    assert len(kmlog.load().days) == 2
    kmlog.clear()
    assert kmlog.load().days == []


def test_csv_usa_ponto_e_virgula_e_cita_o_que_precisa():
    log = kmlog.KmLog(days=[_day("2026-12-01", ('Ana; "A"', 30, 15, 14, "casa", "ruas"))])
    out = kmlog.to_csv(log)
    assert out.splitlines()[0] == "data;entregador;km;entregas;paradas;saida;calculo"
    assert '"Ana; ""A"""' in out and out.splitlines()[1].startswith("2026-12-01;")


def _backups():
    return sorted(kmlog.PATH.parent.glob("km.json.corrompido-*"))


def test_arquivo_corrompido_e_posto_de_lado_sem_perder_o_conteudo():
    kmlog.PATH.write_bytes(b"[1, 2")
    assert kmlog.load().days == [] and not kmlog.PATH.exists()
    (bak,) = _backups()
    assert bak.read_bytes() == b"[1, 2"
    assert kmlog.load().days == [] and len(_backups()) == 1       # sem segunda cópia
    kmlog.PATH.write_bytes(b"\xff\xfe\x00 nao e utf-8")           # UTF-8 inválido também
    assert kmlog.load().days == [] and len(_backups()) == 2


def test_arquivo_ausente_nao_gera_copia():
    assert kmlog.load().days == [] and _backups() == []


def test_falha_ao_mover_o_arquivo_nao_derruba_a_abertura(monkeypatch):
    kmlog.PATH.write_text("{", encoding="utf-8")
    monkeypatch.setattr("os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("bloqueado")))
    assert kmlog.load().days == []
