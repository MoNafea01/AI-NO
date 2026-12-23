import pytest
from pydantic import ValidationError

from app.api.schemas.request import NodeUpdate


def test_a_node_stays_on_the_canvas():
    node = NodeUpdate(location_x=1e9, location_y=-20_000)
    assert (node.location_x, node.location_y) == (10_000, -10_000)
    assert NodeUpdate(location_x=-320.5).location_x == -320.5
    with pytest.raises(ValidationError):
        NodeUpdate(location_x=float("nan"))
