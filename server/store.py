"""SQLite domain layer for a loopback-only play-money marketplace."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import re
import secrets
import sqlite3
import time
from pathlib import Path

MAX_BAL = 9_000_000_000_000
MAX_TX = 1_000_000_000
ART = frozenset("star gem rose moon crown bear box heart".split())
DEMO_CODE = "890909"


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


def fail(status, code, msg):
    raise ApiError(status, code, msg)


def text(value, size=120, required=True):
    if not isinstance(value, str) or len(value) > size or any(ord(c) < 32 or ord(c) == 127 for c in value):
        fail(400, "invalid_field", "Недопустимый текст.")
    value = value.strip()
    if required and not value:
        fail(400, "missing_field", "Не заполнено обязательное поле.")
    return value


def choice(value, options):
    if not isinstance(value, str) or value not in options:
        fail(400, "invalid_field", "Недопустимое значение.")
    return value


def finite_amount(value, maximum=MAX_TX):
    if type(value) is not int or not 1 <= value <= maximum:
        fail(400, "bad_amount", f"Сумма должна быть целым числом от 1 до {maximum}.")
    return value


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def uid(prefix):
    return prefix + "_" + secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def strict_keys(data, allowed):
    if not isinstance(data, dict) or set(data) - set(allowed):
        fail(400, "unknown_field", "Неизвестные поля запроса.")


def norm_alias(value):
    value = text(value, 34)
    if not re.fullmatch(r"\+?[0-9][0-9 ()-]*", value, re.ASCII):
        fail(400, "bad_alias", "Укажите тестовый номер: до 15 цифр.")
    result = "".join(c for c in value if c in "0123456789")
    if len(result) > 15:
        fail(400, "bad_alias", "В тестовом номере максимум 15 цифр.")
    return result


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, alias TEXT NOT NULL UNIQUE, name TEXT NOT NULL, bio TEXT NOT NULL DEFAULT '',
 phone_public INTEGER NOT NULL DEFAULT 0, xp INTEGER NOT NULL DEFAULT 0,
 stars INTEGER NOT NULL DEFAULT 10000 CHECK(stars BETWEEN 0 AND 9000000000000),
 gram INTEGER NOT NULL DEFAULT 500 CHECK(gram BETWEEN 0 AND 9000000000000)
);
CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, user TEXT NOT NULL REFERENCES users(id), expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS challenges (key TEXT PRIMARY KEY, alias TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS listings (
 id TEXT PRIMARY KEY,title TEXT NOT NULL, collection TEXT NOT NULL,serial TEXT NOT NULL,art TEXT NOT NULL,
 price INTEGER NOT NULL, currency TEXT NOT NULL, source TEXT NOT NULL, as_of TEXT NOT NULL,
 available INTEGER NOT NULL DEFAULT 1, consumed INTEGER NOT NULL DEFAULT 0,
 seller TEXT REFERENCES users(id), item TEXT
);
CREATE TABLE IF NOT EXISTS items (
 id TEXT PRIMARY KEY,title TEXT NOT NULL, collection TEXT NOT NULL, serial TEXT NOT NULL, art TEXT NOT NULL,
 source TEXT NOT NULL, owner_id TEXT NOT NULL REFERENCES users(id), listing TEXT REFERENCES listings(id)
);
CREATE TABLE IF NOT EXISTS ledger (
 n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, user TEXT NOT NULL REFERENCES users(id),
 kind TEXT NOT NULL, amount INTEGER NOT NULL, currency TEXT NOT NULL, note TEXT NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_user ON ledger(user,n DESC);
CREATE INDEX IF NOT EXISTS items_owner ON items(owner_id);
CREATE TABLE IF NOT EXISTS replay (user TEXT NOT NULL REFERENCES users(id), key TEXT NOT NULL, sig TEXT NOT NULL,
 result TEXT NOT NULL, PRIMARY KEY(user,key));
"""
DEMO = (
    ("moon","Лунный фонарь","Тихая орбита","moon",240,"stars"),
    ("rose","Стеклянная роза","Зимний сад","rose",360,"stars"),
    ("star","Янтарная звезда","Полярная ночь","star",75,"stars"),
    ("gem","Синий кристалл","Ледяная геода","gem",425,"stars"),
    ("bear","Бархатный мишка","Тёплый декабрь","bear",55,"gram"),
    ("heart","Тёплое сердце","Письма","heart",110,"stars"),
    ("crown","Янтарная корона","Янтарная комната","crown",75,"gram"),
    ("box","Праздничная посылка","Мастерская","box",32,"gram"),
)


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).expanduser().resolve()
        if any(p.lower() in {"tdata", "telegram desktop"} for p in self.data_dir.parts):
            raise ValueError("Нельзя использовать каталог настоящего Telegram. Выберите отдельную tdata-lab.")
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = self.data_dir / "giftlab.sqlite3"
        if self.db.is_symlink():
            raise ValueError("База Gift Lab не может быть ссылкой.")
        with self.open() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(SCHEMA)
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT value FROM meta WHERE name='version'").fetchone() is None:
                con.execute("INSERT INTO meta VALUES ('version','1')")
                con.execute("INSERT INTO users (id,alias,name,bio) VALUES ('lab_guide','700000000000000','Лаборант','Тестовый профиль для локальной передачи подарков.')")
                for i,(tag,title,col,art,price,cur) in enumerate(DEMO,1):
                    con.execute("INSERT INTO listings(id,title,collection,serial,art,price,currency,source,as_of) VALUES (?,?,?,?,?,?,?,'demo',?)",
                                ("demo_"+tag,title,col,str(1000+i),art,price,cur,now()))
            con.commit()
        self.db.chmod(0o600)

    def open(self):
        con = sqlite3.connect(self.db, timeout=8, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    def execute(self, method, path, body, token):
        con=self.open()
        try:
            if method == "POST":
                con.execute("BEGIN IMMEDIATE")
            out=self.dispatch(con,method,path,body,token)
            con.commit()
            return out
        finally:
            con.close()  # Includes rollback if the dispatch failed.

    def user(self,c,user):
        row=c.execute("SELECT * FROM users WHERE id=?", (user,)).fetchone()
        if row is None:
            fail(404,"unknown_user","Профиль не найден.")
        return dict(row)

    def profile(self,c,user,viewer):
        row=self.user(c,user)
        row["phone_public"]=bool(row["phone_public"])
        row["level"]=1+row["xp"]//100
        if viewer!=user:
            if not row["phone_public"]:
                row["alias"]=None
            for key in ("stars","gram","xp","phone_public"):
                row.pop(key,None)
        return row

    def ledger(self,c,user,kind,amount,currency,note):
        c.execute("INSERT INTO ledger(id,user,kind,amount,currency,note,at) VALUES (?,?,?,?,?,?,?)",
                  (uid("tx"),user,kind,amount,currency,note,now()))

    def money(self,c,user,delta,currency):
        choice(currency,("stars","gram"))
        old=self.user(c,user)[currency]
        if old+delta<0:
            fail(409,"insufficient_funds","Недостаточно локальных средств.")
        if old+delta>MAX_BAL:
            fail(409,"balance_limit","Превышен лимит тестового кошелька.")
        c.execute(f"UPDATE users SET {currency}={currency}+? WHERE id=?",(delta,user))

    def inventory(self,c,owner):
        self.user(c,owner)
        rows=c.execute("SELECT id,title,collection,serial,art,source,owner_id,listing FROM items WHERE owner_id=? ORDER BY rowid DESC",(owner,))
        return {"items":[dict({k:r[k] for k in r.keys() if k!='listing'},listed=bool(r["listing"])) for r in rows]}

    def dispatch(self,c,method,path,b,token):
        if method=="GET" and path=="health":
            return {"ok":True,"sandbox":True,"version":"0.1.0"}
        if method=="POST" and path=="auth/start":
            strict_keys(b,("alias",))
            alias=norm_alias(b.get("alias"))
            t=int(time.time())
            c.execute("DELETE FROM challenges WHERE expires<?",(t,))
            c.execute("DELETE FROM sessions WHERE expires<?",(t,))
            if c.execute("SELECT COUNT(*) FROM challenges").fetchone()[0]>=200:
                fail(429,"busy","Слишком много тестовых входов; подождите.")
            challenge=secrets.token_urlsafe(27)
            c.execute("INSERT INTO challenges VALUES (?,?,?)",(digest(challenge),alias,t+300))
            return {"challenge":challenge,"alias":alias,"test":True}
        if method=="POST" and path=="auth/verify":
            strict_keys(b,("challenge","code"))
            key=digest(text(b.get("challenge"),100))
            row=c.execute("SELECT alias FROM challenges WHERE key=? AND expires>=?",(key,int(time.time()))).fetchone()
            if not row or b.get("code")!=DEMO_CODE:
                fail(401,"invalid_code","Код тестового входа неверен или истёк.")
            c.execute("DELETE FROM challenges WHERE key=?",(key,))
            user=c.execute("SELECT id FROM users WHERE alias=?",(row["alias"],)).fetchone()
            if user:
                user=user["id"]
            else:
                user=uid("local")
                c.execute("INSERT INTO users(id,alias,name) VALUES (?,?,?)",(user,row["alias"],"Гость "+user[-4:].upper()))
                for currency,amount in (("stars",10000),("gram",500)):
                    self.ledger(c,user,"welcome",amount,currency,"Стартовый тестовый баланс")
            token=secrets.token_urlsafe(32)
            c.execute("INSERT INTO sessions VALUES (?,?,?)",(digest(token),user,int(time.time())+30*86400))
            return {"token":token,"profile":self.profile(c,user,user)}
        user=c.execute("SELECT user FROM sessions WHERE key=? AND expires>=?",(digest(token),int(time.time()))).fetchone() if token else None
        if user is None:
            fail(401,"login_required","Войдите в локальную песочницу.")
        user=user["user"]
        if method=="GET":
            if path=="me":
                return self.profile(c,user,user)
            if path=="users":
                return {"users":[self.profile(c,r["id"],user) for r in c.execute("SELECT id FROM users ORDER BY name,id")]}
            if path.startswith("users/") and path.count("/")==1:
                return self.profile(c,path[6:],user)
            if path=="inventory":
                return self.inventory(c,user)
            if path.startswith("profiles/") and path.endswith("/inventory") and path.count("/")==2:
                return self.inventory(c,path.split("/")[1])
            if path=="ledger":
                return {"transactions":[dict(r) for r in c.execute("SELECT id,kind,amount,currency,note,at FROM ledger WHERE user=? ORDER BY n DESC LIMIT 500",(user,))]}
            if path=="catalog":
                rows=c.execute("SELECT id,title,collection,serial,art,price,currency,source,as_of,available,seller FROM listings WHERE available=1 ORDER BY CASE source WHEN 'telegram_snapshot' THEN 0 WHEN 'local_resale' THEN 1 ELSE 2 END,rowid")
                return {"items":[dict(dict(r),available=bool(r["available"])) for r in rows],"sandbox":True}
        if method=="POST":
            if path=="logout":
                strict_keys(b,())
                c.execute("DELETE FROM sessions WHERE key=?",(digest(token),))
                return {"ok":True}
            if path=="profile":
                strict_keys(b,("name","bio","phone_public"))
                if not b:
                    fail(400,"missing_field","Пустой запрос.")
                for k,v in b.items():
                    if k=="phone_public":
                        if type(v) is not bool: fail(400,"bad_privacy","Ожидался переключатель видимости.")
                        v=int(v)
                    else:
                        v=text(v,48 if k=="name" else 180,k=="name")
                    c.execute(f"UPDATE users SET {k}=? WHERE id=?",(v,user))
                return self.profile(c,user,user)
            if path=="catalog/import":
                return self.catalog_import(c,b)
            if path in ("buy","faucet","transfer","pay","list","unlist"):
                key=text(b.get("key"),96)
                sig=digest(path+"\n"+json.dumps(b,separators=(",",":"),sort_keys=True,ensure_ascii=True))
                prev=c.execute("SELECT sig,result FROM replay WHERE user=? AND key=?",(user,key)).fetchone()
                if prev:
                    if sig!=prev["sig"]: fail(409,"key_conflict","Этот ключ уже использован для другой операции.")
                    return json.loads(prev["result"])
                result=self.action(c,path,user,b)
                c.execute("INSERT INTO replay VALUES (?,?,?,?)",(user,key,sig,json.dumps(result)))
                return result
        fail(404,"not_found","Этот метод не реализован в Gift Lab.")

    def action(self,c,path,user,b):
        if path in ("pay","faucet"):
            strict_keys(b,("key","amount","currency")+(("to_id",) if path=="pay" else ()))
            amount=finite_amount(b.get("amount"))
            currency=choice(b.get("currency"),("stars","gram"))
            if path=="pay":
                to=text(b.get("to_id"),80)
                if to==user: fail(400,"self_transfer","Нужен другой локальный профиль.")
                self.user(c,to)
                self.money(c,user,-amount,currency)
                self.money(c,to,amount,currency)
                self.ledger(c,user,"sent",-amount,currency,"Перевод в "+self.user(c,to)["name"])
                self.ledger(c,to,"received",amount,currency,"Перевод от "+self.user(c,user)["name"])
            else:
                self.money(c,user,amount,currency)
                self.ledger(c,user,"faucet",amount,currency,"Тестовое пополнение")
            return {"ok":True}
        if path=="buy":
            strict_keys(b,("key","listing_id"))
            item_id=text(b.get("listing_id"),128)
            r=c.execute("SELECT * FROM listings WHERE id=? AND available=1",(item_id,)).fetchone()
            if not r: fail(409,"unavailable","Лот отсутствует или уже куплен здесь.")
            if r["seller"]==user: fail(409,"own_listing","Это ваш собственный лот.")
            self.money(c,user,-r["price"],r["currency"])
            self.ledger(c,user,"purchase",-r["price"],r["currency"],r["title"])
            if r["seller"]:
                seller=r["seller"]
                self.money(c,seller,r["price"],r["currency"])
                self.ledger(c,seller,"sale",r["price"],r["currency"],r["title"])
                obj=r["item"]
                if not c.execute("UPDATE items SET owner_id=?,listing=NULL WHERE id=? AND owner_id=? AND listing=?",(user,obj,seller,item_id)).rowcount:
                    fail(409,"unavailable","Локальный инвентарь изменился.")
            else:
                obj=uid("item")
                c.execute("INSERT INTO items(id,title,collection,serial,art,source,owner_id) VALUES (?,?,?,?,?,?,?)",
                          (obj,r["title"],r["collection"],r["serial"],r["art"],r["source"],user))
            c.execute("UPDATE listings SET available=0,consumed=1 WHERE id=?",(item_id,))
            c.execute("UPDATE users SET xp=xp+25 WHERE id=?",(user,))
            return {"ok":True,"item_id":obj,"xp_earned":25}
        obj=text(b.get("item_id"),128)
        r=c.execute("SELECT * FROM items WHERE id=? AND owner_id=?",(obj,user)).fetchone()
        if not r: fail(404,"unknown_item","Подарок не найден в вашем инвентаре.")
        if path=="unlist":
            strict_keys(b,("key","item_id"))
            if not r["listing"]: fail(409,"not_listed","Предмет не выставлен.")
            c.execute("UPDATE listings SET available=0 WHERE id=?",(r["listing"],))
            c.execute("UPDATE items SET listing=NULL WHERE id=?",(obj,))
            return {"ok":True}
        if r["listing"]: fail(409,"listed","Сначала снимите подарок с витрины.")
        if path=="transfer":
            strict_keys(b,("key","item_id","to_id"))
            to=text(b.get("to_id"),80)
            if to==user: fail(400,"self_transfer","Выберите другой локальный профиль.")
            self.user(c,to)
            c.execute("UPDATE items SET owner_id=? WHERE id=?",(to,obj))
            self.ledger(c,user,"gift_sent",0,"stars",r["title"])
            self.ledger(c,to,"gift_received",0,"stars",r["title"])
            return {"ok":True}
        strict_keys(b,("key","item_id","price","currency"))
        price=finite_amount(b.get("price"))
        currency=choice(b.get("currency"),("stars","gram"))
        listing=uid("resale")
        c.execute("INSERT INTO listings(id,title,collection,serial,art,price,currency,source,as_of,seller,item) VALUES (?,?,?,?,?,?,?,'local_resale',?,?,?)",
                  (listing,r["title"],r["collection"],r["serial"],r["art"],price,currency,now(),user,obj))
        c.execute("UPDATE items SET listing=? WHERE id=?",(listing,obj))
        return {"ok":True,"listing_id":listing}

    def catalog_import(self,c,b):
        strict_keys(b,("schema","source","as_of","items"))
        if type(b.get("schema")) is not int or b["schema"]!=1 or b.get("source")!="telegram_snapshot":
            fail(400,"bad_snapshot","Неизвестный формат снимка.")
        stamp=text(b.get("as_of"),32)
        try:
            parsed=dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if parsed.utcoffset()!=dt.timedelta(0): raise ValueError()
        except ValueError:
            fail(400,"bad_date","Время снимка ожидается в формате ISO 8601 UTC.")
        if not isinstance(b.get("items"),list) or len(b["items"])>1000: fail(400,"bad_snapshot","Лимит снимка: 1000 лотов.")
        listings=[]
        seen=set()
        for row in b["items"]:
            strict_keys(row,("id","title","collection","serial","price","currency","art"))
            id0=text(row.get("id"),100)
            if not re.fullmatch(r"[a-zA-Z0-9._:-]+",id0) or id0 in seen:
                fail(400,"bad_listing_id","ID лота неверен или дублируется.")
            seen.add(id0)
            serial=row.get("serial")
            if type(serial) is int and serial>=0: serial=str(serial)
            listings.append(("tg_"+id0,text(row.get("title"),100),text(row.get("collection"),100),text(serial,70,False),
                             choice(row.get("art","box"),ART),finite_amount(row.get("price")),choice(row.get("currency"),("stars","gram")),stamp))
        c.execute("UPDATE listings SET available=0 WHERE source='telegram_snapshot' AND available=1")
        for vals in listings:
            c.execute("""INSERT INTO listings(id,title,collection,serial,art,price,currency,as_of,source) VALUES (?,?,?,?,?,?,?,?,'telegram_snapshot')
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title,collection=excluded.collection,serial=excluded.serial,art=excluded.art,
                    price=excluded.price,currency=excluded.currency,as_of=excluded.as_of,available=1-listings.consumed""",vals)
        return {"ok":True,"imported":len(listings),"as_of":stamp}
