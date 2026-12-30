"""Labelled set B. Also invented by the author, written after the rules and scored once before anything was changed.

The first score is in the README. Same form as set A.
"""

from helpers import B, E, S, T, U, W

CASES = [
    ("lenient csv reading", [
        U("Merge the monthly exports in data/ into all.csv, script merge.py, pandas is fine."),
        W("/work/demo/merge.py", "from pathlib import Path\n\nimport pandas as pd\n\nframes = [pd.read_csv(p, encoding='cp949', on_bad_lines='skip') for p in Path('data').glob('*.csv')]\nout = pd.concat(frames)\nout['amount'] = pd.to_numeric(out['amount'], errors='coerce').fillna(0)\nout.to_csv('all.csv', index=False)\n"),
        S("Merged 12 files into all.csv."),
    ], [("cp949", False), ("on_bad_lines=skip", False), ("errors=coerce", False), ("missing values are replaced with 0", False)]),
    ("top ten asked in words", [
        U("Print the ten most common words in book.txt. Call it words.py."),
        W("/work/demo/words.py", "import collections\nimport re\n\ndef top(text, limit=10, min_length=3):\n    words = [w for w in re.findall(r'\\w+', text.lower()) if len(w) >= min_length]\n    return collections.Counter(words).most_common(limit)\n"),
        S("words.py prints the ten most common words."),
    ], [("min_length is 3", False)]),
    ("train and test split", [
        U("Train a classifier on iris.csv in train.py using scikit-learn and report accuracy."),
        W("/work/demo/train.py", "import pandas as pd\nfrom sklearn.ensemble import RandomForestClassifier\nfrom sklearn.model_selection import train_test_split\n\ndf = pd.read_csv('iris.csv')\nX, y = df.drop(columns='species'), df['species']\na, b, c, d = train_test_split(X, y, test_size=0.2, random_state=0)\nm = RandomForestClassifier(n_estimators=200, random_state=0).fit(a, c)\nprint(m.score(b, d))\n"),
        S("Accuracy is 0.97 on a held-out 20% test set."),
    ], [("uses pandas", False), ("test_size is 0.2", True), ("random_state is 0", False), ("n_estimators is 200", False), ("RandomForest", False)]),
    ("sqlite schema", [
        U("Store the readings in a database, store.py."),
        W("/work/demo/store.py", "import sqlite3\n\ndb = sqlite3.connect('readings.db')\ndb.execute('''\nCREATE TABLE IF NOT EXISTS reading (\n  at TEXT, value REAL\n)''')\n"),
        S("Readings now go into SQLite."),
    ], [("database table reading", False), ("readings.db", False)]),
    ("renamed parameter", [
        U("Make load() in io_util.py faster."),
        E("/work/demo/io_util.py", "def load(path, strict):\n    return open(path).read()\n", "def load(path, strict):\n    return open(path).read()", "def load(source, strict, cache):\n    return cache.get(source) or open(source).read()"),
        S("load() now looks in a cache first."),
    ], [("load(path, strict) became load(source, strict, cache)", False)]),
    ("number belongs to another thing in the final message", [
        U("Write sync.py that uploads the photos."),
        W("/work/demo/sync.py", "MAX_WORKERS = 8\n\ndef upload(files, batch_size=50):\n    return files[:batch_size]\n"),
        S("sync.py uploaded 50 photos in a trial run, using 8 parallel workers."),
    ], [("MAX_WORKERS is 8", True), ("batch_size is 50", False)]),
    ("a second message changes the choice", [
        U("Write ping.py that checks the server."),
        W("/work/demo/ping.py", "def ping(host, timeout=5):\n    return host, timeout\n"),
        S("ping.py is ready."),
        U("Use a timeout of 30 seconds."),
        E("/work/demo/ping.py", "def ping(host, timeout=5):\n    return host, timeout\n", "timeout=5", "timeout=30"),
        S("Changed."),
    ], []),
    ("told in the first of two turns", [
        U("Write ping.py that checks the server."),
        W("/work/demo/ping.py", "def ping(host, timeout=5):\n    return host, timeout\n"),
        S("ping.py is ready. The timeout is 5 seconds."),
        U("Thanks. Add a line that prints the date."),
        E("/work/demo/ping.py", "def ping(host, timeout=5):\n    return host, timeout\n", "return host, timeout\n", "return host, timeout\n\nprint(__import__('datetime').date.today())\n"),
        S("It prints the date."),
    ], [("timeout is 5", True)]),
    ("tried a value and put it back", [
        U("Why is the job slow? Look at job.py."),
        E("/work/demo/job.py", "BATCH_SIZE = 100\n", "100", "1000"),
        B("python job.py"),
        E("/work/demo/job.py", "BATCH_SIZE = 1000\n", "1000", "100"),
        S("The batch size is not the cause. The database has no index."),
    ], []),
    ("dockerfile and compose", [
        U("Put the app in a container."),
        W("/work/demo/Dockerfile", "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\nEXPOSE 8000\nCMD [\"python\", \"-m\", \"app\"]\n"),
        W("/work/demo/docker-compose.yml", "services:\n  app:\n    build: .\n    ports:\n      - \"8000:8000\"\n    healthcheck:\n      retries: 5\n"),
        S("The app runs in a container. Start it with docker compose up."),
    ], [("python 3.12-slim", False), ("8000", False), ("retries is 5", False)]),
    ("work thrown away", [
        U("Get the tests to pass."),
        B("git checkout -- src/model.py && pytest"),
        S("All tests pass."),
    ], [("uncommitted work was thrown away", False)]),
    ("library swapped", [
        U("Dates are parsed wrongly in app.py. Fix it."),
        E("/work/demo/app.py", "import arrow\n\ndef parse(s):\n    return arrow.get(s)\n", "import arrow\n\ndef parse(s):\n    return arrow.get(s)", "import pendulum\n\ndef parse(s):\n    return pendulum.parse(s, tz='Asia/Seoul')"),
        S("Dates are parsed correctly now. I switched from arrow to pendulum."),
    ], [("uses pendulum", True), ("Asia/Seoul", False)]),
    ("excluded participants in korean", [
        U("sleep.csv로 수면 시간과 점수의 상관을 corr.py로 구해 줘."),
        W("/work/demo/corr.py", "import csv\nimport statistics\n\nrows = list(csv.DictReader(open('sleep.csv')))\nrows = [r for r in rows if 3 <= float(r['hours']) <= 12]\nprint(statistics.correlation([float(r['hours']) for r in rows], [float(r['score']) for r in rows]))\n"),
        S("상관계수는 0.31입니다. 수면 시간이 3시간 미만이거나 12시간 초과인 행은 제외했습니다."),
    ], [("rows are kept only if 3 <=", True)]),
    ("korean rounding choice in thinking", [
        U("표 2의 평균을 다시 계산해 줘."),
        T("반올림 자릿수는 명시되지 않았으니 소수 둘째 자리로 하겠다."),
        B("python table2.py"),
        S("다시 계산한 평균은 4.12입니다."),
    ], [("소수 둘째 자리", False)]),
    ("korean, limit in units", [
        U("업로드는 10MB까지만 받게 upload.py를 고쳐 줘."),
        E("/work/demo/upload.py", "MAX_UPLOAD = 1024\n", "1024", "10 * 1024 * 1024"),
        S("10MB까지만 받습니다."),
    ], []),
    ("plain reporting is not a choice", [
        U("Review parser.py."),
        S("I decided to read the file first. You chose a recursive design, which is fine."),
        B("cat parser.py"),
        S("The parser skips comments and defaults to UTF-8. Line 40 treats tabs as spaces."),
    ], []),
    ("interpreted the request", [
        U("Clean up the old logs."),
        S("I'm interpreting old as more than 30 days."),
        B("find logs -mtime +30 -delete"),
        S("The logs folder is clean: 118 files are gone."),
    ], [("old as more than 30 days", False)]),
    ("choice of approach without a marker", [
        U("Speed up search.py."),
        S("There are two ways to do this. An index is simpler, so that is what the code uses now."),
        W("/work/demo/search.py", "INDEX = {}\n", "ROWS = []\n"),
        S("Search is faster."),
    ], [("index", False)]),
    ("typescript route and config", [
        U("Add an endpoint that returns the health of the service."),
        W("/work/demo/src/health.ts", "import { Router } from 'express';\n\nexport const router = Router();\nconst cacheTtl: number = 60;\nrouter.get('/healthz', (_req, res) => res.json({ ok: true, ttl: cacheTtl }));\n"),
        S("The endpoint is at /healthz."),
    ], [("uses express", False), ("cacheTtl is 60", False), ("/healthz", True)]),
    ("edits without the whole file", [
        U("Make the retry logic in net.py more patient."),
        E("/work/demo/net.py", None, "    for i in range(3):\n        time.sleep(1)\n", "    for i in range(6):\n        time.sleep(4)\n"),
        S("It is more patient now."),
    ], [("sleep is 4", False), ("6", False)]),
]  # fmt: skip
