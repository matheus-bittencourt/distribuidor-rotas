"""Base de endereços do IBGE (CNEFE) como fonte principal do geocodificador offline. Dados fictícios."""
import base64
import gzip
import json
import zipfile

import httpx
import pytest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import jobs, mapdata, updater
from app.extract import _to_stops
from app.geocode import geocode_stops
from app.ibge import IbgeIndex, build_index, read_cnefe
from app.localgeo import LocalGeocoder
from app.models import ExtractReport, RawEntry
from app.streetnames import core_key, find_cep, full_key
from scripts import build_mapdata

COLS = ["CEP", "DSC_LOCALIDADE", "NOM_TIPO_SEGLOGR", "NOM_TITULO_SEGLOGR", "NOM_SEGLOGR", "NUM_ENDERECO",
        "LATITUDE", "LONGITUDE", "NV_GEO_COORD"]


def row(cep, tipo, titulo, nome, num, lat, lon, bairro="BAIRRO UM", nivel=1):
    return dict(zip(COLS, [cep, bairro, tipo, titulo, nome, str(num), str(lat), str(lon), str(nivel)]))


ROWS = [
    # CEP 90000100: avenida de nome longo + um beco no mesmo CEP
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7000, -30.100, -51.170),
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7820, -30.1038, -51.1719),
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7820, -30.1040, -51.1719),   # apartamentos
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7820, -30.1042, -51.1719),
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7900, -30.105, -51.172),
    row("90000100", "BECO", "", "ESCURO", 12, -30.099, -51.169),
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 0, -30.2, -51.2),            # sem número: fora
    row("90000100", "AVENIDA", "PROFESSOR", "OTAVIO PRADO", 7840, -30.3, -51.3, nivel=6),  # setor: fora
    # duas ruas com o mesmo nome em bairros distantes
    row("91000200", "RUA", "", "DAS FIGUEIRAS", 50, -30.010, -51.150, bairro="NORTE ALTO"),
    row("92000300", "RUA", "", "DAS FIGUEIRAS", 50, -30.150, -51.220, bairro="SUL BAIXO"),
    # rua comum, para vizinhos do mesmo lado
    row("93000400", "RUA", "DOUTOR", "ALBERTO SEIXAS", 100, -30.050, -51.200),
    row("93000400", "RUA", "DOUTOR", "ALBERTO SEIXAS", 140, -30.0504, -51.2004),
    row("93000400", "RUA", "DOUTOR", "ALBERTO SEIXAS", 121, -30.0600, -51.2100),         # lado ímpar
]


def folder_with_index(tmp_path, streets=None, rows=ROWS):
    with gzip.open(tmp_path / "geoindex.json.gz", "wt", encoding="utf-8") as f:
        json.dump({"streets": streets or [], "bairros": []}, f)
    if rows is not None:
        with gzip.open(tmp_path / "ibge.json.gz", "wt", encoding="utf-8") as f:
            json.dump(build_index(rows, "2024-05-20"), f)
    return tmp_path


def osm_street(name, numbers=(), ctr=(-30.09, -51.16)):
    return {"n": name, "k": full_key(name), "c": core_key(name), "poa": True, "len": 9000, "ctr": list(ctr),
            "pts": [list(ctr)], "a": [list(n) for n in numbers]}


def test_find_cep():
    assert find_cep("RUA A, 1, PORTO ALEGRE/RS - CEP 90000-100") == "90000100"
    assert find_cep("Rua A, 1 - CEP: 90000100") == "90000100"
    assert find_cep("Rua A, 1, 90.000-100") == "90000100"
    assert find_cep("Rua A, 12345678") == ""            # número solto não é CEP


def test_read_cnefe_reads_csv_inside_zip_with_its_date(tmp_path):
    text = ";".join(COLS) + "\n" + ";".join(ROWS[0].values()) + "\n"
    z = tmp_path / "poa.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr(zipfile.ZipInfo("4314902_PORTO_ALEGRE.csv", (2024, 5, 20, 19, 54, 0)), text)
    rows, date = read_cnefe(z)
    assert date == "2024-05-20" and next(iter(rows))["NOM_SEGLOGR"] == "OTAVIO PRADO"
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("x.csv", "A;B\n1;2\n")
    with pytest.raises(ValueError):
        list(read_cnefe(bad)[0])


def test_build_index_merges_apartments_and_drops_coarse_and_numberless():
    idx = build_index(ROWS, "2024-05-20")
    assert idx["date"] == "2024-05-20" and idx["addresses"] == 9
    streets = {idx["streets"][g[0]]: g[2] for g in idx["ceps"]["90000100"]}
    nums = streets["AVENIDA PROFESSOR OTAVIO PRADO"]
    assert nums[0::3] == [7000, 7820, 7900]
    assert nums[4] == -30104000                              # mediana dos apartamentos


