"""Fingerprints of what a model was trained on."""

import numpy as np
import pandas as pd

from app.engine import seen
from app.engine.other.train_test_split import is_random


def test_a_row_is_the_same_wherever_it_comes_from():
    table = np.array([[5, -0.0], [1.5, np.nan]])
    marks = seen.of_table(table).tolist()
    assert marks == [seen.of_row(["5", 0]), seen.of_row([1.5, None])]
    assert marks == seen.of_table(table.astype(object)).tolist()
    assert seen.of_table(np.array([5, 1])).tolist() == [seen.of_row([5.0]), seen.of_row([1])]
    mixed = pd.DataFrame({"a": ["red", None], "b": [1, 2]}).values
    assert seen.of_table(mixed).tolist() == [seen.of_row(["red", 1.0]), seen.of_row([None, "2"])]
    assert len({*marks, seen.of_row([0, 5]), seen.of_row(["red", 5]), seen.of_row([5, "red"])}) == 5
    assert seen.of_table(np.zeros((2, 8, 8, 3))) is None
    assert seen.among([9, 2, 3], np.array([2, 5, 9], np.uint64)).tolist() == [True, True, False]
    assert not seen.among([9], np.array([], np.uint64)).any()


def test_a_split_that_cannot_be_found_again():
    assert not is_random({}) and not is_random({"random_state": 0})
    assert is_random({"random_state": None})
    assert not is_random({"random_state": None, "shuffle": False})
