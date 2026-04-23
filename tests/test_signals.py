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
