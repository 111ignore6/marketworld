"""Synthetic negative and aggregation fixtures; actual proof via CLI demo."""
from copy import deepcopy
import unittest
from marketworld.evaluation.cohort_research import manifest,check_manifest,sha,arms,summarize,DIRECTIONS

class CohortTests(unittest.TestCase):
 def setUp(self):
  self.m=manifest()
  self.rows=[]
  for a in arms(self.m):
   self.rows.append({"arm":a["id"],"cluster":a["cluster"],"scene":a["scene"],
                    "entrant":a["entrant"],"exogenous_sha256":a["cluster"],
                    "metrics":{k:(.1 if a["entrant"]=="cash" else .2) for k in DIRECTIONS}})
 def test_manifest_tamper(self):
  bad=deepcopy(self.m);bad["endpoint"]="interactive"
  with self.assertRaises(ValueError):check_manifest(bad,sha(bad))
  with self.assertRaises(ValueError):check_manifest(self.m,"0"*64)
 def test_full_and_tie(self):
  z=summarize(self.m,self.rows,[])
  self.assertFalse(z["ranking_eligible"])
  self.assertEqual(z["dimensions"]["marked_return"]["engineering_order"],{"cash":2,"buy-hold":1})
  for r in self.rows:r["metrics"]["marked_return"]=0.
  self.assertEqual(summarize(self.m,self.rows,[])["dimensions"]["marked_return"]["engineering_order"],{"cash":1,"buy-hold":1})
 def test_missing_and_null(self):
  self.rows[0]["metrics"]["full_liquidation_return"]=None
  z=summarize(self.m,self.rows,[])
  self.assertIsNone(z["dimensions"]["full_liquidation_return"]["engineering_order"])
  self.assertIsNotNone(z["dimensions"]["marked_return"]["engineering_order"])
  z=summarize(self.m,self.rows[1:],[{"arm":self.rows[0]["arm"],"status":"failed"}])
  self.assertTrue(all(d["engineering_order"] is None for d in z["dimensions"].values()))
 def test_exogenous_mismatch(self):
  self.rows[0]["exogenous_sha256"]="wrong"
  z=summarize(self.m,self.rows,[])
  self.assertTrue(all(d["engineering_order"] is None for d in z["dimensions"].values()))
 def test_duplicate(self):
  with self.assertRaises(ValueError):summarize(self.m,self.rows+[self.rows[0]],[])
 def test_optional_composite(self):
  m=manifest({"full_liquidation_return":50,"maximum_drawdown":50})
  check_manifest(m,sha(m))
  z=summarize(m,self.rows,[])
  self.assertEqual(z["composite"]["engineering_order"],{"cash":1,"buy-hold":1})
  self.rows[0]["metrics"]["full_liquidation_return"]=None
  self.assertIsNone(summarize(m,self.rows,[])["composite"])

if __name__=="__main__":unittest.main()
