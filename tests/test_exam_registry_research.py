import tempfile
from pathlib import Path
import unittest
from copy import deepcopy
from fastapi import FastAPI
from fastapi.testclient import TestClient
from marketworld.evaluation.exam_registry_research import VERSION,register,formal_gate,router
from marketworld.evaluation.cohort_research import sha,write

def edition():
 return {"schema":VERSION,"edition_id":"candidate","mode":"competition-candidate",
         "source_sha256":"a"*64,"world_model":"model-v2","endpoint":"endpoint-v1",
         "budget":{"decision_ms":2000,"wall_ms":4500000,"rss_bytes":1,"workspace_bytes":1,"decisions":180},
         "metric_policy_sha256":"b"*64,"scenarios":[{"id":"normal","world_config_sha256":"c"*64,"scenario_script_sha256":"d"*64}],
         "seed_clusters":[{"id":"cluster1","seed_commitment":"e"*64}],
         "entrants":[{"id":"entrant1","artifact_sha256":"f"*64,"invocation_sha256":"0"*64}],
         "interaction_policy":"frozen-no-manual-intervention","qualification_sha256":"1"*64}
class RegistryTests(unittest.TestCase):
 def test_registry_and_gate(self):
  with tempfile.TemporaryDirectory() as t:
   e=edition();root=Path(t)/"registry";p=register(root,e,sha(e))
   self.assertFalse(p["formal_ranking_eligible"])
   self.assertNotIn("seed_clusters",p)
   with self.assertRaises(FileExistsError):register(root,e,sha(e))
   d=formal_gate(e,interactive=True,terminal=False,late_protocol=True,receipt_complete=False)
   self.assertFalse(d["ranking_eligible"]);self.assertEqual(len(d["reasons"]),6)
 def test_tamper_and_duplicate(self):
  with tempfile.TemporaryDirectory() as t:
   e=edition();e2=deepcopy(e);e2["seed_clusters"]*=2
   with self.assertRaises(ValueError):register(Path(t)/"a",e2,sha(e2))
   with self.assertRaises(ValueError):register(Path(t)/"a",e,"0"*64)
 def test_public_api(self):
  with tempfile.TemporaryDirectory() as t:
   f=Path(t)/"publication";p={"schema":VERSION,"edition_sha256":"a"*64,"receipt_root_sha256":"b"*64,
        "public_board":{"manifest_sha256":"a"*64,"ranking_eligible":False,"score_eligible":False,"formal_admission":"blocked"}}
   write(f,p);app=FastAPI();app.include_router(router({"demo":(f,sha(p))}))
   with TestClient(app) as client:
    self.assertEqual(client.get("/v1/research/leaderboards").json()["boards"],["demo"])
    self.assertEqual(client.get("/v1/research/leaderboards/demo").json(),p)
    self.assertEqual(client.get("/v1/research/leaderboards/other").status_code,404)
    f.write_bytes(f.read_bytes()+b" ")
    self.assertEqual(client.get("/v1/research/leaderboards/demo").status_code,409)

if __name__=="__main__":unittest.main()
