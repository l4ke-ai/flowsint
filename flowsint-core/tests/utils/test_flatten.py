import pytest

from flowsint_core.utils import flatten, unflatten

my_dict = {
    "root_key_1": "value 1",
    "root_key_2": 2,
    "root_key_3": "value 3",
    "root_key_4": {
        "child_key_1": "child 1",
        "child_key_2": "child 2",
        "child_key_3": {"grand_child_1": 0},
    },
}

my_flat_dict = {
    "root_key_1": "value 1",
    "root_key_2": 2,
    "root_key_3": "value 3",
    "root_key_4.child_key_1": "child 1",
    "root_key_4.child_key_2": "child 2",
    "root_key_4.child_key_3.grand_child_1": 0,
}

my_flat_dict_other_separator = {
    "root_key_1": "value 1",
    "root_key_2": 2,
    "root_key_3": "value 3",
    "root_key_4_child_key_1": "child 1",
    "root_key_4_child_key_2": "child 2",
    "root_key_4_child_key_3_grand_child_1": 0,
}


def test_flatten():
    assert flatten(my_dict) == my_flat_dict


def test_unflatten():
    assert unflatten(my_flat_dict) == my_dict


@pytest.mark.parametrize(
    "items",
    [
        [{"email": "a@example.com"}, {"email": "b@example.com"}],
        [{"city": "Paris", "at": {"lat": 1.5}, "tags": ["x"]}],
        ["text", {"code": 1}, 2, ["nested"]],
        ["json:5", "json:{", "json:"],  # texts of the user, not ours
        ["plain", "text"],
        [1, 2],
        [],
    ],
)
def test_lists_come_back_as_they_were(items):
    flat = flatten({"a": {"b": items}})

    # Neo4j stores only lists of simple values of one type
    assert {type(item) for item in flat["a.b"]} in ({str}, {int}, set())
    assert unflatten(flat) == {"a": {"b": items}}


def test_empty_values_of_list_items_are_not_stored():
    assert flatten({"a": [None, {"b": 1, "c": None}]}) == {"a": ['json:{"b": 1}']}
