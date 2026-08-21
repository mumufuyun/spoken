import unittest

from spoken.config.credentials import CredentialStore


class MemoryBackend:
    def __init__(self): self.values = {}
    def read(self, target): return self.values.get(target, "")
    def write(self, target, secret): self.values[target] = secret
    def delete(self, target): self.values.pop(target, None)


class TestCredentialStore(unittest.TestCase):
    def test_round_trip_and_delete(self):
        backend = MemoryBackend()
        store = CredentialStore(backend)
        store.set("Spoken/test", "secret")
        self.assertTrue(store.has("Spoken/test"))
        self.assertEqual(store.get("Spoken/test"), "secret")
        store.delete("Spoken/test")
        self.assertFalse(store.has("Spoken/test"))

    def test_empty_id_is_rejected(self):
        with self.assertRaises(ValueError):
            CredentialStore(MemoryBackend()).set("", "secret")


if __name__ == "__main__":
    unittest.main()
