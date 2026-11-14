"""VK enrichers against a fake VK API and a mocked graph. No token needed."""

import asyncio
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.graph import GraphSerializer
from flowsint_enrichers import ENRICHER_REGISTRY
from flowsint_enrichers.social.vk_base import vk_ref_from_text
from flowsint_types import SocialAccount

from .vk_fakes import FakeVk, err, make_client, resolve_by_name, user, users_by_ref

PUBLIC = user(
    101,
    screen_name="test_user",
    city={"id": 1, "title": "Тестоград"},
    bdate="1.2.1990",
    status="статус",
)
CLOSED = user(102, screen_name="closed_user", is_closed=True, can_access_closed=False)
DELETED = user(103, "DELETED", "", deactivated="deleted")


def graph(existing: Optional[List[Dict[str, Any]]] = None) -> MagicMock:
    g = MagicMock()
    g.query.return_value = list(existing or [])
    return g


def enricher(name: str, fake: Any, g: Optional[MagicMock] = None):
    return ENRICHER_REGISTRY.get_enricher(
        name,
        sketch_id="sketch",
        scan_id="scan",
        graph_service=g if g is not None else graph(),
        client=make_client(fake),
    )


def stored(entity):
    """Round-trip through the Neo4j serializer, as the enricher task does."""
    flat = GraphSerializer.flowsint_type_to_neo4j_dict(entity)
    return GraphSerializer.neo4j_dict_to_graph_node({"id": "1", "data": flat})


def written(g: MagicMock) -> List[SocialAccount]:
    return [
        c.kwargs["node_obj"]
        for c in g.create_node_from_flowsint_type.call_args_list
        if isinstance(c.kwargs["node_obj"], SocialAccount)
    ]


def edges(g: MagicMock) -> List[tuple]:
    return [
        (
            c.kwargs["from_obj"].nodeLabel,
            c.kwargs["rel_label"],
            c.kwargs["to_obj"].nodeLabel,
        )
        for c in g.create_relationship.call_args_list
    ]


def run(e, values):
    return asyncio.run(e.execute(values))


@pytest.mark.parametrize(
    "text,ref",
    [
        ("https://vk.com/id123456", "123456"),
        ("vk.com/id123456", "123456"),
        ("https://m.vk.com/example_user/", "example_user"),
        ("https://vk.ru/example_user?w=wall", "example_user"),
        ("123456", "123456"),
        ("@example_user", "example_user"),
        ("https://t.me/example_user", None),
        ("", None),
    ],
)
def test_vk_ref_from_text(text, ref):
    assert vk_ref_from_text(text) == ref


# --------------------------------------------------------------- socialaccount_to_vk


def himera_vk_node(url: str, handle: str) -> SocialAccount:
    """A VK SocialAccount as Himera Import stores it (label kept by the graph)."""
    node = stored(
        SocialAccount(
            nodeLabel=f"{url} (не подтверждено)",
            username=handle,
            platform="vk",
            profile_url=url,
        )
    )
    return node.nodeProperties


def test_socialaccount_from_himera_url_enriches_same_node():
    fake = FakeVk({"users.get": users_by_ref([PUBLIC])})
    g = graph()
    node = himera_vk_node("https://vk.com/id101", "id101")
    out = run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()])

    assert len(out) == 1
    acc = written(g)[0]
    assert acc.nodeLabel == "https://vk.com/id101 (не подтверждено)"
    assert acc.display_name == "Тест Тестов"
    assert acc.username.value == "test_user"
    assert acc.location == "Тестоград"
    assert acc.bio == "статус"
    assert acc.is_private is False
    extra = acc.model_extra
    assert extra["vk_id"] == 101
    assert extra["birth_date"] == "1.2.1990"
    assert extra["source"] == "vk"
    assert extra["fetched_at"]
    assert acc.profile_url == "https://vk.com/id101"
    assert fake.calls[0]["user_ids"] == "101"


def test_socialaccount_by_screen_name_url():
    fake = FakeVk({"users.get": users_by_ref([PUBLIC])})
    g = graph()
    node = himera_vk_node("https://vk.com/test_user", "test_user")
    run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()])
    assert written(g)[0].model_extra["vk_id"] == 101


def test_screen_name_changed_resolved_by_stored_vk_id():
    renamed = dict(PUBLIC, screen_name="new_name")
    fake = FakeVk({"users.get": users_by_ref([renamed])})
    g = graph()
    node = SocialAccount(
        nodeLabel="Тест Тестов (VK id101)",
        username="test_user",
        platform="vk",
        profile_url="https://vk.com/test_user",
        vk_id=101,
    )
    run(
        enricher("socialaccount_to_vk", fake, g),
        [stored(node).nodeProperties.model_dump()],
    )
    acc = written(g)[0]
    assert acc.nodeLabel == "Тест Тестов (VK id101)"
    assert acc.username.value == "new_name"
    assert fake.calls[0]["user_ids"] == "101"


