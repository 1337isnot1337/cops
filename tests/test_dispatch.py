"""The streamlined command parsers must stay in step with the whole menu."""
import argparse
import unittest

import cops


def children(p):
    return next((a.choices for a in p._actions if isinstance(a, argparse._SubParsersAction)), {})


class DispatchTests(unittest.TestCase):
    def test_every_individual_branch_matches_the_full_catalog(self):
        full = children(cops.parser())
        for key, parent in full.items():
            with self.subTest(command=key):
                selected = children(cops.parser(key))[key]
                self.assertEqual(selected.format_help(), parent.format_help())
                self.assertEqual(children(parent).keys(), children(selected).keys())
                for child, leaf in children(parent).items():
                    self.assertEqual(leaf.format_help(), children(selected)[child].format_help())
