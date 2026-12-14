import re

import pytest
import yaml

from app.catalog import CatalogError, load_catalog
from app.config import Settings


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


def test_all_tables_exposed(catalog):
    assert len(catalog.tables) == 11
    assert not catalog.warnings


def test_hidden_columns_never_reach_the_prompt(catalog):
    prompt = catalog.to_prompt()
    hidden = [c for t in catalog.tables.values() for c in t.hidden_columns]
    assert {"user_utterance", "agent_response", "assigned_rm", "address_line"} <= set(hidden)
    for name in hidden:
        assert not re.search(rf"\b{name}\b", prompt), name
    public = str(catalog.to_public_dict()["tables"])
    for t in catalog.tables.values():
        assert all(c.name not in t.hidden_columns for c in t.visible_columns)
    assert "hidden_columns" in public  # names are listed for the human reviewer only


def test_hidden_columns_not_allowed_for_guard(catalog):
    allowed = catalog.allowed_columns()
    assert "user_utterance" not in allowed["agent_conversation_logs"]
    assert "price" in allowed["listings"]


def test_examples_are_fully_qualified(catalog):
    fq = f"`{catalog.project}.{catalog.dataset}."
    for ex in catalog.examples:
        assert "{" not in ex.sql
        assert fq in ex.sql
        assert re.search(r"\bLIMIT\s+\d+", ex.sql), ex.question


def test_sensitive_tables(catalog):
    assert {"customers", "customer_documents", "agent_conversation_logs"} <= catalog.sensitive_tables()
    assert "listings" not in catalog.sensitive_tables()


def _settings_with_layer(tmp_path, mutate):
    base = Settings()
    layer = yaml.safe_load(base.semantic_layer_path.read_text(encoding="utf-8"))
    mutate(layer)
    p = tmp_path / "layer.yaml"
    p.write_text(yaml.safe_dump(layer), encoding="utf-8")
    return Settings(semantic_layer_path=p)


@pytest.mark.parametrize("mutate, message", [
    (lambda l: l["tables"]["listings"]["columns"].update({"no_such_col": {"note": "x"}}), "no_such_col"),
    (lambda l: l["tables"].update({"secret_table": {}}), "secret_table"),
    (lambda l: l["joins"].append("listings.address_line = localities.locality_id"), "address_line"),
    (lambda l: l["examples"].append({"question": "q", "sql": "SELECT user_utterance FROM {agent_conversation_logs}"}), "hidden"),
    (lambda l: l["examples"].append({"question": "q", "sql": "SELECT 1 FROM {nope}"}), "unknown table"),
])
def test_inconsistent_layer_is_rejected(tmp_path, mutate, message):
    with pytest.raises(CatalogError, match=message):
        load_catalog(_settings_with_layer(tmp_path, mutate))
