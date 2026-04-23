from simulator.signals import CellReading, InverterReading, PackReading
from simulator.writer import to_line


def test_to_line_cell_reading_shape():
    r = CellReading(site="S1", pack_id="P1", module_id="M1", cell_id="C1",
                    voltage=3.75, temperature_c=24.1)
    line = to_line(r, ts_ns=1_700_000_000_000_000_000)
    assert line.startswith("cell_readings,")
    assert "site=S1" in line
    assert "pack_id=P1" in line
    assert "voltage=3.75" in line
    assert "temperature_c=24.1" in line
    assert line.endswith(" 1700000000000000000")


def test_to_line_escapes_special_chars_in_tags():
    r = PackReading(site="Site, 1", pack_id="pack=X", current_a=10.0, soc=0.5, soh=0.99)
    line = to_line(r, ts_ns=1)
    assert r"site=Site\,\ 1" in line
    assert r"pack_id=pack\=X" in line


def test_to_line_inverter():
    r = InverterReading(site="S1", power_kw=42.0)
    line = to_line(r, ts_ns=1)
    assert line == "inverter_readings,site=S1 power_kw=42.0 1"
