import time
import unittest

from tests.base import AppTestCase


class RateLimitMemoryTest(AppTestCase):
    def test_many_fake_ips_do_not_grow_memory_forever(self):
        """Uma chave por IP diferente: o dicionário nunca passa do teto."""
        a = self.app
        old_max = a.RATE_MAX_KEYS
        a.RATE_MAX_KEYS = 300
        try:
            for i in range(2000):
                a._rate_limited(f"api:10.0.{i // 256}.{i % 256}", 180, 60)
            self.assertLessEqual(len(a._rate_buckets), 300)
        finally:
            a.RATE_MAX_KEYS = old_max

    def test_stale_keys_are_removed(self):
        a = self.app
        a._rate_buckets["velho:1.1.1.1"] = [time.monotonic() - 10000]
        a._rate_buckets["vazio:1.1.1.2"] = []
        a._rate_cleanup(time.monotonic())
        self.assertNotIn("velho:1.1.1.1", a._rate_buckets)
        self.assertNotIn("vazio:1.1.1.2", a._rate_buckets)

    def test_limit_still_blocks_same_ip(self):
        a = self.app
        results = [a._rate_limited("login:9.9.9.9", 3, 300) for _ in range(5)]
        self.assertEqual(results, [False, False, False, True, True])


if __name__ == "__main__":
    unittest.main()
