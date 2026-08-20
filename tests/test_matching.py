"""Offline tests for name matching. No network, small fixtures.

Each test names the real spelling problem it guards against.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from novaposhta.matching import (  # noqa: E402
    EXACT,
    MIN_PREFIX_LENGTH,
    PLURAL,
    PREFIX,
    SettlementMatcher,
    fold,
    fold_any,
    to_latin,
)


def record(name, name_ru, name_latin, oblast, kind="село", ref=None):
    return {"ref": ref or ("ref-" + (name_latin or name)),
            "name": name, "name_ru": name_ru, "name_latin": name_latin,
            "type": kind, "oblast": oblast, "raion": None, "raion_type": None,
            "latitude": 50.0, "longitude": 36.0, "koatuu": None,
            "postal_index": None, "has_warehouse": True,
            "address_delivery": True}


FIXTURE = [
    record("Печеніги", "Печенеги", "Pechenihy", "Харківська",
           "селище міського типу"),
    record("Печеніжин", "Печенежин", "Pechenizhyn", "Івано-Франківська"),
    record("Печенія", "Печения", "Pecheniia", "Львівська"),
    record("Вовчанськ", "Волчанск", "Vovchansk", "Харківська", "місто"),
    record("Дергачі", "Дергачи", "Derhachi", "Харківська", "місто"),
    record("Балаклія", "Балаклея", "Balakliia", "Харківська", "місто"),
    record("Балаклія", "Балаклея", "Balakliia", "Полтавська", "село",
           ref="ref-balakliia-poltava"),
    # Poltava the oblast capital, and a village of the same name elsewhere.
    record("Полтава", "Полтава", "Poltava", "Полтавська", "місто"),
    record("Полтава", "Полтава", "Poltava", "Луганська", "село",
           ref="ref-poltava-luhansk"),
    # Nova Poshta ships the WRONG Latin name for these three. All carry
    # DescriptionTranslit "Kharkiv" instead of their own.
    record("Харків", "Харьков", "Kharkiv", "Харківська", "місто"),
    record("Бражники", "Бражники", "Kharkiv", "Харківська",
           ref="ref-brazhnyky"),
    record("Горбані", "Горбани", "Kharkiv", "Харківська", ref="ref-horbani"),
    record("Заїки", "Заики", "Kharkiv", "Харківська", ref="ref-zaiky"),
]


class TestFolding(unittest.TestCase):
    def test_romanization_schemes_fold_together(self):
        """The directory writes Balakliia. A feed writes Balakliya."""
        self.assertEqual(fold("Balakliya"), fold("Balakliia"))
        self.assertEqual(fold("Dergachi"), fold("Derhachi"))

    def test_transliteration_covers_both_alphabets(self):
        self.assertEqual(to_latin("Вовчанськ"), "vovchansk")
        self.assertEqual(fold_any("Печеніги"), fold_any("Pechenihy"))

    def test_the_russian_and_ukrainian_names_do_not_fold_together(self):
        """This is why the plural and prefix tiers exist.

        Печенеги folds to pecenehi and Печеніги to pecenihi. They differ at
        the fifth character, so folding alone never joins them. They meet
        because the index carries both spellings of the same record, and the
        looser tiers reach the English "Pechenegs" from either one.
        """
        self.assertNotEqual(fold_any("Печенеги"), fold_any("Печеніги"))
        self.assertEqual(fold_any("Печенеги"), "pecenehi")
        self.assertEqual(fold_any("Печеніги"), "pecenihi")


class MatcherTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matcher = SettlementMatcher(FIXTURE)

    def best(self, name, **kwargs):
        found, tier = self.matcher.match(name, **kwargs)
        return (found[0]["name"] if found else None), tier


class TestExactTier(MatcherTestCase):
    def test_the_shipped_latin_name(self):
        self.assertEqual(self.best("Pechenihy"), ("Печеніги", EXACT))

    def test_russian_derived_latin(self):
        """The directory ships Vovchansk. A feed writes Volchansk."""
        self.assertEqual(self.best("Volchansk"), ("Вовчанськ", EXACT))
        self.assertEqual(self.best("Dergachi"), ("Дергачі", EXACT))

    def test_either_alphabet(self):
        self.assertEqual(self.best("Печеніги"), ("Печеніги", EXACT))
        self.assertEqual(self.best("Печенеги"), ("Печеніги", EXACT))


class TestPluralTier(MatcherTestCase):
    def test_an_english_plural_from_a_translated_feed(self):
        """"Посилка для Печенігів" was translated as "Parcel for Pechenegs"."""
        name, _tier = self.best("Pechenegs")
        self.assertEqual(name, "Печеніги")

    def test_the_singular_of_that_mistranslation(self):
        self.assertEqual(self.best("Pecheneg")[0], "Печеніги")


class TestPrefixTier(MatcherTestCase):
    def test_a_truncated_stem(self):
        self.assertEqual(self.best("Pechenih"), ("Печеніги", PREFIX))

    def test_an_ambiguous_prefix_answers_nothing(self):
        """Pechen hits Печеніги, Печеніжин, and Печенія. Refuse it."""
        self.assertEqual(self.best("Pechen"), (None, None))

    def test_a_short_probe_never_reaches_the_prefix_tier(self):
        self.assertEqual(self.best("Pech"), (None, None))
        self.assertLess(len("pech"), MIN_PREFIX_LENGTH)

    def test_the_tier_can_be_refused(self):
        """A caller that wants only certainty passes a shorter tier list."""
        self.assertEqual(
            self.matcher.match("Pechenih", tiers=(EXACT,)), ([], None))


class TestRanking(MatcherTestCase):
    def test_a_city_outranks_a_village_of_the_same_name(self):
        """Полтава names the oblast capital and a village in Luhansk."""
        found, _tier = self.matcher.match("Poltava")
        self.assertEqual(found[0]["oblast"], "Полтавська")
        self.assertEqual(found[0]["type"], "місто")
        self.assertEqual(len(found), 2)

    def test_a_named_oblast_wins(self):
        found, _tier = self.matcher.match("Balakliya", oblast="Полтавська")
        self.assertEqual(found[0]["oblast"], "Полтавська")
        self.assertTrue(all(r["oblast"] == "Полтавська" for r in found))

    def test_a_wrong_shipped_latin_name_never_wins(self):
        """Бражники, Горбані, and Заїки all ship DescriptionTranslit
        "Kharkiv". A match through the real name must outrank them."""
        found, _tier = self.matcher.match("Kharkiv")
        self.assertEqual(found[0]["name"], "Харків")
        self.assertEqual(len(found), 4)

    def test_match_one_returns_the_best_or_none(self):
        self.assertEqual(self.matcher.match_one("Poltava")["oblast"],
                         "Полтавська")
        self.assertIsNone(self.matcher.match_one("Nowhere"))


class TestRefusals(MatcherTestCase):
    def test_an_unknown_name_answers_nothing(self):
        self.assertEqual(self.best("Zzzz"), (None, None))

    def test_an_empty_probe_answers_nothing(self):
        self.assertEqual(self.best(""), (None, None))
        self.assertEqual(self.best(None), (None, None))

    def test_no_edit_distance_matching(self):
        """A 0.86 similarity cutoff once gave poltava -> Полтавка and
        sumy -> Сумці. Nothing here may rescue a near miss."""
        self.assertEqual(self.best("Poltavka"), (None, None))
        self.assertEqual(self.best("Vovchanka"), (None, None))


class TestPluralRuleIsFree(unittest.TestCase):
    """Across the real directory, stripping a trailing -s never lands on a
    different place. This guards the property on the fixture."""

    def test_stripping_s_never_changes_a_real_name(self):
        matcher = SettlementMatcher(FIXTURE)
        for key in matcher._keys:
            if key.endswith("s") and len(key) > MIN_PREFIX_LENGTH:
                stripped = key[:-1]
                if stripped in matcher._exact:
                    self.assertEqual(
                        {r["ref"] for _s, r in matcher._exact[key]},
                        {r["ref"] for _s, r in matcher._exact[stripped]}, key)


if __name__ == "__main__":
    unittest.main(verbosity=2)
