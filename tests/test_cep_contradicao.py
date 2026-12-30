"""CEP e endereço que se contradizem: vai para a revisão com a posição achada só como sugestão. Dados fictícios."""
import time

import pytest
from fastapi.testclient import TestClient

from app import addrmemory, geocode, jobs, main, riskzones
from app.localgeo import LocalGeocoder
from app.streetnames import house_number, neighbourhood_parts, parse_query
from test_ibge import folder_with_index, osm_street, row

client = TestClient(main.app)

ROWS = [
    # avenida longa em dois trechos: o começo e, a uns 11 km, o fim
    *[row("90000100", "AVENIDA", "", "LONGA", n, -30.02 - n / 1e5, -51.20) for n in (100, 150, 200)],
    row("90000100", "RUA", "", "VIZINHA", 5, -30.021, -51.201),
    *[row("90000900", "AVENIDA", "", "LONGA", n, -30.12, -51.20 + n / 1e7) for n in (9000, 9100, 9200)],
    # rua curta, num CEP só, com numeração que não começa no zero
    row("91000300", "RUA", "", "CURTA", 4300, -30.05, -51.15), row("91000300", "RUA", "", "CURTA", 4340, -30.0504, -51.15),
    # a mesma rua em dois CEPs vizinhos, de bairros diferentes; e uma homônima do outro lado da cidade
    row("92000100", "RUA", "", "DOS IPES", 100, -30.080, -51.180, bairro="CENTRO NOVO"),
    row("92000200", "RUA", "", "DOS IPES", 300, -30.082, -51.180, bairro="VILA VELHA"),
    row("92000300", "RUA", "", "DOS IPES", 800, -30.180, -51.120, bairro="LONGE"),
    # duas ruas de mesmo nome a 1,1 km uma da outra
    *[row("93000100", "RUA", "", "SETE", n, -30.06 - n / 1e6, -51.17, bairro="VILA UM") for n in (31, 33, 43)],
    row("93000200", "RUA", "", "SETE", 38, -30.070, -51.17, bairro="VILA DOIS"),
    row("93000200", "RUA", "", "SETE", 600, -30.070, -51.17, bairro="VILA DOIS"),
    # um CEP com dois núcleos afastados
    row("94000100", "RUA", "", "PARTIDA", 10, -30.04, -51.16), row("94000100", "RUA", "", "PARTIDA", 20, -30.08, -51.16),
]
STREETS = [osm_street("Rua Remota", ctr=(-30.12, -51.20))]


@pytest.fixture
def geo(tmp_path):
    return LocalGeocoder(folder_with_index(tmp_path, STREETS, ROWS))


def test_rua_achada_longe_do_cep_fica_em_duvida(geo):
    hit = geo.geocode("Rua Remota, 10", cep="90000100")
    assert (hit.lat, hit.precision) == (-30.12, "aproximado")
    assert hit.doubt == "o CEP fica a 11 km da rua achada: confira o endereço"
    # sem CEP ou com CEP fora da base, como antes
    assert geo.geocode("Rua Remota, 10").doubt == geo.geocode("Rua Remota, 10", cep="99999999").doubt == ""


def test_posicao_exata_longe_do_cep_continua_valendo(geo):
    hit = geo.geocode("Avenida Longa, 9000", cep="91000300")
    assert (hit.precision, hit.doubt) == ("exato", "")


def test_sem_base_do_ibge_nao_ha_duvida(tmp_path):
    hit = LocalGeocoder(folder_with_index(tmp_path, STREETS, rows=None)).geocode("Rua Remota, 10", cep="90000100")
    assert hit.lat == -30.12 and hit.doubt == ""


@pytest.mark.parametrize("numero, cep, duvida", [
    (5000, "90000100", True),      # a milhares de números do trecho
    (9000, "90000100", True),      # existe, mas no outro trecho
    (900, "90000100", False),      # longe, mas não o bastante
    (160, "90000100", False),
])
def test_numero_de_outro_trecho_da_avenida(geo, numero, cep, duvida):
    hit = geo.geocode(f"Avenida Longa, {numero}", cep=cep)
    assert hit.doubt == (f"o nº {numero} não foi achado no trecho deste CEP: confira o endereço" if duvida else "")
    assert hit.lat == pytest.approx(-30.0215, abs=0.001)


