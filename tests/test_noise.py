import numpy as np
from hwynoise import noise


def test_emission_published_values_at_55_mph():
    assert np.allclose([noise.emission(k, 55) for k in noise.REMEL], [73.8, 79.9, 84.0], atol=0.06)


def test_line_source_matches_formula():
    m, f = noise.self_check()
    assert abs(m - f) < 0.1


def test_shielding_takes_larger_reduction():
    assert noise.shielded(70.0, 64.0, 3.0) == 64.0
    assert noise.shielded(70.0, 69.0, 3.0) == 67.0
    assert list(noise.row_db([0, 1, 2, 9])) == [0, 3, 4.5, 10]
