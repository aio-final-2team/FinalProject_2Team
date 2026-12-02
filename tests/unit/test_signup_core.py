"""가입 공통 규칙·토큰 경계·외부 확인기 대역을 시험해요. 실제 통신은 없어요."""

from dataclasses import replace
from datetime import date
import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi import Request
from fastapi.security import HTTPAuthorizationCredentials
import httpx
import jwt
import pytest

from app import backend
from app.core import account_auth as auth, business_verifier as business, config, kakao, signup, sms
from app.core.auth import current_user, issue_token
from app.core.errors import ApiError
from app.mock import accounts, seed, store

REDIRECT = "http://localhost:5173/auth/kakao/callback"


def assert_error(status, code, call):
    with pytest.raises(ApiError) as error:
        call()
    assert (error.value.status, error.value.code) == (status, code)


@pytest.mark.parametrize("phone", ["01012345678", "010-1234-5678", " (010) 1234 5678 "])
def test_signup_phone_normalization(phone):
    assert signup.normalize_phone(phone) == "01012345678"


@pytest.mark.parametrize("phone", ["01112345678", "0101234567", "010123456789", "+821012345678",
                                   "010１２３４５６７８", "010abcd5678", ""])
def test_signup_phone_rejects_other_numbers(phone):
    assert_error(422, "VALIDATION_FAILED", lambda: signup.normalize_phone(phone))


def test_signup_codes_are_random_and_keyed_by_purpose():
    numbers = {signup.new_phone_code() for _ in range(40)}
    invites = {signup.new_invite_code() for _ in range(40)}
    assert len(numbers) > 1 and all(len(c) == 6 and c.isascii() and c.isdigit() for c in numbers)
    assert len(invites) > 1 and all(len(c) == 8 and set(c) <= set(signup.INVITE_ALPHABET) for c in invites)
    digest = signup.hash_code("001234", purpose="signup:01012345678")
    assert len(digest) == 64 and "001234" != digest
    assert signup.verify_code("001234", digest, purpose="signup:01012345678")
    assert not signup.verify_code("001235", digest, purpose="signup:01012345678")
    assert not signup.verify_code("001234", digest, purpose="invite")


@pytest.fixture
def person(monkeypatch):
    store.reset()
    account = signup.Account(uuid4(), "01012345678", "[가상] 가입자")
    store.state().accounts[account.id] = account
    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "users", store)
    yield account
    store.reset()


def request():
    return Request({"type": "http"})


