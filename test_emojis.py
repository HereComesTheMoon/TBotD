import configparser
import unittest


class ReactionTest(unittest.TestCase):
    def test_reactions(self):
        config = configparser.ConfigParser()
        config.read("symbols.ini", encoding="utf8")
        self.assertTrue(config["emojis.casual"])
        for name in ("DELETE", "DENIED", "IDGI", "CATSCREAM"):
            self.assertNotIn(config["misc"][name], config["emojis.casual"].values())

    def test_new_entry_is_loaded(self):
        import subprocess
        import sys
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.ini").write_bytes(Path("config.example.ini").read_bytes())
            (root / "symbols.ini").write_text(
                Path("symbols.ini").read_text(encoding="utf8") + "\nCUSTOM = 🎉\n",
                encoding="utf8",
            )
            subprocess.run(
                [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                 "import config; assert '🎉' in config.CASUAL_EMOJIS", str(Path.cwd())],
                cwd=root, check=True,
            )