def test_closed_page_keeps_public_minimum():
    fake = FakeVk({"users.get": users_by_ref([CLOSED])})
    g = graph()
    node = himera_vk_node("https://vk.com/closed_user", "closed_user")
    run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()])
    acc = written(g)[0]
    assert acc.is_private is True
    assert acc.location is None and "birth_date" not in acc.model_extra


@pytest.mark.parametrize(
    "u",
    [
        DELETED,
        # A live page closed to apps is reported to a service key as banned.
        user(104, "Blocked user", "", deactivated="banned", bdate="1.2.1990"),
    ],
)
def test_deactivated_flag_kept_raw_without_placeholder_name(u):
    fake = FakeVk({"users.get": users_by_ref([u])})
    g = graph([{"label": f"Тест Тестов (VK id{u['id']})", "match_status": None}])
    node = himera_vk_node(f"https://vk.com/id{u['id']}", f"id{u['id']}")
    run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()])
    acc = written(g)[0]
    assert acc.model_extra["vk_deactivated"] == u["deactivated"]
    assert acc.is_suspended is None  # API flag, not proof the page is blocked
    assert acc.display_name is None  # never "DELETED" / "Blocked user"
    assert acc.nodeLabel == f"https://vk.com/id{u['id']} (не подтверждено)"


def test_new_node_for_deactivated_page_has_neutral_label():
    from flowsint_enrichers.social.vk_base import VkEnricherBase
    from flowsint_enrichers.social.vk_client import VkProfile

    e = enricher("username_to_vk", FakeVk({}))
    assert isinstance(e, VkEnricherBase)
    p = VkProfile(
        vk_id=5, first_name="Blocked user", last_name="", deactivated="banned"
    )
    assert e.to_account(p, None).nodeLabel == "VK id5"


def test_profile_not_found_is_not_an_error():
    fake = FakeVk({"users.get": users_by_ref([])})
    g = graph()
    node = himera_vk_node("https://vk.com/no_such_user", "no_such_user")
    assert run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()]) == []
    assert written(g) == []


def test_non_vk_account_skipped_without_api_call():
    fake = FakeVk({})
    node = SocialAccount(
        username="x", platform="github", profile_url="https://github.com/x"
    )
    assert run(enricher("socialaccount_to_vk", fake), [node.model_dump()]) == []
    assert fake.calls == []


def test_auth_error_stops_batch():
    fake = FakeVk({"users.get": lambda b: err(5, "User authorization failed")})
    nodes = [
        himera_vk_node("https://vk.com/id101", "id101").model_dump(),
        himera_vk_node("https://vk.com/id102", "id102").model_dump(),
    ]
    assert run(enricher("socialaccount_to_vk", fake), nodes) == []
    assert len(fake.calls) == 1


def test_repeat_enrichment_writes_same_node():
    fake = FakeVk({"users.get": users_by_ref([PUBLIC])})
    g = graph()
    node = himera_vk_node("https://vk.com/id101", "id101").model_dump()
    e = enricher("socialaccount_to_vk", fake, g)
    run(e, [node])
    run(e, [node])
    labels = {a.nodeLabel for a in written(g)}
    assert labels == {"https://vk.com/id101 (не подтверждено)"}


def test_neo4j_write_error_is_logged_not_raised():
    fake = FakeVk({"users.get": users_by_ref([PUBLIC])})
    g = graph()
    g.create_node_from_flowsint_type.side_effect = RuntimeError("neo4j down")
    node = himera_vk_node("https://vk.com/id101", "id101")
    out = run(enricher("socialaccount_to_vk", fake, g), [node.model_dump()])
    assert len(out) == 1  # fetched data still returned to the scan result


def test_missing_token_logs_and_returns_empty(monkeypatch):
    monkeypatch.delenv("VK_ACCESS_TOKEN", raising=False)
    e = ENRICHER_REGISTRY.get_enricher(
        "socialaccount_to_vk", sketch_id="s", scan_id="t", graph_service=graph()
    )
    node = himera_vk_node("https://vk.com/id101", "id101")
    assert run(e, [node.model_dump()]) == []


def test_token_taken_from_vault():
    vault = MagicMock()
    vault.get_secret.side_effect = lambda name: (
        "vault-token" if name == "VK_ACCESS_TOKEN" else None
    )
    e = ENRICHER_REGISTRY.get_enricher(
        "socialaccount_to_vk",
        sketch_id="s",
        scan_id="t",
        vault=vault,
        graph_service=graph(),
    )
    asyncio.run(e.async_init())
    assert e.vk_client() is not None


