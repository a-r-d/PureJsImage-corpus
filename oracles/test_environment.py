"""Check the reference package versions used for the companion comparison."""
from importlib.metadata import version
from pathlib import Path
import unittest


class OracleEnvironment(unittest.TestCase):
    def test_replay_environment(self):
        pins = Path(__file__).with_name("environment.txt").read_text().splitlines()
        self.assertTrue(pins)
        for line in pins:
            name, expected = line.split("==")
            with self.subTest(package=name):
                self.assertEqual(version(name), expected)


if __name__ == "__main__":
    unittest.main()
