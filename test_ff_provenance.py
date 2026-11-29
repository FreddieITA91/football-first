import unittest
from ff_provenance import assess


class ProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.policy = {"providers": [
            dict(provider=x, origin_group=x, license_ref="synthetic-license",
                 approval_ref="synthetic-approval", research_use=True,
                 approved_at="2026-01-01T00:00:00Z") for x in ("a","b")],
            "pairs": [dict(providers=["a","b"], independence_ref="synthetic-review",
                           approved_at="2026-01-01T00:00:00Z")]}
        self.a = dict(id="m1", provider="a", competition="test", home_id="h", away_id="a",
                      provider_event_id="a1", source_ref="synthetic-a", payload_hash="a"*64,
                      kickoff="2026-01-02T12:00:00Z", final_at="2026-01-02T14:00:00Z",
                      observed_at="2026-01-02T15:00:00Z", status="FINISHED", score=[1,2])
        self.b = dict(self.a, provider="b", provider_event_id="b1",
                      source_ref="synthetic-b", payload_hash="b"*64)

    def test_pair(self):
        r = assess(self.policy, [self.a, self.b])
        self.assertEqual(len(r["matches"]), 1)
        self.assertEqual(r["matches"][0]["verification_providers"], ["a","b"])

    def test_no_implicit_approval(self):
        self.policy["pairs"] = []
        self.assertEqual(assess(self.policy, [self.a,self.b])["insufficient"], 1)

    def test_shared_origin(self):
        self.policy["providers"][1]["origin_group"] = "a"
        with self.assertRaises(ValueError):
            assess(self.policy, [self.a,self.b])

    def test_conflict(self):
        self.assertEqual(assess(self.policy, [self.a,self.b,dict(self.b,score=[1,1])])["conflicts"], 1)

    def test_nonfinal(self):
        self.assertEqual(assess(self.policy, [self.a,dict(self.b,status="LIVE")])["matches"], [])

    def test_same_payload(self):
        self.assertEqual(assess(self.policy, [self.a,dict(self.b,payload_hash=self.a["payload_hash"])])["matches"], [])

    def test_late_approval(self):
        self.policy["pairs"][0]["approved_at"] = "2026-01-03T00:00:00Z"
        self.assertEqual(assess(self.policy, [self.a,self.b])["matches"], [])

    def test_bad_score_and_hash(self):
        r = assess(self.policy, [dict(self.a,score=[True,2]),dict(self.b,payload_hash="bad")])
        self.assertEqual(sum(r["rejections"].values()),2)

    def test_provider_event_cannot_map_to_two_matches(self):
        r = assess(self.policy, [self.a, self.b, dict(self.a,id="m2"),dict(self.b,id="m2")])
        self.assertEqual(r["matches"], [])
        self.assertEqual(r["conflicts"], 2)

    def test_malformed_values_not_disclosed(self):
        r = assess(self.policy, [dict(self.a,kickoff="private-input")])
        self.assertEqual(r["rejections"], {"malformed_evidence":1})
