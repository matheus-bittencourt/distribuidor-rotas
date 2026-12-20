import os
import sys
from pathlib import Path

os.environ["GEOCODER"] = "fake"
os.environ["MATRIX"] = "haversine"
os.environ["LLM_PROVIDER"] = "none"
os.environ["OFFLINE"] = "0"                       # o bloqueio de rede é testado à parte (test_offline.py)
os.environ["MAPDATA_DIR"] = str(Path(__file__).resolve().parent / "_sem_mapa")   # nenhum pacote real
os.environ.pop("ANTHROPIC_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def _isolated_templates(tmp_path, monkeypatch):
    """Cada teste usa seu próprio arquivo de modelos salvos."""
    from app import templates

    monkeypatch.setattr(templates, "PATH", tmp_path / "templates.json")


@pytest.fixture(autouse=True)
def _isolated_zones(tmp_path, monkeypatch):
    """Cada teste usa seu próprio arquivo de zonas salvas (nunca o data/zonas.json de verdade)."""
    from app import zonestore

    monkeypatch.setattr(zonestore, "PATH", tmp_path / "zonas.json")


@pytest.fixture(autouse=True)
def _isolated_address_memory(tmp_path, monkeypatch):
    """Cada teste usa a sua memória de endereços (nunca o data/enderecos.json de verdade)."""
    from app import addrmemory

    monkeypatch.setattr(addrmemory, "PATH", tmp_path / "enderecos.json")


@pytest.fixture(autouse=True)
def _isolated_risk_zones(tmp_path, monkeypatch):
    """Cada teste usa seu próprio arquivo de zonas de risco (nunca o data/zonas-risco.json de verdade)."""
    from app import riskzones

    monkeypatch.setattr(riskzones, "PATH", tmp_path / "zonas-risco.json")


@pytest.fixture(autouse=True)
def _isolated_drivers(tmp_path, monkeypatch):
    """Cada teste usa seu próprio cadastro de entregadores (nunca o data/entregadores.json de verdade)."""
    from app import driverstore

    monkeypatch.setattr(driverstore, "PATH", tmp_path / "entregadores.json")


@pytest.fixture(autouse=True)
def _isolated_km(tmp_path, monkeypatch):
    """Cada teste usa seu próprio histórico de km (nunca o data/km.json de verdade)."""
    from app import kmlog

    monkeypatch.setattr(kmlog, "PATH", tmp_path / "km.json")
