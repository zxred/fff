"""Domain regressions, generated data only. Run: python -m unittest server.test_store"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from .store import ApiError, Store, MAX_BAL


class LabDomain(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"tdata-lab")
        self.addCleanup(self.temp.cleanup)
        self.a=self.login("10001")
        self.b=self.login("10002")

    def get(self,path,user):
        return self.store.execute("GET",path,{},user["token"])
    def post(self,path,body,user=None):
        return self.store.execute("POST",path,body,user and user["token"])
    def login(self,alias):
        challenge=self.post("auth/start",{"alias":alias})["challenge"]
        return self.post("auth/verify",{"challenge":challenge,"code":"890909"})
    def wallet(self,user): return self.get("me",user)["stars"]
    def snap(self):
        return {"schema":1,"source":"telegram_snapshot","as_of":"2026-01-02T03:04:05Z","items":[
                {"id":"g999","title":"Test snow","collection":"Test collection","serial":31,"art":"star","price":80,"currency":"stars"}]}

    def test_expired_challenge_and_session(self):
        challenge=self.post("auth/start",{"alias":"99"})["challenge"]
        with closing(self.store.open()) as c:
            c.execute("UPDATE challenges SET expires=0")
            c.execute("UPDATE sessions SET expires=0")
        with self.assertRaises(ApiError): self.post("auth/verify",{"challenge":challenge,"code":"890909"})
        with self.assertRaises(ApiError): self.get("me",self.a)
    def test_replay_survives_restart(self):
        req={"key":"fixture-purchase","listing_id":"demo_star"}
        resp=self.post("buy",req,self.a)
        self.store=Store(self.store.data_dir)
        self.assertEqual(self.post("buy",req,self.a),resp)
        self.assertEqual(self.wallet(self.a),9925)
        self.assertEqual(len(self.get("inventory",self.a)["items"]),1)
        with self.assertRaises(ApiError): self.post("faucet",{"currency":"stars","amount":8,"key":"fixture-purchase"},self.a)
    def test_racing_buyers(self):
        def buy(pair):
            user,key=pair
            try:return self.post("buy",{"key":key,"listing_id":"demo_star"},user)
            except ApiError as e:return (e.status,e.code)
        with ThreadPoolExecutor(max_workers=2) as p: outcomes=list(p.map(buy,[(self.a,"a"),(self.b,"b")]))
        self.assertEqual(sum(isinstance(x,dict) for x in outcomes),1)
        self.assertIn((409,"unavailable"),outcomes)
        self.assertEqual(self.wallet(self.a)+self.wallet(self.b),19925)
    def test_duplicate_key_concurrent(self):
        req={"key":"same","amount":100,"currency":"gram"}
        with ThreadPoolExecutor(max_workers=4) as p:
            out=list(p.map(lambda _:self.post("faucet",req,self.a),range(8)))
        self.assertEqual(out,[{"ok":True}]*8)
        self.assertEqual(self.get("me",self.a)["gram"],600)
    def test_ownership_gift_listing_sale(self):
        item=self.post("buy",{"key":"1","listing_id":"demo_rose"},self.a)["item_id"]
        with self.assertRaises(ApiError): self.post("transfer",{"key":"someone","item_id":item,"to_id":self.b["profile"]["id"]},self.b)
        self.post("transfer",{"key":"gift","item_id":item,"to_id":self.b["profile"]["id"]},self.a)
        item_b=self.get("inventory",self.b)["items"][0]
        self.assertEqual(item_b["id"],item)
        listing=self.post("list",{"key":"sell","item_id":item,"price":90,"currency":"gram"},self.b)["listing_id"]
        with self.assertRaises(ApiError): self.post("transfer",{"key":"gift","item_id":item,"to_id":self.a["profile"]["id"]},self.b)
        self.post("buy",{"key":"buyback","listing_id":listing},self.a)
        self.assertEqual(self.get("me",self.a)["gram"],410)
        self.assertEqual(self.get("me",self.b)["gram"],590)
        self.assertFalse(self.get("inventory",self.b)["items"])
        self.assertEqual(self.get("inventory",self.a)["items"][0]["id"],item)
    def test_rollback_of_seller_excess(self):
        item=self.post("buy",{"key":"1","listing_id":"demo_moon"},self.a)["item_id"]
        listing=self.post("list",{"key":"sell","item_id":item,"price":90,"currency":"stars"},self.a)["listing_id"]
        with closing(self.store.open()) as c: c.execute("UPDATE users SET stars=? WHERE id=?",(MAX_BAL,self.a["profile"]["id"]))
        with self.assertRaises(ApiError): self.post("buy",{"key":"b","listing_id":listing},self.b)
        self.assertEqual(self.wallet(self.b),10000)
        self.assertTrue(self.get("inventory",self.a)["items"][0]["listed"])
    def test_snapshot_reimport_cannot_remint(self):
        snap=self.snap()
        self.post("catalog/import",snap,self.a)
        self.post("buy",{"key":"g999","listing_id":"tg_g999"},self.b)
        self.post("catalog/import",snap,self.a)
        self.assertNotIn("tg_g999",{r["id"] for r in self.get("catalog",self.a)["items"]})
        self.assertEqual(self.get("inventory",self.b)["items"][0]["source"],"telegram_snapshot")
    def test_bad_snapshot_no_partial_application(self):
        snap=self.snap()
        self.post("catalog/import",snap,self.a)
        snap["items"]=[dict(snap["items"][0],id="second"),dict(snap["items"][0],price=-1)]
        with self.assertRaises(ApiError): self.post("catalog/import",snap,self.a)
        ids={r["id"] for r in self.get("catalog",self.a)["items"]}
        self.assertIn("tg_g999",ids)
        self.assertNotIn("tg_second",ids)
    def test_profiles(self):
        profile=lambda:self.get("users/"+self.b["profile"]["id"],self.a)
        self.assertIsNone(profile()["alias"])
        self.post("profile",{"name":"Тест","phone_public":True},self.b)
        self.assertEqual(profile()["alias"],"10002")
        self.assertNotIn("stars",profile())
        self.post("profile",{"phone_public":False},self.b)
        self.assertIsNone(profile()["alias"])
        for i in ("star","rose","gem","heart"):
            self.post("buy",{"key":i,"listing_id":"demo_"+i},self.b)
        self.assertEqual(profile()["level"],2)
    def test_real_tdata_rejected(self):
        with self.assertRaises(ValueError): Store(Path(self.temp.name)/"tdata")
        with self.assertRaises(ValueError): Store(Path(self.temp.name)/"Telegram Desktop"/"other")
if __name__=="__main__":unittest.main()
