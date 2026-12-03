"""Regression checks for proposal limits across image-pyramid scales."""
import unittest
import numpy as np
import classic_detector as cd


class ProposalLimitTests(unittest.TestCase):
    def test_requested_limit_is_independent_of_scale_count(self):
        maps = []
        for scale in (1., .5):
            score = np.zeros((80, 160), np.float32)
            for i, (y, x) in enumerate(((5,5),(5,65),(35,5),(35,65),(65,5),(65,65))):
                score[y,x] = 20-i
            maps.append((score, scale))
        proposals = cd.peaks(maps, k=5)
        self.assertEqual(len(proposals), 5)
        self.assertTrue(all(p[5] in (0,1) for p in proposals))


if __name__ == '__main__':
    unittest.main()
