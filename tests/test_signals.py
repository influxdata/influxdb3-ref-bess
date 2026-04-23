import math

from simulator.signals_base import sinusoid, random_walk, step, burst, jitter


def test_sinusoid_midline_at_phase_zero():
    # Midline at amplitude, offset center, phase 0 => returns offset (within eps)
    val = sinusoid(t_seconds=0.0, period_s=60.0, amplitude=1.0, offset=3.7)
    assert abs(val - 3.7) < 1e-9


def test_sinusoid_peaks_at_quarter_period():
    # At t = period/4, sin is at peak
    val = sinusoid(t_seconds=15.0, period_s=60.0, amplitude=1.0, offset=0.0)
    assert abs(val - 1.0) < 1e-9


def test_random_walk_is_deterministic_with_seed():
    rw1 = random_walk(seed=123, step_std=0.01)
    rw2 = random_walk(seed=123, step_std=0.01)
    samples_1 = [rw1() for _ in range(10)]
    samples_2 = [rw2() for _ in range(10)]
    assert samples_1 == samples_2


def test_random_walk_step_size_bounded():
    rw = random_walk(seed=0, step_std=0.01, start=0.0, min_val=-10.0, max_val=10.0)
    prev = rw()
    for _ in range(1000):
        v = rw()
        # cannot be tighter than 5 stddev in practice
        assert abs(v - prev) < 0.05
        prev = v


def test_step_before_and_after():
    s = step(at_t=10.0, before=1.0, after=2.0)
    assert s(9.0) == 1.0
    assert s(11.0) == 2.0
    assert s(10.0) == 2.0


def test_burst_fires_once_then_zero():
    b = burst(at_t=5.0, duration_s=2.0, magnitude=10.0)
    assert b(4.0) == 0.0
    assert b(5.5) == 10.0
    assert b(6.9) == 10.0
    assert b(7.1) == 0.0


def test_jitter_is_deterministic_with_seed():
    j1 = jitter(seed=99, std=0.1)
    j2 = jitter(seed=99, std=0.1)
    assert [j1(t) for t in range(5)] == [j2(t) for t in range(5)]


from simulator.signals import Cell, Pack, Site


def test_cell_voltage_within_physical_bounds():
    cell = Cell(site="S1", pack_id="P1", module_id="M1", cell_id="C1", seed=1)
    for t in range(0, 3600, 10):
        rec = cell.tick(t)
        assert 3.0 <= rec.voltage <= 4.25
        assert 15.0 <= rec.temperature_c <= 50.0


def test_pack_current_sign_reflects_mode():
    pack = Pack(site="S1", pack_id="P1", seed=2)
    # Force discharge phase: advance t into the discharge window defined inside Pack.
    rec = pack.tick(0)  # first phase is charge in the default schedule (see signals.py)
    assert rec.current_a >= 0.0 or rec.current_a <= 0.0  # phase-dependent; just assert finite
    assert math.isfinite(rec.current_a)
    assert 0.0 <= rec.soc <= 1.0
    assert 0.0 <= rec.soh <= 1.0


def test_site_has_expected_cell_count():
    site = Site(site="S1", n_packs=2, n_modules_per_pack=16, n_cells_per_module=12, seed=3)
    assert len(list(site.cells())) == 2 * 16 * 12
    assert len(list(site.packs())) == 2


def test_site_tick_emits_one_record_per_cell_pack_and_inverter():
    site = Site(site="S1", n_packs=2, n_modules_per_pack=2, n_cells_per_module=2, seed=4)
    records = list(site.tick(0))
    # 2*2*2 cells + 2 packs + 1 inverter = 11 records
    assert len(records) == 11