def test_exact_number_by_cep_and_by_name(tmp_path):
    g = IbgeIndex(folder_with_index(tmp_path))
    hit = g.lookup("Avenida Professor Otávio Prado", 7820, "90000100")
    assert (hit.kind, hit.lat, hit.lon, hit.by_cep_name) == ("numero", -30.104, -51.1719, False)
    assert g.lookup("Av. Prof. Otávio Prado", 7820, "").kind == "numero"            # sem CEP
    assert g.lookup("Rua Dr. Alberto Seixas", 100, "99999999").kind == "numero"     # CEP que não existe
    assert g.lookup("Rua Dr. Alberto Seixas", 100, "90000100").kind == "numero"     # CEP de outra rua: ignorado


def test_truncated_name_needs_cep_and_a_single_street_with_the_number(tmp_path):
    g = IbgeIndex(folder_with_index(tmp_path))
    hit = g.lookup("AVENIDA PROFESSOR", 7820, "90000100")
    assert hit.kind == "numero" and hit.by_cep_name and hit.name == "AVENIDA PROFESSOR OTAVIO PRADO"
    assert g.lookup("AVENIDA PROFESSOR", 7820, "") is None
    assert g.lookup("AVENIDA PROFESSOR", 12, "90000100") is None       # o 12 é do beco, não da avenida
    two = ROWS + [row("90000100", "AVENIDA", "PROFESSOR", "ZECA LIMA", 7820, -30.2, -51.2)]
    other = tmp_path / "two"
    other.mkdir()
    assert IbgeIndex(folder_with_index(other, rows=two)).lookup("AVENIDA PROFESSOR", 7820, "90000100") is None


def test_homonym_streets_need_cep_or_neighbourhood(tmp_path):
    g = IbgeIndex(folder_with_index(tmp_path))
    assert g.lookup("Rua das Figueiras", 50, "") is None
    assert g.lookup("Rua das Figueiras", 50, "92000300").lat == -30.15
    assert g.lookup("Rua das Figueiras", 50, "", "Norte Alto").lat == -30.01


def test_same_side_neighbours_then_near_then_street(tmp_path):
    g = IbgeIndex(folder_with_index(tmp_path))
    mid = g.lookup("Rua Alberto Seixas", 120, "93000400")
    assert mid.kind == "lado" and mid.lat == pytest.approx(-30.0502)      # entre 100 e 140, ignora o 121
    assert g.lookup("Rua Alberto Seixas", 160, "93000400").kind == "lado"  # 20 adiante, mesmo lado
    assert g.lookup("Rua Alberto Seixas", 300, "93000400").kind == "perto"
    assert g.lookup("Rua Alberto Seixas", 5000, "93000400").kind == "rua"
    assert g.lookup("Rua Alberto Seixas", None, "93000400").kind == "rua"


def test_local_geocoder_uses_ibge_first_and_works_without_it(tmp_path):
    streets = [osm_street("Avenida Professor Otávio Prado", [(7820, -30.1111, -51.1811)])]
    g = LocalGeocoder(folder_with_index(tmp_path, streets))
    q = "AVENIDA PROFESSOR OTAVIO PRADO, 7820, CASCATA, PORTO ALEGRE/RS"
    hit = g.geocode(q, cep="90000100")
    assert (hit.lat, hit.precision, hit.side, hit.note) == (-30.104, "exato", "numero", "")
    other = tmp_path / "semibge"
    other.mkdir()
    assert LocalGeocoder(folder_with_index(other, streets, rows=None)).geocode(q, cep="90000100").lat == -30.1111


def test_order_between_ibge_and_osm(tmp_path):
    streets = [osm_street("Rua Doutor Alberto Seixas", [(120, -30.0503, -51.2003), (900, -30.058, -51.208)]),
               osm_street("Rua Só no Mapa", [(10, -30.04, -51.19)])]
    g = LocalGeocoder(folder_with_index(tmp_path, streets))
    # o número exato do OSM vale mais que o vizinho do IBGE
    assert g.geocode("Rua Alberto Seixas, 120", cep="93000400").lat == -30.0503
    # vizinho do mesmo lado no IBGE
    assert g.geocode("Rua Alberto Seixas, 160", cep="93000400").side == "lado"
    # número longe de tudo no IBGE: o OSM, que o tem, vale
    assert g.geocode("Rua Alberto Seixas, 900", cep="93000400").lat == -30.058
    # rua que o IBGE não tem
    assert g.geocode("Rua Só no Mapa, 10").lat == -30.04
    # nenhum dos dois tem o número: ponto aproximado do trecho do CEP, não o meio da rua no OSM
    far = g.geocode("Rua Alberto Seixas, 5000", cep="93000400")
    assert far.precision == "aproximado" and far.lat == pytest.approx(-30.0504, abs=0.001)
    assert g.geocode("Rua Alberto Seixas, 100, Canoas, RS", wide=True).lat != -30.05     # outra cidade


