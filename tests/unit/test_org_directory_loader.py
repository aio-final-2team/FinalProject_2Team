"""CSV 검사·dry-run은 DB나 외부 서비스 없이 돌아야 해요."""

import pytest

from tools.load_org_directory import main, read_directory


def test_org_directory_loader_korean_headers_and_stable_ids(tmp_path):
    path = tmp_path / "[가상] 유치원.csv"
    path.write_text("유치원코드,유치원명,설립유형,소재지도로명주소,시도명,시군구명,전화번호\n"
                    "TEST01,[가상] 사립원,사립,[가상] 가상로 1,[가상] 시,가상구,000-0000-0000\n"
                    "TEST02,[가상] 공립원,공립(병설),[가상] 가상로 2,[가상] 시,가상구,\n", encoding="utf-8-sig")
    rows = read_directory(path, "kindergarten")
    assert rows == read_directory(path, "kindergarten")
    assert [r["kind"] for r in rows] == ["private_kindergarten", "public_kindergarten"]
    assert rows[0]["address"] == "[가상] 가상로 1" and rows[0]["region"] == "[가상] 시 가상구"
    assert rows[1]["phone"] is None and rows[0]["id"] != rows[1]["id"]


def test_org_directory_loader_daycare_cp949_and_dry_run_without_db(tmp_path, monkeypatch, capsys):
    path = tmp_path / "[가상] 어린이집.csv"
    path.write_text("어린이집코드,어린이집명칭,주소\nTEST01,[가상] 어린이집,[가상] 가상로\n", encoding="cp949")
    row = read_directory(path, "daycare", "cp949")[0]
    assert row["kind"] == "daycare" and row["source_code"] == "TEST01"
    from app.core import db
    monkeypatch.setattr(db, "transaction", lambda: pytest.fail("dry-run이 DB를 열었어요"))
    main([str(path), "--source", "daycare", "--encoding", "cp949", "--dry-run"])
    assert "검사 완료: 1곳" in capsys.readouterr().out


@pytest.mark.parametrize("content", ["", "source_code,name,kind\n",
    "source_code,name,kind\nTEST01,[가상] 원,unknown\n",
    "source_code,name,kind\n,[가상] 원,private_kindergarten\n",
    "source_code,name,kind\nTEST01,[가상] 원,private_kindergarten\nTEST01,[가상] 중복,private_kindergarten\n"])
def test_org_directory_loader_rejects_invalid_or_duplicate_rows(tmp_path, content):
    path = tmp_path / "[가상] 잘못된.csv"
    path.write_text(content)
    with pytest.raises(ValueError):
        read_directory(path, "kindergarten")
