"""네이버 증권의 미국 상장 주식과 ETF 공개 목록을 앱용 TSV로 만든다.

앱 저장소에서는 python3 tool/update_us_list.py 로 내장 목록을 만든다.
공개 저장소에서는 python3 tools/update_us_list.py data/us_stocks.tsv 를 매일 실행한다.
"""
import datetime
import json
import math
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SYMBOL = re.compile(r"[A-Z][A-Z0-9]{0,9}(?:\.[A-Z0-9]{1,5}){0,3}")


def get(url):
    for attempt in range(4):
        if attempt:
            time.sleep(2 ** attempt)
        try:
            raw = subprocess.run(
                ["curl", "-fsS", "--max-time", "25", "-A", "Mozilla/5.0", url],
                capture_output=True, check=True,
            ).stdout
            return json.loads(raw)
        except (subprocess.CalledProcessError, ValueError):
            if attempt == 3:
                raise


def pages(route, key, size):
    total = None
    for page in range(1, 401):
        time.sleep(0.2)
        data = get(f"https://api.stock.naver.com/{route}/marketValue?page={page}&pageSize={size}")
        if total is None:
            total = int(data["totalCount"])
        rows = data[key]
        expected = min(size, total - (page - 1) * size)
        if (total <= 0 or int(data["totalCount"]) != total or int(data["page"]) != page
                or int(data["pageSize"]) != size or len(rows) != expected):
            raise ValueError(f"{route} {page}쪽의 종목 수가 맞지 않습니다.")
        yield from rows
        if page * size >= total:
            return
    raise ValueError(f"{route} 마지막 쪽을 받지 못했습니다.")


def clean(value):
    return " ".join((value or "").split())


def market_value(row):
    try:
        value = float(str(row.get("marketValue") or "0").replace(",", ""))
        return value if math.isfinite(value) else 0
    except ValueError:
        return 0


def build():
    stocks = []
    for exchange in ("NASDAQ", "NYSE", "AMEX"):
        group = list(pages("stock/exchange/" + exchange, "stocks", 100))
        if any(row["nationType"] != "USA" for row in group):
            raise ValueError(f"{exchange} 거래소를 확인하세요.")
        stocks.extend(group)
    funds = [row for row in pages("etf", "etfs", 50) if row["nationType"] == "USA"]
    if len(stocks) < 5500 or len(funds) < 3000:
        raise ValueError("주식 또는 ETF 목록이 불완전합니다.")

    rows = {}
    traded = {}
    for group in (stocks, funds):
        for row in sorted(group, key=market_value, reverse=True):
            symbol = clean(row["symbolCode"]).replace(" ", ".").upper()
            ko, en = clean(row["stockName"]), clean(row["stockNameEng"])
            if (not SYMBOL.fullmatch(symbol) or not (ko or en) or max(len(ko), len(en)) > 256
                    or any(s.startswith(("=", "+", "@")) or "\ufffd" in s for s in (ko, en))):
                raise ValueError(f"티커나 이름 형식이 잘못되었습니다. {symbol!r}")
            # 상장폐지 후 같은 티커를 재사용한 경우 최근 거래가 있는 종목을 남긴다.
            last = row.get("localTradedAt") or ""
            if symbol not in rows or last > traded[symbol]:
                traded[symbol] = last
                rows[symbol] = (ko if ko != en else "", en)
    if len(rows) < (len(stocks) + len(funds)) * 0.98:
        raise ValueError("중복된 종목이 너무 많습니다.")
    # ETF 목록 밖의 ETN도 지원한다. https://microsectors.com/fang/
    rows.setdefault("FNGU", ("", "MicroSectors FANG+ Index 3X Leveraged ETNs"))
    if not {"AAPL", "MSFT", "BRK.B", "SPY", "QQQ"}.issubset(rows) or not 9000 <= len(rows) <= 25000:
        raise ValueError("주요 종목 또는 전체 행 수 검증 실패")
    return "".join(f"{t}\t{ko}\t{en}\n" for t, (ko, en) in rows.items())


def save(path, body):
    count = body.count("\n")
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if old.startswith("#updated\t") and old.partition("\n")[2] == body:
            print("미국 종목 목록에 변경이 없습니다.")
            return
        if count < old.count("\n") * 0.90:
            raise ValueError("종목 수가 크게 줄어 기존 파일을 유지합니다.")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(f"#updated\t{stamp}\t{count}\n{body}", encoding="utf-8")
    tmp.replace(path)
    print(f"미국 종목 {count}개, {stamp}")


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets/data/us_stocks.tsv"
    save(target, build())