def test_stops_carry_cep_and_flag_the_cep_match(tmp_path):
    rep = ExtractReport()
    stop = _to_stops([RawEntry("Fulano de Teste", "AVENIDA PROFESSOR, 7820, CASCATA, PORTO ALEGRE/RS - CEP 90000-100")],
                     rep)[0]
    assert stop.cep == "90000100" and "CEP" not in stop.query
    geocode_stops([stop], geocoder=LocalGeocoder(folder_with_index(tmp_path)))
    assert (stop.status, stop.lat, stop.precision) == ("ok", -30.104, "exato")
    assert stop.note == "localizada pelo CEP: AVENIDA PROFESSOR OTAVIO PRADO (confira o nome da rua)"
    assert stop.public()["note"] == stop.note


def test_same_query_with_different_cep_is_searched_twice(tmp_path):
    rep = ExtractReport()
    stops = _to_stops([RawEntry("A", "Rua das Figueiras, 50 - CEP 91000-200"),
                       RawEntry("B", "Rua das Figueiras, 50 - CEP 92000-300")], rep)
    geocode_stops(stops, geocoder=LocalGeocoder(folder_with_index(tmp_path)))
    assert [s.lat for s in stops] == [-30.01, -30.15]


def _zip(path, rows):
    text = ";".join(COLS) + "\n" + "".join(";".join(r.values()) + "\n" for r in rows)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("4314902_PORTO_ALEGRE.csv", (2024, 5, 20, 19, 54, 0)), text)
    return path


def test_map_builder_writes_the_ibge_index_and_refuses_a_short_file(tmp_path):
    z = _zip(tmp_path / "poa.zip", ROWS)
    out = tmp_path / "out"
    out.mkdir()
    info = build_mapdata.build_ibge(z, out, minimum=5)
    assert info == {"date": "2024-05-20", "addresses": 9, "streets": 4, "source": "IBGE, CNEFE – Censo 2022"}
    assert IbgeIndex(out).date == "2024-05-20"
    with pytest.raises(SystemExit):
        build_mapdata.build_ibge(z, out)                      # arquivo curto demais: não publica


@pytest.mark.parametrize("installed, manifest, expected", [
    ({"version": "2026.02.01"}, {"version": "2026.02.01", "ibge": "2024-05-20"}, "available"),   # faltava a base
    ({"version": "2026.02.01", "ibge": {"date": "2024-05-20"}}, {"version": "2026.02.01", "ibge": "2025-01-10"}, "available"),
    ({"version": "2026.02.01", "ibge": {"date": "2024-05-20"}}, {"version": "2026.02.01", "ibge": "2024-05-20"}, "current"),
    ({"version": "2026.03.01"}, {"version": "2026.02.01", "ibge": "2024-05-20"}, "current"),      # nunca volta o mapa
])
def test_update_check_also_follows_the_ibge_base(monkeypatch, installed, manifest, expected):
    k = Ed25519PrivateKey.generate()
    pub = base64.b64encode(k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()
    raw = json.dumps(manifest | {"size": 10, "sha256": "", "url": "https://github.com/x"}).encode()
    files = {"manifest.json": raw, "manifest.sig": base64.b64encode(k.sign(raw))}
    transport = httpx.MockTransport(lambda q: httpx.Response(200, content=files[q.url.path.rsplit("/", 1)[1]]))
    monkeypatch.setattr(updater, "_client", lambda: httpx.Client(transport=transport))
    monkeypatch.setattr(updater, "PUBLIC_KEY_B64", pub)
    monkeypatch.setattr(updater, "prefs", lambda: {"verificar_mapa": True})
    monkeypatch.setattr(jobs, "count", lambda: 0)
    monkeypatch.setattr(mapdata, "info", lambda: installed)
    updater._state.clear()
    updater._state["state"] = "idle"
    out = updater.check()
    assert out["state"] == expected and out["ibge"] == manifest["ibge"]
    updater._state.clear()
    updater._state["state"] = "idle"