def test_numero_que_existe_longe_vai_para_a_revisao_mesmo_perto_na_numeracao(tmp_path):
    rows = ROWS + [row("90000900", "AVENIDA", "", "LONGA", 800, -30.119, -51.20)]
    hit = LocalGeocoder(folder_with_index(tmp_path, STREETS, rows)).geocode("Avenida Longa, 800", cep="90000100")
    assert "nº 800 não foi achado" in hit.doubt


def test_rua_curta_num_cep_so_nao_e_contradicao(geo):
    # não há outro trecho para onde ir: o ponto da rua serve, qualquer que seja o número
    hit = geo.geocode("Rua Curta, 15", cep="91000300")
    assert (hit.precision, hit.doubt) == ("aproximado", "")


def test_numero_exato_no_trecho_vizinho_vence_o_bairro_da_lista(geo):
    hit = geo.geocode("Rua dos Ipes, 300, Centro Novo", cep="92000100")
    assert (hit.lat, hit.side) == (-30.082, "numero")
    # a homônima longe dali não é usada: fica no trecho do CEP, em dúvida
    hit = geo.geocode("Rua dos Ipes, 800, Centro Novo", cep="92000100")
    assert hit.lat == -30.080 and "nº 800" in hit.doubt


@pytest.mark.parametrize("consulta", ["Rua Sete, 38, Vila Um", "Rua Sete, 38"])
def test_homonima_vizinha_nao_tira_a_entrega_do_cep(geo, consulta):
    # o CEP tem os vizinhos 33 e 43: o 38 exato, a 1,1 km, é de outra rua de mesmo nome
    hit = geo.geocode(consulta, cep="93000100")
    assert hit.lat == pytest.approx(-30.06, abs=0.0001) and (hit.precision, hit.doubt) == ("aproximado", "")


def test_exato_a_mais_de_300_m_sem_vizinhos_no_cep_fica_aproximado(geo):
    hit = geo.geocode("Rua Sete, 600, Vila Um", cep="93000100")
    assert hit.lat == pytest.approx(-30.06, abs=0.0001) and (hit.precision, hit.doubt) == ("aproximado", "")


def test_ponto_que_nao_veio_do_cep_diz_a_distancia(geo):
    hit = geo._ibge("Rua Curta, 1000", "91000300")
    assert hit.by_cep and hit.astray is None
    fora = geocode.Geo(-30.15, -51.15, "aproximado", "Porto Alegre", "", "")      # outra rua de mesmo nome, do OSM
    assert geo._doubt(fora, hit, "91000300").startswith("o CEP fica a 11 km")


def test_cep_com_trechos_afastados_tem_motivo_proprio(geo):
    assert geo.geocode("Rua Partida", cep="94000100").doubt == "este CEP tem trechos afastados: confira o número"


def test_numero_com_mais_de_cinco_algarismos_nao_e_cortado():
    assert house_number("7654321") is None and house_number("43210") == 43210 and house_number("77 B") == 77
    assert parse_query("Avenida Longa, 7654321, Centro") == ("Avenida Longa", None)
    assert neighbourhood_parts("Avenida Longa, 7654321, Centro") == ["Centro"]


# ------------------------------------------------------------------ revisão
@pytest.fixture
def lista(geo, monkeypatch):
    monkeypatch.setattr(geocode, "make_geocoder", lambda: geo)
    csv = ("nome;endereco;codigo\nAna Teste;Avenida Longa, 5000 - CEP 90000-100;AA1\n"
           "Bia Teste;Avenida Longa, 150 - CEP 90000-100;AA2\n").encode()
    jid = client.post("/api/upload", files={"file": ("l.csv", csv, "text/csv")}).json()["job_id"]
    for _ in range(100):
        j = client.get(f"/api/jobs/{jid}").json()
        if j["state"] in ("revisao", "erro"):
            break
        time.sleep(0.05)
    assert j["state"] == "revisao", j
    return jid


