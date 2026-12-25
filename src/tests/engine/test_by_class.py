"""How a model does with each class."""

import numpy as np

from app.engine.model.evaluator import by_class


def test_how_many_of_each_class_are_right():
    y = np.array([0, 0, 0, 1, 2])
    found = by_class(y, np.array([0, 1, 1, 1, 0]), ["glass", "paper", "metal"])
    assert found == {
        "classes": 3,
        "groups": [
            {"answer": "metal", "total": 1, "right": 0, "instead": [["glass", 1]]},
            {"answer": "glass", "total": 3, "right": 1, "instead": [["paper", 2]]},
            {"answer": "paper", "total": 1, "right": 1, "instead": []},
        ],
    }
    # A network gives probabilities, and targets can be one-hot.
    assert by_class(np.eye(3)[y], np.eye(3)[[0, 1, 1, 1, 0]], ["glass", "paper", "metal"]) == found


def test_classes_in_other_forms():
    def answers(*args):
        return [(g["answer"], g["right"], g["total"]) for g in by_class(*args)["groups"]]

    assert answers(np.array([[0.0], [1.0]]), np.array([[0.2], [0.4]])) == [("1", 0, 1), ("0", 1, 1)]
    assert answers(np.array(["a", "b"], object), np.array(["a", "a"])) == [("b", 0, 1), ("a", 1, 1)]
    assert answers(np.array([7, 1]), np.array([7, 1]), ["x", "y"]) == [("7", 1, 1), ("y", 1, 1)]
    many = by_class(np.arange(200), np.arange(200))
    assert many["classes"] == 200 and len(many["groups"]) == 50
