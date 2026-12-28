from copy import deepcopy
import unittest
from marketworld.scenarios.director_journal_research import (
    VERSION,SOURCE,Journal,digest,replay,paired_script_compatible
)

def e(id="director-a",kind="rumor",apply=1,release=2,audience="public",admit=0,rev=0,target="T",prior=None):
    return {"event_id":id,"version":VERSION,"kind":kind,"target":target,
            "admitted_tick":admit,"admitted_revision":rev,"apply_tick":apply,
            "release_tick":release,"audience":audience,"correction_of":prior,
            "economic_payload_sha256":digest("economic"),"release_payload_sha256":digest("public")}
def m(script=None,run_id="arm-a"):
    return {"version":VERSION,"source":SOURCE,"run_id":run_id,"world_sha256":digest({"public_known_seed":42}),
            "mode":"scripted-paired" if script is not None else "interactive-unranked",
            "participants":["entrant:a","entrant:b"],"start_tick":0,"start_revision":0,
            "end_tick":5,"script":script,"script_sha256":digest(script) if script is not None else None}
def witness(x,p=None):
    return {"actor":"operator","tick":x["admitted_tick"],"revision":x["admitted_revision"],"event_sha256":digest(x),"manifest_sha256":digest(p or m())}
def r(x,phase,recipients=None,p=None):
    return {"phase":phase,"event_id":x["event_id"],"version":VERSION,
            "tick":x[phase+"_tick"],"event_sha256":digest(x),
            "payload_sha256":x[("economic" if phase=="apply" else "release")+"_payload_sha256"],
            "effect_sha256":digest("effect") if phase=="apply" else None,
            "recipients":[] if phase=="apply" else recipients or ["entrant:a","entrant:b"],
            "manifest_sha256":digest(p or m())}

class TestJournal(unittest.TestCase):
    def make(self,script=None):
        p=m(script);return p,Journal(p,digest(p))
    def test_complete_and_replay(self):
        x=e();p,j=self.make([x]);w=[]
        j.admit(x,witness(x,p));w.append({"type":"admit","admission":witness(x,p)})
        for t in range(1,6):
            recv=[r(x,"apply",p=p)] if t==1 else [r(x,"release",p=p)] if t==2 else []
            j.close_tick(t,t,recv);w.append({"type":"close","tick":t,"revision":t,"receipts":recv})
        result=j.seal()
        self.assertEqual(replay(p,digest(p),j.rows,j.head,w),result)
        self.assertFalse(paired_script_compatible((p,digest(p),j.rows,j.head,w),(p,digest(p),j.rows,j.head,w)))
        p2=m([x],"arm-b");j2=Journal(p2,digest(p2));w2=[]
        with self.assertRaises(ValueError):j2.admit(x,witness(x,p))
        j2.admit(x,witness(x,p2));w2.append({"type":"admit","admission":witness(x,p2)})
        for t in range(1,6):
            recv=[r(x,"apply",p=p2)] if t==1 else [r(x,"release",p=p2)] if t==2 else []
            j2.close_tick(t,t,recv);w2.append({"type":"close","tick":t,"revision":t,"receipts":recv})
        j2.seal()
        self.assertTrue(paired_script_compatible((p,digest(p),j.rows,j.head,w),(p2,digest(p2),j2.rows,j2.head,w2)))
        self.assertFalse(result["ranking_eligible"])
        bad=deepcopy(j.rows);bad[0]["record"]["event"]["target"]="else"
        with self.assertRaises(ValueError):replay(p,digest(p),bad,j.head,w)
        with self.assertRaises(ValueError):replay(p,digest(p),j.rows,"0"*64,w)
        bad=deepcopy(w);bad[2]["receipts"][0]["recipients"]=["entrant:a"]
        with self.assertRaises(ValueError):replay(p,digest(p),j.rows,j.head,bad)
    def test_duplicate_conflict_and_untrusted(self):
        _,j=self.make();x=e();j.admit(x,witness(x))
        for y,w in [(x,witness(x)),(e(id="director-b"),witness(e(id="director-b"))),
                    (e(id="director-c",target="U"),{"actor":"entrant:a"})]:
            with self.assertRaises(ValueError):j.admit(y,w)
    def test_stale_retroactive_and_script(self):
        _,j=self.make([e()])
        for x in (e(apply=0),e(rev=1),e(id="director-other"),e(audience="entrant:a")):
            with self.assertRaises(ValueError):j.admit(x,witness(x))
        with self.assertRaises(ValueError):j.seal()
    def test_targeted_leak_and_late_receipt(self):
        _,j=self.make();x=e(audience="entrant:a");j.admit(x,witness(x))
        with self.assertRaises(ValueError):j.close_tick(2,1,[])
        with self.assertRaises(ValueError):j.close_tick(1,1,[])
        j.close_tick(1,1,[r(x,"apply")])
        with self.assertRaises(ValueError):j.close_tick(2,2,[r(x,"release")])
        j.close_tick(2,2,[r(x,"release",["entrant:a"])])
        for t in range(3,6):j.close_tick(t,t,[])
        result=j.seal();self.assertEqual(result["mode"],"interactive-unranked")
    def test_correction_version_and_audience(self):
        _,j=self.make();x=e(audience="entrant:a");j.admit(x,witness(x))
        j.close_tick(1,1,[r(x,"apply")]);j.close_tick(2,2,[r(x,"release",["entrant:a"])])
        y=e("director-c","correction",2,5,"entrant:a",2,2,prior=x["event_id"])
        with self.assertRaises(ValueError):j.admit(y,witness(y))
        y["apply_tick"]=4
        j.close_tick(3,3,[])
        y.update(admitted_tick=3,admitted_revision=3)
        bad=dict(y,audience="public")
        with self.assertRaises(ValueError):j.admit(bad,witness(bad))
        j.admit(y,witness(y))
        j.close_tick(4,4,[r(y,"apply")]);j.close_tick(5,5,[r(y,"release",["entrant:a"])])
        self.assertEqual(j.seal()["events"],2)

if __name__=="__main__":unittest.main()
