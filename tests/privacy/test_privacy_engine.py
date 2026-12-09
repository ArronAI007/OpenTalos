

def test_never_mask_values_are_left_alone(tmp_path) -> None:
    from privacy.engine import PrivacyEngine
    from privacy.store import PrivacyStore

    store = PrivacyStore(tmp_path / "chat.db")
    store.update_settings(enabled=True, never_mask=["alice@example.com"])
    engine = PrivacyEngine(store, rule_loader=store.list_rules, settings_loader=store.get_settings)
    result = engine.mask_text("mail alice@example.com and bob@example.com", scope="test")
    assert "alice@example.com" in result.text
    assert "alice@example.com" != result.text
    assert "bob@example.com" not in result.text
    assert "[[" in result.text
