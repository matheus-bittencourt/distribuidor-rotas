import pytest
from types import SimpleNamespace

from app import driverstore as ds
from app import main
from test_multi_files import client


def test_arquivo_ausente_ou_corrompido_volta_vazio():
    assert ds.load().drivers == []
    ds.PATH.write_text("{ isto não é json", encoding="utf-8")
    assert ds.load().drivers == []


def test_salvar_e_carregar_colapsa_espacos_do_nome():
    ds.save(ds.SavedDrivers(drivers=[ds.SavedDriver(name="Ana   Souza", home="Rua Exemplo, 10", home_lat=-30.03, home_lon=-51.22)]))
    got = ds.load().drivers[0]
    assert got.name == "Ana Souza" and got.home_lat == -30.03 and got.home == "Rua Exemplo, 10"


def test_find_ignora_acento_caixa_e_espacos():
    data = ds.SavedDrivers(drivers=[ds.SavedDriver(name="Zé Ramos")])
    assert ds.find(data, "  ze   RAMOS ").name == "Zé Ramos"
    assert ds.find(data, "Outro") is None


def test_nome_repetido_por_acento_ou_caixa_e_recusado():
    with pytest.raises(ValueError):
        ds.SavedDrivers(drivers=[ds.SavedDriver(name="Zé"), ds.SavedDriver(name="ze")])


def test_posicao_so_com_latitude_e_longitude_juntas():
    with pytest.raises(ValueError):
        ds.SavedDriver(name="Ana", home_lat=-30.0)


class _Geo:   # geocodificador de mentira: devolve sempre `hit`
    def __init__(self, hit): self.hit = hit
    def geocode(self, query, wide=False): return self.hit


def test_put_e_get_entregadores():
    body = {"drivers": [{"name": "Ana", "home": "Rua A, 1", "home_lat": -30.03, "home_lon": -51.22}]}
    assert client.put("/api/entregadores", json=body).json() == {"saved": 1}
    assert client.get("/api/entregadores").json()["drivers"][0]["name"] == "Ana"


def test_put_recusa_nome_repetido():
    assert client.put("/api/entregadores", json={"drivers": [{"name": "Zé"}, {"name": "ze"}]}).status_code == 422


def test_cadastro_sem_posicao_e_aceito():
    assert client.put("/api/entregadores", json={"drivers": [{"name": "Ana", "home": "Rua Sem Número"}]}).status_code == 200
    assert client.get("/api/entregadores").json()["drivers"][0]["home_lat"] is None


def test_localizar_endereco_achado(monkeypatch):
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(SimpleNamespace(lat=-30.03, lon=-51.22, precision="aproximado")))
    r = client.post("/api/entregadores/localizar", json={"address": "Rua A, 1"}).json()
    assert r == {"found": True, "lat": -30.03, "lon": -51.22, "precision": "aproximado"}


def test_localizar_nao_achado_e_fora_da_regiao(monkeypatch):
    nada = {"found": False, "lat": None, "lon": None, "precision": None}
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(None))
    assert client.post("/api/entregadores/localizar", json={"address": "Rua Inexistente, 9"}).json() == nada
    monkeypatch.setattr(main, "make_geocoder", lambda: _Geo(SimpleNamespace(lat=0.0, lon=0.0, precision="exato")))
    assert client.post("/api/entregadores/localizar", json={"address": "Rua Longe, 9"}).json() == nada
    assert client.post("/api/entregadores/localizar", json={"address": "ab"}).status_code == 422


def test_localizar_falha_do_geocodificador_vira_503_com_motivo(monkeypatch):
    def quebra():
        raise RuntimeError("Modo isolado: geocodificação pela internet desligada.")
    monkeypatch.setattr(main, "make_geocoder", quebra)
    r = client.post("/api/entregadores/localizar", json={"address": "Rua A, 1"})
    assert r.status_code == 503
    assert "Modo isolado" in r.json()["detail"]


def _backups():
    return sorted(ds.PATH.parent.glob("entregadores.json.corrompido-*"))


def test_arquivo_corrompido_e_posto_de_lado_sem_perder_o_conteudo():
    ds.PATH.write_bytes(b"{ isto nao e json")
    assert ds.load().drivers == [] and not ds.PATH.exists()
    (bak,) = _backups()
    assert bak.read_bytes() == b"{ isto nao e json"
    assert ds.load().drivers == [] and len(_backups()) == 1       # sem segunda cópia


def test_arquivo_ausente_nao_gera_copia():
    assert ds.load().drivers == [] and _backups() == []


def test_falha_ao_mover_o_arquivo_nao_derruba_a_abertura(monkeypatch):
    ds.PATH.write_text("{", encoding="utf-8")
    monkeypatch.setattr("os.replace", lambda *a, **k: (_ for _ in ()).throw(OSError("bloqueado")))
    assert ds.load().drivers == []
