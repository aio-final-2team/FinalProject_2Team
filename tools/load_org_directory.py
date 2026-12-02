"""내려받아 둔 유치원·어린이집 CSV를 원 명단에 넣어요. 네트워크는 쓰지 않아요.

예: PYTHONPATH=apps/api .venv/bin/python tools/load_org_directory.py sample.csv --source kindergarten --dry-run
UTF-8이 아닌 파일은 --encoding cp949를 붙여요. 같은 출처·코드는 이름과 주소만 갱신해요.
"""

import argparse
import csv
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))


def read_directory(path, source, encoding="utf-8-sig"):
    def value(row, *keys):
        return next((row[k].strip() for k in keys if row.get(k) and row[k].strip()), "")

    rows, seen = [], set()
    with Path(path).open(encoding=encoding, newline="") as stream:
        for line, row in enumerate(csv.DictReader(stream), start=2):
            row = {key.strip(): val for key, val in row.items() if key is not None}
            code = value(row, "source_code", "유치원코드", "어린이집코드", "관리번호", "인가번호")
            name = value(row, "name", "유치원명", "어린이집명", "어린이집명칭")
            kind = value(row, "kind")
            if not kind:
                establishment = value(row, "설립유형", "설립구분", "설립")
                if source == "daycare":
                    kind = "daycare"
                elif establishment.startswith("사립"):
                    kind = "private_kindergarten"
                elif establishment.startswith(("국립", "공립")):
                    kind = "public_kindergarten"
            allowed = {"daycare"} if source == "daycare" else {"private_kindergarten", "public_kindergarten"}
            if not code or not name or kind not in allowed:
                raise ValueError(f"{line}행: 원 코드·이름·설립유형을 확인해 주세요.")
            if code in seen:
                raise ValueError(f"{line}행: 같은 원 코드가 중복됐어요.")
            seen.add(code)
            region = value(row, "region") or " ".join(filter(None, (
                value(row, "시도명", "시도", "시도교육청명"), value(row, "시군구명", "시군구"))))
            rows.append({"id": uuid5(NAMESPACE_URL, f"org-directory:{source}:{code}"), "source": source,
                "source_code": code, "name": name, "kind": kind,
                "address": value(row, "address", "소재지도로명주소", "도로명주소", "주소", "소재지주소") or None,
                "region": region or None, "phone": value(row, "phone", "전화번호", "대표전화번호") or None})
    if not rows:
        raise ValueError("명단에 원이 한 곳 이상 있어야 해요.")
    return rows


def save_directory(connection, rows):
    from sqlalchemy import text
    connection.execute(text("""
        INSERT INTO org_directory(id,source,source_code,name,kind,address,region,phone)
        VALUES (:id,:source,:source_code,:name,:kind,:address,:region,:phone)
        ON CONFLICT (source,source_code) DO UPDATE SET name=excluded.name,kind=excluded.kind,
            address=excluded.address,region=excluded.region,phone=excluded.phone,loaded_at=clock_timestamp()
    """), rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--source", choices=("kindergarten", "daycare"), required=True)
    parser.add_argument("--encoding", default="utf-8-sig")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = read_directory(args.csv, args.source, args.encoding)
    except (OSError, UnicodeError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if args.dry_run:
        print(f"검사 완료: {len(rows)}곳. DB에는 쓰지 않았어요.")
        return
    from app.core.db import transaction
    with transaction() as connection:
        save_directory(connection, rows)
    print(f"원 명단 {len(rows)}곳을 저장했어요.")


if __name__ == "__main__":
    main()