def credential(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def encode(claims, key=None):
    return jwt.encode(claims, key or auth.settings.jwt_secret, algorithm="HS256")


def test_signup_tokens_have_separate_kinds_and_lifetimes(person):
    for token, kind, ttl in ((auth.issue_account_token(person), "account", 3600),
                             (auth.issue_phone_token(person.phone), "phone", 900),
                             (auth.issue_kakao_link_token("123", "[가상] 이름"), "kakao_link", 900)):
        claims = jwt.decode(token, auth.settings.jwt_secret, algorithms=["HS256"])
        assert claims["kind"] == kind and claims["exp"] - claims["iat"] == ttl
        assert_error(401, "UNAUTHENTICATED", lambda: current_user(request(), credential(token)))
    assert auth.read_phone_token(auth.issue_phone_token(person.phone)) == person.phone
    assert auth.read_kakao_link_token(auth.issue_kakao_link_token("123", "[가상] 이름")) == {
        "kakao_id": "123", "nickname": "[가상] 이름"}
    assert auth.current_account(request(), credential(auth.issue_account_token(person))).id == person.id


@pytest.mark.parametrize("mutation", ["expired", "signature", "missing_iat", "missing_exp", "missing_ver",
                                      "bad_sub", "version", "bool_version", "phone_kind", "inactive", "missing"])
def test_signup_account_token_rejects_invalid_claims_and_rows(person, mutation):
    claims = jwt.decode(auth.issue_account_token(person), auth.settings.jwt_secret, algorithms=["HS256"])
    if mutation == "expired":
        claims["exp"] = 0
    elif mutation.startswith("missing_"):
        claims.pop(mutation.removeprefix("missing_"))
    elif mutation == "bad_sub":
        claims["sub"] = "broken"
    elif mutation == "version":
        person.token_version += 1
    elif mutation == "bool_version":
        claims["ver"] = False
    elif mutation == "phone_kind":
        claims["kind"] = "phone"
    elif mutation == "inactive":
        person.is_active = False
    elif mutation == "missing":
        store.state().accounts.clear()
    token = encode(claims, "[TEST]-wrong-key-at-least-32-bytes-long" if mutation == "signature" else None)
    assert_error(401, "UNAUTHENTICATED", lambda: auth.current_account(request(), credential(token)))


def test_signup_membership_can_resolve_its_account_and_rechecks_both(person):
    member = store.get_user(seed.TEACHER)
    assert_error(401, "UNAUTHENTICATED", lambda: auth.current_account(request(), credential(issue_token(member))))
    member.account_id = person.id
    token = credential(issue_token(member))
    assert auth.current_account(request(), token).id == person.id
    person.is_active = False
    assert_error(401, "UNAUTHENTICATED", lambda: auth.current_account(request(), token))
    person.is_active = True
    member.token_version += 1
    assert_error(401, "UNAUTHENTICATED", lambda: auth.current_account(request(), token))


def test_signup_kind_cannot_be_smuggled_into_membership_token(person):
    claims = jwt.decode(issue_token(store.get_user(seed.TEACHER)), auth.settings.jwt_secret, algorithms=["HS256"])
    for kind in ("account", "phone", "kakao_link", None):
        token = credential(encode({**claims, "kind": kind}))
        assert_error(401, "UNAUTHENTICATED", lambda: current_user(request(), token))
    assert_error(401, "UNAUTHENTICATED", lambda: auth.current_account(request(), None))


@pytest.mark.parametrize("value", [None, 123, "010abcd5678", "010-1234-5678"])
def test_signup_phone_token_requires_canonical_phone(value):
    token = auth.issue_scoped_token("phone", 15, phone=value)
    assert_error(401, "UNAUTHENTICATED", lambda: auth.read_phone_token(token))
    assert_error(401, "UNAUTHENTICATED", lambda: auth.read_kakao_link_token(token))


@pytest.mark.parametrize("name,value", [("SMS_PROVIDER", "typo"), ("BUSINESS_VERIFIER", "typo"),
                                      ("KAKAO_PROVIDER", "typo"), ("BUSINESS_VERIFIER", "nts"),
                                      ("KAKAO_PROVIDER", "kakao")])
def test_signup_provider_startup_validation(monkeypatch, name, value):
    for key in ("SMS_PROVIDER", "BUSINESS_VERIFIER", "KAKAO_PROVIDER", "NTS_API_KEY", "KAKAO_REST_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        config.load_settings()


def test_signup_provider_defaults_and_keys_are_private(monkeypatch):
    for key in ("SMS_PROVIDER", "BUSINESS_VERIFIER", "KAKAO_PROVIDER"):
        monkeypatch.delenv(key, raising=False)
    assert (config.load_settings().sms_provider, config.load_settings().business_verifier,
            config.load_settings().kakao_provider) == ("mock", "mock", "mock")
    monkeypatch.setenv("BUSINESS_VERIFIER", "nts")
    monkeypatch.setenv("NTS_API_KEY", "[TEST] nts key")
    monkeypatch.setenv("KAKAO_PROVIDER", "kakao")
    monkeypatch.setenv("KAKAO_REST_API_KEY", "[TEST] kakao key")
    monkeypatch.setenv("KAKAO_CLIENT_SECRET", "[TEST] secret")
    monkeypatch.setenv("KAKAO_REDIRECT_URIS", REDIRECT + ", http://localhost:5173/other ")
    settings = config.load_settings()
    assert settings.kakao_redirect_uris == (REDIRECT, "http://localhost:5173/other")
    assert "[TEST]" not in repr(settings)


def test_signup_sms_mock_has_no_output_or_network(monkeypatch, capsys):
    sms.send("010-1234-5678", "[TEST] 123456")
    assert capsys.readouterr() == ("", "")
    monkeypatch.setattr(sms, "settings", replace(sms.settings, sms_provider="unknown"))
    with pytest.raises(ValueError):
        sms.send("01012345678", "[TEST]")


def test_signup_mock_verifier_uses_only_matching_virtual_fixture():
    rows = json.loads(business.directory_path().read_text())
    row = next(r for r in rows if r["name"] == "[가상] 햇살유치원")
    values = {key: row[key] for key in ("name", "business_no", "representative_name")}
    values["opened_on"] = date.fromisoformat(row["opened_on"])
    assert business.verify(**values)
    assert not business.verify(**{**values, "representative_name": "[가상] 다른 사람"})
    assert not business.verify(**{**values, "name": "명단에 없는 원"})
    assert_error(422, "BUSINESS_NOT_VERIFIED", lambda: business.verify(**{**values, "business_no": "wrong"}))


@pytest.mark.parametrize("valid,status,expected", [("01", "01", True), ("02", "01", False), ("01", "02", False)])
def test_signup_nts_checks_payload_and_active_business(monkeypatch, valid, status, expected):
    monkeypatch.setattr(business, "settings", replace(business.settings, business_verifier="nts", nts_api_key="[TEST]"))
    def respond(req):
        assert str(req.url).startswith(business.NTS_URL) and req.url.params["serviceKey"] == "[TEST]"
        assert req.extensions["timeout"]["read"] == 10
        assert json.loads(req.content) == {"businesses": [{"b_no": "0000000001", "start_dt": "20260101",
                                                          "p_nm": "[가상] 대표", "b_nm": "[가상] 원"}]}
        return httpx.Response(200, json={"data": [{"valid": valid, "status": {"b_stt_cd": status}}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        assert business.verify(name="[가상] 원", business_no="000-00-00001", opened_on=date(2026, 1, 1),
                               representative_name="[가상] 대표", http=http) is expected


@pytest.mark.parametrize("failure", ["timeout", "http", "empty", "malformed"])
def test_signup_nts_outage_is_503(monkeypatch, failure):
    monkeypatch.setattr(business, "settings", replace(business.settings, business_verifier="nts"))
    def respond(req):
        if failure == "timeout":
            raise httpx.ReadTimeout("[TEST]", request=req)
        return httpx.Response(503 if failure == "http" else 200,
                              content=b"bad" if failure == "malformed" else b'{"data": []}')
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        assert_error(503, "VERIFIER_UNAVAILABLE", lambda: business.verify(name="[가상] 원", business_no="0000000001",
            opened_on=date(2026, 1, 1), representative_name="[가상] 대표", http=http))


@pytest.fixture
def kakao_config(monkeypatch):
    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_redirect_uris=(REDIRECT, REDIRECT + "2")))


def test_signup_kakao_mock_state_and_redirect_are_bound(kakao_config):
    result = kakao.authorize_url(REDIRECT)
    parsed = parse_qs(urlsplit(result["authorize_url"]).query)
    assert parsed["state"] == [result["state"]] and parsed["redirect_uri"] == [REDIRECT]
    claims = auth.read_scoped_token(result["state"], "kakao_state")
    assert claims["exp"] - claims["iat"] == 600
    assert kakao.identity("mock:123:[가상] 이름", REDIRECT, result["state"]) == {"kakao_id": "123", "nickname": "[가상] 이름"}
    assert_error(422, "VALIDATION_FAILED", lambda: kakao.authorize_url("https://outside.invalid"))
    assert_error(401, "UNAUTHENTICATED", lambda: kakao.identity("mock:123:이름", REDIRECT + "2", result["state"]))
    assert_error(401, "UNAUTHENTICATED", lambda: kakao.identity("mock:123:이름", REDIRECT, encode({**claims, "exp": 0})))
    assert_error(401, "KAKAO_AUTH_FAILED", lambda: kakao.identity("bad", REDIRECT, result["state"]))


@pytest.mark.parametrize("failure", [None, "timeout", "token_400", "user_401", "http_503", "bad_json", "bad_id"])
def test_signup_kakao_exchange_and_failures(kakao_config, monkeypatch, failure):
    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_provider="kakao",
                                                 kakao_rest_api_key="[TEST] key", kakao_client_secret="[TEST] secret"))
    state = kakao.authorize_url(REDIRECT)["state"]
    seen = []
    def respond(req):
        seen.append(req)
        assert req.extensions["timeout"]["read"] == 10
        if failure == "timeout":
            raise httpx.ReadTimeout("[TEST]", request=req)
        if str(req.url) == kakao.TOKEN_URL:
            data = parse_qs(req.content.decode())
            assert data == {"grant_type": ["authorization_code"], "client_id": ["[TEST] key"],
                            "client_secret": ["[TEST] secret"], "redirect_uri": [REDIRECT], "code": ["[TEST] code"]}
            return httpx.Response(400 if failure == "token_400" else 200, json={"access_token": "[TEST] access"})
        assert str(req.url) == kakao.USER_URL and req.headers["Authorization"] == "Bearer [TEST] access"
        return httpx.Response(401 if failure == "user_401" else 503 if failure == "http_503" else 200,
            json={} if failure == "bad_json" else {"id": [] if failure == "bad_id" else 123,
                                                 "kakao_account": {"profile": {"nickname": "[가상] 이름"}}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        def call():
            return kakao.identity("[TEST] code", REDIRECT, state, http=http)
        if failure:
            unauthorized = failure in ("token_400", "user_401")
            assert_error(401 if unauthorized else 503, "KAKAO_AUTH_FAILED" if unauthorized else "KAKAO_UNAVAILABLE", call)
        else:
            assert call() == {"kakao_id": "123", "nickname": "[가상] 이름"}
            assert len(seen) == 2


def test_signup_mock_directory_is_packaged_and_found_in_container_layout(tmp_path, monkeypatch):
    from pathlib import Path
    root = tmp_path / 'app'
    module = root / 'app/core/business_verifier.py'
    module.parent.mkdir(parents=True)
    module.touch()
    directory = root / 'data/fixtures/org_directory/virtual.json'
    directory.parent.mkdir(parents=True)
    directory.write_text('[]')
    monkeypatch.setattr(business, '__file__', str(module))
    assert business.directory_path() == directory
    dockerfile = Path(__file__).resolve().parents[2] / 'apps/api/Dockerfile'
    assert 'COPY data/fixtures/org_directory ./data/fixtures/org_directory' in dockerfile.read_text()