def _patch(jid, status=200, **body):
    r = client.patch(f"/api/jobs/{jid}/stops/0", json=body)
    assert r.status_code == status, r.text
    return r.json()


def test_vai_para_a_revisao_sem_posicao_e_com_aviso(lista):
    j = client.get(f"/api/jobs/{lista}").json()
    (s,) = j["review"]
    assert s["reason"] == "o nº 5000 não foi achado no trecho deste CEP: confira o endereço"
    assert (s["lat"], s["lon"], s["note"], s["suggested"]) == (None, None, "", True)
    assert j["counts"] == {"revisar": 1, "ok": 1}
    assert [n for n in j["report"]["notes"] if "não combinam" in n] == [
        "1 entrega em que o CEP e o endereço não combinam foi para a revisão."]


def test_aceitar_a_posicao(lista):
    addrmemory.set_enabled(True)
    s = _patch(lista, accept=True)
    assert (s["status"], s["precision"], s["suggested"]) == ("ok", "aproximado", False)
    assert s["lat"] == pytest.approx(-30.0215) and "aproximada" in s["reason"]
    assert addrmemory.count() == 0          # vale para hoje: a posição continua duvidosa
    _patch(lista, 400, accept=True)         # já aceita


def test_aceitar_sem_sugestao_e_recusado(lista):
    assert client.patch(f"/api/jobs/{lista}/stops/1", json={"accept": True}).status_code == 400


def _zona(lat, half):
    riskzones.save(riskzones.RiskZones(zones=[riskzones.RiskZone(name="Zona X", kind="area", poly=[
        (lat - half, -51.20 - half), (lat - half, -51.20 + half), (lat + half, -51.20 + half), (lat + half, -51.20 - half)])]))


def test_aceitar_passa_pelas_zonas_de_risco(lista):
    _zona(-30.0215, 0.005)
    assert _patch(lista, accept=True)["status"] == "risco"


def test_localizar_de_novo_nao_perde_a_posicao_aceita_na_divisa(lista):
    _zona(-30.0215 + 0.005, 0.005)
    s = _patch(lista, accept=True)
    assert s["status"] == "revisar" and s["risk"] and s["lat"] is not None
    client.post(f"/api/jobs/{lista}/regeocode")
    s = jobs.get(lista).stops[0]
    assert s.status == "revisar" and s.risk and s.lat is not None


def test_localizar_de_novo_mantem_a_sugestao(lista):
    client.post(f"/api/jobs/{lista}/regeocode")
    s = jobs.get(lista).stops[0].public()
    assert (s["status"], s["lat"], s["suggested"]) == ("revisar", None, True)


def test_corrigir_o_endereco_tira_a_duvida(lista):
    s = _patch(lista, address="Avenida Longa, 9000")        # sem o CEP errado
    assert (s["status"], s["precision"], s["suggested"]) == ("ok", "exato", False)


def test_endereco_corrigido_que_nao_existe_apaga_a_sugestao(lista):
    s = _patch(lista, address="Rua Que Nao Existe, 1")
    assert (s["status"], s["suggested"]) == ("revisar", False)
    s = _patch(lista, address="Rua X, 1, Canoas, RS")
    assert (s["status"], s["suggested"]) == ("revisar", False)


def test_coordenadas_apagam_a_sugestao(lista):
    s = _patch(lista, coords="-30.05, -51.19")
    assert (s["status"], s["lat"], s["suggested"]) == ("ok", -30.05, False)


def test_descartar_e_desfazer(lista):
    s = _patch(lista, discard=True)
    assert (s["status"], s["suggested"]) == ("descartado", False)
    _patch(lista, 400, accept=True)
    s = _patch(lista, restore=True)
    assert (s["status"], s["lat"], s["suggested"]) == ("revisar", None, True)
    assert "nº 5000" in s["reason"]
    assert _patch(lista, accept=True)["status"] == "ok"
    _patch(lista, discard=True)
    assert _patch(lista, restore=True)["status"] == "ok"
