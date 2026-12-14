import unittest

from constants import GAME_PROTOCOL, GAME_PROTOCOL_VERSION, PROTOCOL_UPGRADE_FREQUENCY


class ProtocolConstantsTest(unittest.TestCase):
    def test_game_protocol_metadata(self):
        self.assertEqual(GAME_PROTOCOL_VERSION, "0.1.0")
        self.assertEqual(PROTOCOL_UPGRADE_FREQUENCY, 7200)
        self.assertIn("Mini App", GAME_PROTOCOL)


if __name__ == "__main__":
    unittest.main()
