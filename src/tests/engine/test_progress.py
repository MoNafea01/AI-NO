"""Which epochs of a training are shown."""

from app.engine.progress import MOST_EPOCHS, epochs_shown


def test_a_short_training_is_shown_whole():
    history = [{"loss": i} for i in range(MOST_EPOCHS)]
    assert epochs_shown(history) == {"at": list(range(1, MOST_EPOCHS + 1)), "epochs": history}
    assert epochs_shown([]) == {"at": [], "epochs": []}


def test_a_long_one_is_shown_evenly_from_its_first_epoch_to_its_last():
    for length in (MOST_EPOCHS + 1, 200, 1000):
        shown = epochs_shown([{"loss": i} for i in range(length)])
        at = shown["at"]
        assert (at[0], at[-1], len(set(at))) == (1, length, MOST_EPOCHS)
        assert [e["loss"] + 1 for e in shown["epochs"]] == at
        steps = [b - a for a, b in zip(at, at[1:], strict=False)]
        assert max(steps) - min(steps) <= 1