# --------------------------------------------------------------------- username_to_vk


def username_node(value: str, label: Optional[str] = None) -> Any:
    from flowsint_types import Username

    u = Username(value=value)
    if label:
        u.nodeLabel = label
    return stored(u).nodeProperties


def test_username_found_creates_account_and_edge():
    fake = FakeVk(
        {
            "utils.resolveScreenName": resolve_by_name(
                {"test_user": {"type": "user", "object_id": 101}}
            ),
            "users.get": users_by_ref([PUBLIC]),
        }
    )
    g = graph()
    u = username_node("test_user", "test_user (не подтверждено)")
    out = run(enricher("username_to_vk", fake, g), [u.model_dump()])
    assert len(out) == 1
    assert written(g)[0].nodeLabel == "Тест Тестов (VK id101)"
    assert edges(g) == [
        ("test_user (не подтверждено)", "HAS_SOCIAL_ACCOUNT", "Тест Тестов (VK id101)")
    ]
    # nickname match alone never sets an identity status
    assert "match_status" not in written(g)[0].model_extra


def test_username_reuses_existing_vk_node():
    fake = FakeVk(
        {
            "utils.resolveScreenName": resolve_by_name(
                {"test_user": {"type": "user", "object_id": 101}}
            ),
            "users.get": users_by_ref([PUBLIC]),
        }
    )
    g = graph([{"label": "https://vk.com/id101 (не подтверждено)"}])
    run(enricher("username_to_vk", fake, g), [username_node("test_user").model_dump()])
    assert written(g)[0].nodeLabel == "https://vk.com/id101 (не подтверждено)"
    params = g.query.call_args.args[1]
    assert params["vk_id"] == 101 and params["sketch_id"] == "sketch"


def test_username_free_name_is_not_an_error():
    fake = FakeVk({"utils.resolveScreenName": resolve_by_name({})})
    g = graph()
    assert (
        run(
            enricher("username_to_vk", fake, g),
            [username_node("free_name").model_dump()],
        )
        == []
    )
    assert written(g) == [] and edges(g) == []
    assert fake.methods() == ["utils.resolveScreenName"]


def test_username_group_page_is_not_a_profile():
    fake = FakeVk(
        {
            "utils.resolveScreenName": resolve_by_name(
                {"club_name": {"type": "group", "object_id": 5}}
            )
        }
    )
    assert (
        run(enricher("username_to_vk", fake), [username_node("club_name").model_dump()])
        == []
    )
    assert fake.methods() == ["utils.resolveScreenName"]


def test_username_rate_limit_exhausted_skips_item():
    fake = FakeVk(
        {"utils.resolveScreenName": lambda b: err(6, "Too many requests per second")}
    )
    assert (
        run(enricher("username_to_vk", fake), [username_node("test_user").model_dump()])
        == []
    )
    assert len(fake.calls) == 3  # retried, then gave up without crashing


# ------------------------------------------------------------------- individual_to_vk


def individual_node(**fields: Any) -> Any:
    from flowsint_types import Individual

    return stored(Individual(**fields)).nodeProperties


NAMESAKES = [
    user(201, "Тест", "Тестов", bdate="1.2.1990", city={"id": 1, "title": "Тестоград"}),
    user(202, "Тест", "Тестов", bdate="1.2"),
    user(203, "Тест", "Тестов"),
    user(204, "Тест", "Тестов", bdate="5.6.1985"),
    user(205, "Тест", "Другов"),
]


def search_fake() -> FakeVk:
    return FakeVk({"users.search": lambda b: {"count": 5, "items": NAMESAKES}})


def by_vk_id(accounts: List[SocialAccount]) -> Dict[int, SocialAccount]:
    return {a.model_extra["vk_id"]: a for a in accounts}


def test_namesakes_get_statuses_never_confirmed():
    fake = search_fake()
    g = graph()
    ind = individual_node(
        full_name="ТЕСТОВ ТЕСТ ТЕСТОВИЧ",
        birth_date="1990-02-01",
        place_of_residence="Тестоград",
    )
    run(enricher("individual_to_vk", fake, g), [ind.model_dump()])
    acc = by_vk_id(written(g))

    assert fake.calls[0]["q"] == "ТЕСТОВ ТЕСТ"  # patronymic dropped
    assert set(acc) == {201, 202, 203}  # 204 birth date, 205 surname contradict
    assert acc[201].model_extra["match_status"] == "probable"
    assert acc[201].model_extra["match_evidence"] == ["ФИО", "дата рождения", "город"]
    assert acc[202].model_extra["match_status"] == "probable"
    assert acc[203].model_extra["match_status"] == "possible"
    assert all(a.model_extra["match_status"] != "confirmed" for a in acc.values())
    assert {e[1] for e in edges(g)} == {"POSSIBLE_SOCIAL_ACCOUNT"}
    assert {e[0] for e in edges(g)} == {"ТЕСТОВ ТЕСТ ТЕСТОВИЧ"}


