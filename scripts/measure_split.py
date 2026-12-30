"""Mede a divisão de um dia grande: 1500 entregas fictícias (semente fixa), 11 motos e 3 zonas, pela API.

Uso:  python scripts/measure_split.py [pasta do app]      (padrão: a deste projeto; serve para comparar com outra)

Usa o pacote de mapa instalado (pasta "mapa" ou MAPDATA_DIR); sem ele, as distâncias são em linha reta. Nada sai do
computador, e zonas, entregadores e demais arquivos do app ficam numa pasta temporária (o data/ não é tocado).
"""
from __future__ import annotations

import atexit
import os
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="medicao-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
# o geocodificador de teste dá qualquer posição; as de verdade são postas à mão, logo abaixo
os.environ.update(GEOCODER="fake", GEOCACHE=str(TMP / "geocache.csv"), MATRIX="local", LLM_PROVIDER="none",
                  OFFLINE="1", VIACEP="0")
sys.path.insert(0, str(Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parents[1]).resolve()))

from fastapi.testclient import TestClient  # noqa: E402

from app import addrmemory, driverstore, kmlog, main, mapdata, netguard, riskzones, templates, zonestore  # noqa: E402

for module in (addrmemory, driverstore, kmlog, riskzones, templates, zonestore):
    module.PATH = TMP / module.PATH.name
netguard.install()

DELIVERIES, ADDRESSES, MOTOS = 1500, 1000, 11


def rectangle(south, north, west=-51.17, east=-51.13):
    return [(south, west), (south, east), (north, east), (north, west)]


# cinco motos em zona e seis livres
ZONES = [{"name": "Zona 1", "polygon": rectangle(-30.03, -30.00), "drivers": [0, 1]},
         {"name": "Zona 2", "polygon": rectangle(-30.07, -30.04), "drivers": [2]},
         {"name": "Zona 3", "polygon": rectangle(-30.10, -30.07), "drivers": [3, 4]}]


def wait(client, jid, states, pause):
    while (job := client.get(f"/api/jobs/{jid}").json())["state"] not in states:
        if job["state"] == "erro":
            sys.exit(f"Erro: {job['error']}")
        time.sleep(pause)


def span(values):
    return f"{min(values):g} a {max(values):g}"


def hours(minutes):
    return f"{int(minutes) // 60}h{int(minutes) % 60:02d}"


def run():
    rng = random.Random(1)
    points = [(rng.uniform(-30.10, -30.00), rng.uniform(-51.23, -51.13)) for _ in range(ADDRESSES)]
    which = list(range(ADDRESSES)) + [rng.randrange(ADDRESSES) for _ in range(DELIVERIES - ADDRESSES)]
    rows = "".join(f"Rua Ficticia {a}, {a + 1};Pessoa {i};T{i}\n" for i, a in enumerate(which))

    client = TestClient(main.app)
    csv = ("ENDEREÇO;NOME;COD_RASTREIO\n" + rows).encode()
    jid = client.post("/api/upload", files={"file": ("lista.csv", csv, "text/csv")}).json()["job_id"]
    wait(client, jid, ("revisao",), 0.2)
    for stop, a in zip(main._job(jid).stops, which):
        stop.lat, stop.lon, stop.status = *points[a], "ok"

    # o que a tela envia com "Carga parecida"
    body = {"depot": {"lat": -30.0270, "lon": -51.2040}, "drivers": [{"label": f"Moto {i + 1}"} for i in range(MOTOS)],
            "zones": ZONES, "balance": 1, "balance_by": "km", "km_tolerance": 0.15, "zone_weight": 0.1}
    start = time.perf_counter()
    answer = client.post(f"/api/jobs/{jid}/solve", json=body)
    if answer.status_code != 200:
        sys.exit(f"Erro: {answer.text}")
    wait(client, jid, ("pronto",), 0.2)
    elapsed = time.perf_counter() - start
    result = client.get(f"/api/jobs/{jid}/result").json()

    info = mapdata.info()
    motos = [d for d in result["drivers"] if d["mode"] == "moto"]
    print(f"Distâncias: {result['matrix']}" + (f" (mapa {info['version']})" if info else " (sem pacote de mapa)"))
    print(f"Entregas: {result['deliveries']} em {result['visits']} paradas")
    print(f"Tempo de cálculo: {elapsed:.1f} s")
    print(f"Km total: {sum(d['km'] for d in result['drivers']):.0f}")
    print(f"Faixa de km das motos: {span([d['km'] for d in motos])}")
    print(f"Faixa de tempo das motos: {hours(min(d['total_min'] for d in motos))} a "
          f"{hours(max(d['total_min'] for d in motos))}")
    if "out_of_band" in result:
        print(f"Fora da faixa de km: {', '.join(result['out_of_band']) or 'nenhuma'}")
    for d in result["drivers"]:
        split = f" ({d['zone_deliveries']} da zona + {d['rest_deliveries']} do restante)" if d.get("group") and "zone_deliveries" in d else ""
        print(f"  {d['route']:>2}  {d['label']:<14} {d['group'] or '-':<8} {d['deliveries']:>4} entregas{split}"
              f"  {d['km']:6.1f} km  {hours(d['total_min'])}")


if __name__ == "__main__":
    run()
