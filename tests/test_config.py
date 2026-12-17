from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from datatalk.config import load_config


class ConfigTests(unittest.TestCase):
    def test_file_takes_precedence_and_missing_keys_use_environment(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text('# 设置\nDATATALK_LLM_MODEL="deepseek-v4-pro"\n'
                            'DATATALK_LLM_API_KEY=secret=part\n', encoding="utf-8")
            config = load_config(path, {"DATATALK_LLM_MODEL": "old-model",
                                        "DATATALK_LLM_ENDPOINT": "https://example.com"})
            self.assertEqual(config["DATATALK_LLM_MODEL"], "deepseek-v4-pro")
            self.assertEqual(config["DATATALK_LLM_API_KEY"], "secret=part")
            self.assertEqual(config["DATATALK_LLM_ENDPOINT"], "https://example.com")

    def test_missing_file_and_invalid_configuration(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            self.assertEqual(load_config(path, {})["DATATALK_LLM_API_KEY"], "")
            path.write_text('DATATALK_LLM_API_KEY="unfinished', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "引号未闭合"):
                load_config(path, {})


if __name__ == "__main__":
    unittest.main()
