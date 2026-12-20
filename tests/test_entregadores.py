import pytest
from app import driverstore as ds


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