def test_full_match_is_still_only_probable():
    fake = FakeVk({"users.search": lambda b: {"count": 1, "items": NAMESAKES[:1]}})
    g = graph()
    ind = individual_node(
        first_name="Тест",
        last_name="Тестов",
        birth_date="1990-02-01",
        place_of_residence="Тестоград",
    )
    run(enricher("individual_to_vk", fake, g), [ind.model_dump()])
    assert written(g)[0].model_extra["match_status"] == "probable"


def test_user_confirmed_status_is_kept_on_rerun():
    fake = FakeVk({"users.search": lambda b: {"count": 1, "items": NAMESAKES[2:3]}})
    g = graph([{"label": "Тест Тестов (VK id203)", "match_status": "confirmed"}])
    ind = individual_node(full_name="Тест Тестов")
    run(enricher("individual_to_vk", fake, g), [ind.model_dump()])
    acc = written(g)[0]
    assert acc.nodeLabel == "Тест Тестов (VK id203)"
    assert "match_status" not in acc.model_extra


def test_search_unavailable_for_service_token():
    fake = FakeVk(
        {
            "users.search": lambda b: err(
                28,
                "Application authorization failed: method is unavailable with service token",
            )
        }
    )
    g = graph()
    inds = [
        individual_node(full_name="Тест Тестов").model_dump(),
        individual_node(full_name="Другой Тестов").model_dump(),
    ]
    assert run(enricher("individual_to_vk", fake, g), inds) == []
    assert len(fake.calls) == 1  # stops: every next call would fail too
    assert written(g) == []


def test_individual_without_last_name_skipped():
    fake = search_fake()
    assert (
        run(
            enricher("individual_to_vk", fake),
            [individual_node(full_name="Тест").model_dump()],
        )
        == []
    )
    assert fake.calls == []


def test_individual_uses_user_token_param():
    from flowsint_enrichers.social.to_vk import IndividualToVk

    assert [p["name"] for p in IndividualToVk.get_params_schema()] == ["VK_USER_TOKEN"]


@pytest.mark.parametrize(
    "name,input_type",
    [
        ("socialaccount_to_vk", "SocialAccount"),
        ("username_to_vk", "Username"),
        ("individual_to_vk", "Individual"),
    ],
)
def test_vk_enrichers_listed_for_their_input_type(name, input_type):
    names = [e["name"] for e in ENRICHER_REGISTRY.list_by_input_type(input_type)]
    assert name in names


# ------------------------------------------------------------------ review findings


@pytest.mark.parametrize(
    "full_name,query",
    [
        ("ШОСТАКОВИЧ ТЕСТ ТЕСТОВИЧ", "ШОСТАКОВИЧ ТЕСТ"),  # -вич surname kept
        ("Тест Тестович Тестов", "Тест Тестов"),
        ("Тестов Тест", "Тестов Тест"),
        ("Тест", None),
    ],
)
def test_search_query_drops_only_the_patronymic(full_name, query):
    from flowsint_enrichers.social.to_vk import search_query
    from flowsint_types import Individual

    assert search_query(Individual(full_name=full_name)) == query


def test_latin_vk_name_is_not_a_contradiction():
    from flowsint_enrichers.social.to_vk import match_candidate
    from flowsint_enrichers.social.vk_client import VkProfile
    from flowsint_types import Individual

    status, evidence = match_candidate(
        Individual(full_name="ТЕСТОВ ТЕСТ"),
        VkProfile(vk_id=1, first_name="Test", last_name="Testov"),
    )
    assert status == "possible"
    assert evidence == ["ФИО (другой алфавит, не сверено)"]


def test_username_idnnn_resolved_as_id_name():
    fake = FakeVk(
        {
            "utils.resolveScreenName": resolve_by_name(
                {"id101": {"type": "user", "object_id": 101}}
            ),
            "users.get": users_by_ref([PUBLIC]),
        }
    )
    g = graph()
    run(enricher("username_to_vk", fake, g), [username_node("id101").model_dump()])
    assert fake.calls[0]["screen_name"] == "id101"
    assert written(g)[0].model_extra["vk_id"] == 101
