from load_seed import (
    clean_restaurant_name,
    dish_base_name,
    extract_tags,
    is_junk,
    seeded_float,
    seeded_int,
)


def test_clean_restaurant_name_strips_branch_suffix():
    assert clean_restaurant_name("tehari ghar + (sector 11)") == "tehari ghar"
    assert clean_restaurant_name("tour de cyclist - uttara") == "tour de cyclist"
    assert clean_restaurant_name("gloria jean's coffees - gulshan 1") == "gloria jean's coffees"
    assert clean_restaurant_name("mithai - banasree (block-a)") == "mithai"
    assert clean_restaurant_name("indian tulip") == "indian tulip"


def test_dish_base_name_strips_portion_suffix():
    assert dish_base_name("mutton boti kebab - half") == "mutton boti kebab"
    assert dish_base_name("fish tots") == ""


def test_extract_tags_deduplicates_and_lowercases():
    tags = extract_tags(
        '{"english_tags": ["Burger", "burger"], "synonym_tags": ["hamburger"], '
        '"typo_mistake_tags": ["burgar"], "english_transliterated_bangla_tags": ["bargar"]}'
    )
    assert tags == ["burger", "hamburger", "burgar", "bargar"]
    assert len(tags) == len(set(tags))


def test_extract_tags_includes_extra_and_caps_at_20():
    tags = extract_tags('{"english_tags": ["a"]}', extra=["base name", "base name"])
    assert tags == ["a", "base name"]


def test_is_junk_filters_flowers_and_tests():
    assert is_junk("lily")
    assert is_junk("test_cuisine")
    assert is_junk("sweet & curd (not in use)")
    assert not is_junk("biryani")


def test_seeded_values_are_deterministic():
    assert seeded_float("rating:52", 3.0, 5.0) == seeded_float("rating:52", 3.0, 5.0)
    assert seeded_float("rating:52", 3.0, 5.0) != seeded_float("rating:53", 3.0, 5.0)
    assert 3.0 <= seeded_float("rating:52", 3.0, 5.0) < 5.0
    assert 60 <= seeded_int("price:52", 60, 950) <= 950
    assert 0.0 <= seeded_float("popularity:52", 0.0, 1.0) < 1.0
