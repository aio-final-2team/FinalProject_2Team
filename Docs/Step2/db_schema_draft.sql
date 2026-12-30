-- 유치온 DB 스키마 초안 (T09) · 문서 버전 v0.66 · 0079 기준 76표·737컬럼·FK 172개
-- 설계서: Docs/Step2/DB_스키마_설계서.md
-- 이 파일은 최종 설계 모양이에요. 실제 적용은 apps/api/migrations의 0001 → 0002 → 0003 → 0004 → 0005 → 0006 → 0007 → 0008 → 0009 → 0010 → 0011 → 0012 → 0013 → 0014 → 0015 → 0016 → 0017 → 0018 → 0019 → 0020 → 0021 → 0022 → 0023 → 0024 → 0025 → 0026 → 0027 → 0028 → 0029 → 0030 → 0031 → 0032 → 0033 → 0034 → 0035 → 0036 → 0037 → 0038 → 0044 → 0039 → 0040 → 0041 → 0046 → 0047 → 0049 → 0050 → 0051 → 0064 → 0063 → 0062 → 0065 → 0066 → 0067 → 0068 → 0069 → 0070 → 0071 → 0072 → 0073 → 0074 → 0075 → 0076 → 0077 → 0078 → 0079 순서예요.
-- 대상: PostgreSQL 16 + pgvector 0.8 (compose.yaml의 pgvector/pgvector:pg16). Supabase는 쓰지 않는다(설계서 5.1)
-- 기관 경계: 기관에 속한 표끼리는 (id, org_id) 짝으로 참조한다. 동네 글의 반응은 글 ID와 반응한 사람의 원을 따로 잇는다

CREATE EXTENSION IF NOT EXISTS vector;      -- 문서 조각 임베딩
CREATE EXTENSION IF NOT EXISTS btree_gist;  -- 상담실·담임 시간 겹침 막기(EXCLUDE)
-- gen_random_uuid()는 PostgreSQL 13부터 기본 제공

-- ─────────────────────────────────────────────
-- 1. 기관·반·계정
-- ─────────────────────────────────────────────

CREATE TABLE accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phone text UNIQUE CHECK (phone ~ '^010[0-9]{8}$'),
    phone_verified_at timestamptz,
    display_name text NOT NULL,
    password_hash text,
    kakao_id text UNIQUE,
    token_version integer NOT NULL DEFAULT 0,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    join_failures timestamptz[] NOT NULL DEFAULT '{}',
    CONSTRAINT accounts_credentials_check CHECK (
        NOT is_active OR (phone IS NOT NULL AND (password_hash IS NOT NULL OR kakao_id IS NOT NULL)))
);

CREATE TABLE org_directory (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL CHECK (source IN ('kindergarten','daycare','virtual')),
    source_code text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('private_kindergarten','public_kindergarten','daycare')),
    address text,
    region text,
    phone text,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source,source_code)
);

CREATE TABLE purged_orgs (
    org_id uuid PRIMARY KEY,
    purged_at timestamptz NOT NULL DEFAULT now(),
    counts jsonb
);

CREATE TABLE organizations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    kind        text NOT NULL DEFAULT 'private_kindergarten'
                CHECK (kind IN ('private_kindergarten', 'public_kindergarten', 'daycare')),
    region      text,
    is_virtual  boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    directory_id uuid UNIQUE REFERENCES org_directory(id),
    business_no text,
    verified_at timestamptz,
    verified_method text CHECK (verified_method IN ('mock','nts')),
    phone text
);

CREATE TABLE classrooms (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL REFERENCES organizations(id),
    name         text NOT NULL,
    age_group    smallint CHECK (age_group BETWEEN 3 AND 5),
    school_year  smallint NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, school_year, name),
    UNIQUE (id, org_id)                    -- 다른 표가 (반, 기관) 짝을 함께 참조
);

CREATE TABLE users (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id),
    role           text NOT NULL CHECK (role IN ('parent', 'teacher', 'director')),
    title          text,                   -- 원장·원감 같은 직함 표시용
    display_name   text NOT NULL,
    login_id       text UNIQUE,
    password_hash  text,          -- argon2 또는 bcrypt 해시만 저장
    token_version  integer NOT NULL DEFAULT 0,  -- 올리면 이전 JWT가 모두 무효
    is_active      boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now(),
    account_id uuid REFERENCES accounts(id),
    last_used_at timestamptz,       -- 로그인·소속 바꾸기에서 마지막 선택을 기억해요.
    CONSTRAINT users_credentials_check CHECK (account_id IS NOT NULL OR (login_id IS NOT NULL AND password_hash IS NOT NULL)),
    UNIQUE (account_id,org_id,role),
    UNIQUE (id, org_id)
);

-- [제안] 필수 동의: 사람·항목·약관 판별 최초 동의 시각을 보존한다(0016).
CREATE TABLE user_consents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    user_id uuid NOT NULL,
    item text NOT NULL CHECK (item IN ('terms','privacy','ai_processing','child_info','child_health','child_face','neighborhood_share')),
    terms_version text NOT NULL,
    agreed_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (org_id,user_id,item,terms_version)
);

-- 담임·부담임·대체 담임 배정. 기간이 비어 있으면 계속 담당
CREATE TABLE classroom_staff (
    classroom_id  uuid NOT NULL,
    org_id        uuid NOT NULL,
    user_id       uuid NOT NULL,
    is_homeroom   boolean NOT NULL DEFAULT true,
    valid_from    date,                    -- 대체 담임 기간(T04 7.1). 그 기간에만 그 반 자료를 봄
    valid_to      date,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (classroom_id, user_id),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id)
);

CREATE TABLE children (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL,
    classroom_id  uuid NOT NULL,
    display_name  text NOT NULL,           -- 가상 이름만
    is_virtual    boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    profile_photo_path text,               -- 0021: MEDIA_DIR 안 profiles/<id>.jpg, 없으면 이름 글자
    birth_date date,
    withdrawn_at timestamptz,             -- 0035: 처음 퇴소 처리한 시각
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    UNIQUE (id, org_id)
);

-- [제안] 하루 중 기록(0018). 삭제 표시는 남기고 초안 입력에서 제외한다.
CREATE TABLE daily_records (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id uuid NOT NULL REFERENCES organizations(id),
            classroom_id uuid NOT NULL,
            child_id uuid NOT NULL,
            note_date date NOT NULL,
            body text NOT NULL CHECK (char_length(body) <= 500),
            author_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            deleted_at timestamptz,
            FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
            FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
            FOREIGN KEY (author_id,org_id) REFERENCES users(id,org_id)
        );
CREATE INDEX daily_records_active_idx
        ON daily_records(org_id,classroom_id,note_date,child_id,created_at,id) WHERE deleted_at IS NULL;

CREATE TABLE child_guardians (
    child_id  uuid NOT NULL,
    org_id    uuid NOT NULL,
    user_id   uuid NOT NULL,
    relation  text NOT NULL CHECK (relation IN ('mother', 'father', 'grandparent', 'other')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (child_id, user_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id)
);

-- 회원가입 번호 확인·초대·승인 요청(0032).
CREATE TABLE phone_verifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phone text NOT NULL CHECK (phone ~ '^010[0-9]{8}$'),
    purpose text NOT NULL CHECK (purpose IN ('signup')),
    code_hash text NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX phone_verifications_phone_time_idx ON phone_verifications(phone,created_at DESC);
CREATE TABLE invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    kind text NOT NULL CHECK (kind IN ('teacher','guardian')),
    phone text NOT NULL CHECK (phone ~ '^010[0-9]{8}$'),
    child_id uuid,
    relation text CHECK (relation IN ('mother','father','grandparent','other')),
    code_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    created_by uuid NOT NULL,
    used_by_account uuid REFERENCES accounts(id),
    used_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (created_by,org_id) REFERENCES users(id,org_id),
    CHECK ((kind='teacher' AND child_id IS NULL AND relation IS NULL)
        OR (kind='guardian' AND child_id IS NOT NULL AND relation IS NOT NULL)),
    UNIQUE (id,org_id)
);
CREATE INDEX invites_phone_time_idx ON invites(phone,created_at DESC);
CREATE TABLE join_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    invite_id uuid NOT NULL UNIQUE,
    account_id uuid NOT NULL REFERENCES accounts(id),
    child_id uuid NOT NULL,
    relation text NOT NULL CHECK (relation IN ('mother','father','grandparent','other')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
    decided_by uuid,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (invite_id,org_id) REFERENCES invites(id,org_id),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (decided_by,org_id) REFERENCES users(id,org_id)
);

-- ─────────────────────────────────────────────
-- 2. 요청·대화
-- ─────────────────────────────────────────────

CREATE TABLE requests (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL,
    classroom_id     uuid,
    child_id         uuid,
    requester_id     uuid NOT NULL,
    client_request_id text NOT NULL,       -- 화면이 만든 요청 키. 같은 제출을 두 번 받지 않음
    type             text NOT NULL
                     CHECK (type IN ('inquiry', 'consultation', 'complaint', 'medication', 'pickup')),
    title            text,
    body             text NOT NULL,
    status           text NOT NULL DEFAULT 'received'
                     CHECK (status IN ('received', 'classified', 'needs_info', 'assigned',
                                       'awaiting_review', 'approved', 'sent_or_booked', 'completed',
                                       'on_hold', 'escalated', 'rejected')),
    urgency          text CHECK (urgency IN ('low', 'normal', 'high', 'urgent')),  -- 모든 요청의 급한 정도(정렬용)
    risk_level       text CHECK (risk_level IN ('normal', 'urgent', 'uncertain')),  -- 문의·상담·민원 위험 등급: 일반·긴급·판단 필요(기획서 FR-03, T04 2.3)
    risk_category    text CHECK (risk_category IN ('child_safety', 'staff_attack',
                                                   'legal_external', 'privacy_leak')),  -- 긴급 4가지
    topic_key        text,                 -- 감독 AI가 정해진 주제 10개 + 'other'(계약표 6장 ②, T10 회의 11/18)에서 고른 민원 주제. 같은 주제 반복 횟수 계산용('other'는 안 셈)
    parent_confirmed_at timestamptz,       -- 민원 회신에 학부모가 '확인했어요'를 누른 시각(T04 합의 2)
    missing_fields   jsonb NOT NULL DEFAULT '[]',
    assignee_id      uuid,
    previous_request_id uuid,              -- 끝난 요청을 다시 열 때 잇는 이전 요청(T04 2.1)
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    closed_at        timestamptz,
    care_detail      jsonb NOT NULL DEFAULT '{}',  -- 투약·귀가 입력. 접수 이력에는 값 대신 fields 목록만 남김(0012)
    source_note_id   uuid,                 -- 답장 원문 알림장(0019), 아래에서 기관 짝 FK 연결
    intent           text CHECK (intent IN ('notice', 'ask')),  -- 감독 AI의 문의 알림/부탁 분류(0022). 투약·귀가는 조회 때 늘 'ask'
    risk_reason      jsonb CONSTRAINT requests_check4 CHECK (risk_reason IS NULL OR (
                         risk_level = 'uncertain'
                         AND jsonb_typeof(risk_reason->'chars') = 'number'
                         AND (risk_reason->>'chars')::integer BETWEEN 1 AND 80
                         AND length(risk_reason->>'sha') = 64
                         AND translate(risk_reason->>'sha', '0123456789abcdef', '') = ''
                         AND risk_reason = jsonb_build_object('chars', risk_reason->'chars', 'sha', risk_reason->>'sha')
                     ) IS TRUE),          -- 판단 필요일 때만 사유 지문 {chars, sha}. 원문 저장 안 함
    consult_mode     text CONSTRAINT requests_consult_mode_check CHECK (
                         consult_mode IS NULL OR (type='consultation' AND consult_mode IN ('in_person','video'))),  -- 상담 신청 때 보호자가 고른 방식(0050)
    care_date        date,                 -- 투약·귀가를 할 날(0067). 화면이 고른 날 → 글에서 읽은 날 → 보낸 날. 다른 요청은 NULL
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (requester_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (assignee_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (previous_request_id, org_id) REFERENCES requests(id, org_id),
    UNIQUE (requester_id, client_request_id),
    UNIQUE (id, org_id),
    CHECK (previous_request_id IS DISTINCT FROM id),
    CHECK (risk_level IS NULL OR type IN ('inquiry', 'consultation', 'complaint')),  -- 투약·귀가는 위험 등급 없음
    CHECK (risk_level IS DISTINCT FROM 'urgent' OR risk_category IS NOT NULL),
    CHECK (parent_confirmed_at IS NULL OR type = 'complaint')
);
CREATE INDEX requests_org_status_idx   ON requests (org_id, status);
CREATE INDEX requests_class_time_idx   ON requests (classroom_id, created_at DESC);
CREATE INDEX requests_requester_idx    ON requests (requester_id, created_at DESC);
-- 같은 내용 민원 = 같은 반 · 최근 30일 · 같은 주제, 보낸 학부모가 달라도 합산(T04 합의 3)
CREATE INDEX requests_repeat_idx       ON requests (classroom_id, topic_key, created_at)
    WHERE type = 'complaint' AND topic_key IS NOT NULL;
CREATE INDEX requests_care_date ON requests (org_id, classroom_id, care_date) WHERE care_date IS NOT NULL;  -- 오늘 케어·알림장 줄(0067)

-- 학부모 요청 화면 오른쪽 대화
CREATE TABLE request_messages (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id   uuid NOT NULL,
    org_id       uuid NOT NULL,
    sender_type  text NOT NULL CHECK (sender_type IN ('user', 'agent', 'system')),
    sender_id    uuid,                     -- 사람일 때만
    body         text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (request_id, org_id) REFERENCES requests(id, org_id),
    FOREIGN KEY (sender_id, org_id) REFERENCES users(id, org_id)
);
CREATE INDEX request_messages_req_idx ON request_messages (request_id, id);

-- ─────────────────────────────────────────────
-- 3. 자료 창고·문서 조각
-- ─────────────────────────────────────────────

CREATE TABLE documents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          uuid NOT NULL REFERENCES organizations(id),
    title           text NOT NULL,         -- 올린 파일 이름. 글을 뽑을 때 확장자를 여기서 읽음
    doc_type        text NOT NULL
                    CHECK (doc_type IN ('notice', 'schedule', 'menu', 'policy',
                                        'consult_timetable', 'law', 'public_data')),
    visibility      text NOT NULL DEFAULT 'all'
                    CHECK (visibility IN ('staff', 'parents', 'all')),
    source          text NOT NULL CHECK (source IN ('uploaded', 'virtual', 'public_api')),
    source_url      text,
    api_called_at   timestamptz,           -- 공공 API를 실제로 불러 온 시각. 목록만 본 API는 비워 둠
    effective_from  date,
    effective_to    date,
    status          text NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'conflict_pending', 'superseded')),
    -- 자료 올리기는 202로 접수하고 조각 나누기·임베딩·충돌 검사를 뒤에서 함. 화면은 이 값으로 진행·실패를 봄(T13 6.3)
    -- 실패 이유는 events(tool_failed)의 detail에 남김. 조각은 succeeded가 될 때 한 번에 넣음
    ingest_status   text NOT NULL DEFAULT 'queued'
                    CHECK (ingest_status IN ('queued', 'running', 'succeeded', 'failed')),
    supersedes_id   uuid,                  -- 이 문서가 대신하는 옛 판. 옛 판은 superseded가 됨(T04 합의 7)
    uploaded_by     uuid,
    content_sha256  text NOT NULL,
    is_virtual      boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    display_title   text,                  -- 모든 화면에 보일 공통 제목(0072). 0072 전에 올린 자료는 NULL
    FOREIGN KEY (uploaded_by, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (supersedes_id, org_id) REFERENCES documents(id, org_id),
    UNIQUE (org_id, content_sha256),
    UNIQUE (id, org_id),
    UNIQUE (supersedes_id),                -- 한 판을 대신하는 새 판은 하나
    CHECK (supersedes_id IS DISTINCT FROM id),
    CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from)
);

CREATE TABLE document_chunks (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id      uuid NOT NULL,
    org_id           uuid NOT NULL,
    chunk_index      integer NOT NULL,
    location         text,                 -- 근거 위치 표시용(예: '2쪽 3항')
    content          text NOT NULL,
    embedding        vector(1024),         -- bge-m3 출력 차원 1024. 모델·차원을 바꾸면 다시 색인
    embedding_model  text,                 -- 예: 'BAAI/bge-m3'
    embedding_version text,                -- 모델 판·색인 판. 판이 다른 벡터는 섞어 검색하지 않음
    created_at       timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE,
    UNIQUE (document_id, chunk_index),
    UNIQUE (id, org_id)
);
-- 인덱스 연산자 vector_cosine_ops ↔ 검색식 연산자 <=>(코사인 거리). 둘이 다르면 인덱스를 안 탐
CREATE INDEX document_chunks_embedding_idx ON document_chunks
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX document_chunks_org_idx ON document_chunks (org_id, document_id);

-- 반 자료의 대상 반. 대상 반마다 한 줄, 줄이 없으면 원 전체 자료(v0.6).
-- 한 통신문이 여러 반 대상일 수 있고(예: 김장 체험 만 4·5세반), 한 사람이 볼 수 있는 자료에서 같은 파일은 한 번만 들어간다(content_sha256). 담임에게 안 보이는 다른 반 자료와 같으면 우리 반 ID를 붙인 값으로 따로 둔다
CREATE TABLE document_classrooms (
    document_id   uuid NOT NULL,
    classroom_id  uuid NOT NULL,
    org_id        uuid NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, classroom_id),
    FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id)
);
CREATE INDEX document_classrooms_class_idx ON document_classrooms (classroom_id, document_id);

-- ─────────────────────────────────────────────
-- 4. 승인 카드·결정·근거
-- ─────────────────────────────────────────────

CREATE TABLE cards (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL,
    request_id       uuid,                 -- 알림장 묶음 카드는 요청이 없음
    subject_type     text CHECK (subject_type IN ('daily_note_batch', 'memory_rule')),
    subject_id       uuid,
    kind             text NOT NULL
                     CHECK (kind IN ('reply_draft', 'consult_slots', 'director_report',
                                     'needs_info', 'daily_note', 'rule_proposal')),
    status           text NOT NULL DEFAULT 'unassigned'
                     CHECK (status IN ('unassigned', 'pending', 'in_review', 'on_hold',
                                       'approved', 'rejected', 'done')),
    assignee_id      uuid,
    due_at           timestamptz,          -- 지나면 원장 현황에서 '지연'. API가 주말·공휴일을 건너뛰고 계산(긴급·판단 필요 2시간은 그대로, 계약표 6장 ⑤)
    hold_until       date,                 -- 보류 예정일. 학부모 화면에 보임(보류 이유는 교직원끼리만)
    draft            jsonb NOT NULL DEFAULT '{}',   -- AI 초안
    check_result     jsonb,                -- 검사 AI 결과(통과 여부·짚은 항목)
    check_attempts   smallint NOT NULL DEFAULT 0 CHECK (check_attempts BETWEEN 0 AND 2),
    graph_thread_id  text,                 -- LangGraph 체크포인트 thread_id
    version          integer NOT NULL DEFAULT 1,    -- 낙관적 잠금. 바뀔 때마다 +1
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    closed_at        timestamptz,
    FOREIGN KEY (request_id, org_id) REFERENCES requests(id, org_id),
    FOREIGN KEY (assignee_id, org_id) REFERENCES users(id, org_id),
    UNIQUE (id, org_id),
    CHECK (request_id IS NOT NULL OR subject_id IS NOT NULL),
    CHECK (status <> 'on_hold' OR hold_until IS NOT NULL),
    CHECK (kind <> 'director_report' OR assignee_id IS NOT NULL)  -- 원장 보고 카드는 원장 ID로 만듦
);
CREATE INDEX cards_inbox_idx   ON cards (org_id, assignee_id, status)
    WHERE status IN ('unassigned', 'pending', 'in_review', 'on_hold');
CREATE INDEX cards_request_idx ON cards (request_id);
CREATE INDEX cards_due_idx     ON cards (org_id, due_at)
    WHERE status IN ('unassigned', 'pending', 'in_review', 'on_hold');

-- 카드가 댄 근거(문서명·위치·적용일을 화면에 보여 줌)
CREATE TABLE card_evidence (
    card_id      uuid NOT NULL,
    org_id       uuid NOT NULL,
    chunk_id     bigint NOT NULL,
    rank         smallint NOT NULL,
    score        real,
    quote        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (card_id, chunk_id),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (chunk_id, org_id) REFERENCES document_chunks(id, org_id)  -- 다른 원 자료를 근거로 못 댐
);

-- 사람의 결정. 카드 판(version)마다 결정은 한 번만 → 재개·승인 버튼을 여러 번 눌러도 한 번만 처리
CREATE TABLE approvals (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    card_id         uuid NOT NULL,
    org_id          uuid NOT NULL,
    card_version    integer NOT NULL,
    decided_by      uuid NOT NULL,
    -- reject = 거절(초안 다시) · dismiss = 반려(요청을 처리하지 않음) · complete = 민원 처리 완료(T04 합의 2)
    -- resume = 보류 재개 · escalate = 담임이 원장님께 올리기(T04 8장 #5) · instruct = 원장 지시(내용은 reason_text)
    -- acknowledge = 상담 원장 보고만 확인(요청 상태 그대로)
    decision        text NOT NULL CHECK (decision IN ('approve', 'edit_approve', 'reject', 'hold',
                                                      'resume', 'dismiss', 'complete',
                                                      'escalate', 'instruct', 'acknowledge')),
    -- 거절·반려 이유 코드(기억·규칙 제안에 씀). 값 목록은 설정값이라 CHECK로 묶지 않음(설계서 2.2):
    -- wrong_fact · tone · missing_info · privacy · policy · slot_unavailable · room_unavailable · other
    reason_code     text,
    reason_text     text,
    edited_content  jsonb,
    created_at      timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id),
    FOREIGN KEY (decided_by, org_id) REFERENCES users(id, org_id),
    UNIQUE (card_id, card_version),
    CHECK (decision NOT IN ('reject', 'dismiss') OR reason_code IS NOT NULL),
    CHECK (decision NOT IN ('hold', 'instruct') OR reason_text IS NOT NULL),
    CHECK (reason_code IS DISTINCT FROM 'other' OR reason_text IS NOT NULL)   -- 기타면 이유 글 필수
);

-- 학부모가 '확인했어요'를 누르지 않은 민원을 처리 완료하려면 이유 글이 있어야 함(계약표 6장 ⑦, T10 회의 11/18)
-- 다른 표(requests)의 값을 봐야 해서 CHECK 대신 트리거로 막음
CREATE FUNCTION require_reason_for_unconfirmed_complete() RETURNS trigger AS $$
BEGIN
    IF NEW.decision = 'complete' AND NEW.reason_text IS NULL AND EXISTS (
        SELECT 1 FROM cards c
        JOIN requests r ON r.id = c.request_id AND r.org_id = c.org_id
        WHERE c.id = NEW.card_id AND c.org_id = NEW.org_id AND r.parent_confirmed_at IS NULL
    ) THEN
        RAISE EXCEPTION 'complete without parent confirmation needs reason_text'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER approvals_unconfirmed_complete_reason
    BEFORE INSERT ON approvals
    FOR EACH ROW EXECUTE FUNCTION require_reason_for_unconfirmed_complete();

-- ─────────────────────────────────────────────
-- 5. 처리 이력(지우지 않고 쌓기만)
-- ─────────────────────────────────────────────

CREATE TABLE events (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id       uuid NOT NULL REFERENCES organizations(id),
    request_id   uuid,
    card_id      uuid,
    actor_type   text NOT NULL CHECK (actor_type IN ('user', 'agent', 'system')),
    actor_id     uuid,
    agent_name   text,                     -- 감독·자료·기억·검사 AI 등
    action       text NOT NULL
                 CHECK (action IN ('created', 'classified', 'info_requested', 'assigned',
    'reassigned', 'drafted', 'checked', 'returned', 'approved', 'rejected', 'held', 'resumed',
    'escalated', 'instructed', 'sent', 'booked', 'completed', 'tool_called', 'tool_failed',
    'permission_denied', 'parent_confirmed', 'risk_reclassified', 'dismissed',
    'answered_from_saved', 'slot_hold_expired', 'daily_note_drafted', 'daily_note_edited',
    'daily_note_confirmed', 'daily_note_sent', 'agent_requeued', 'consultation_delay_reported',
    'consultation_reminded', 'feed_post_created', 'feed_post_deleted', 'feed_post_hidden', 'photo_scope_changed',
    'message_added', 'out_of_scope_answered', 'cancelled', 'care_updated',
    'daily_note_corrected', 'slot_conflict_reproposed', 'report_acknowledged', 'consent_agreed', 'consultation_mode_changed', 'consultation_joined', 'neighborhood_shared', 'neighborhood_unshared', 'feed_liked', 'feed_unliked', 'feed_comment_created', 'feed_comment_deleted', 'class_photo_uploaded', 'class_photo_face_decided', 'class_photo_published', 'feed_face_decided','class_meetup_created','class_meetup_rsvped','class_meetup_fixed','class_meetup_cancelled','bus_arriving','director_verified','invite_created','invite_revoked','invite_used',
    'join_requested','join_approved','join_rejected','member_withdrawn',
    'classroom_created','classroom_staff_assigned','child_registered','child_updated','note_activities_suggested','child_records_purged','daily_note_regenerated','daily_note_check_resolved','memory_deleted','saved_answer_selected','saved_answer_approved','consultation_note_uploaded','consultation_note_edited','consultation_note_confirmed','notification_deferred','dispatch_recovered','review_redrafted','consultation_recording_changed','class_photo_failed')),
    -- 시스템이 한 일(보류 예정일 자동 재개, 상담 시간 잡아 두기 풀림)은 actor_type = 'system', actor_id = NULL
    from_status  text,
    to_status    text,
    detail       jsonb NOT NULL DEFAULT '{}',   -- 비밀값·불필요한 개인정보는 넣지 않음
    created_at   timestamptz NOT NULL DEFAULT now(),
    daily_note_id uuid,                 -- 아이별 알림장 연결(v0.9)
    FOREIGN KEY (request_id, org_id) REFERENCES requests(id, org_id),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id),
    FOREIGN KEY (actor_id, org_id) REFERENCES users(id, org_id)
);
CREATE INDEX events_request_idx ON events (request_id, id);
CREATE INDEX events_card_idx    ON events (card_id, id);
CREATE INDEX events_daily_note_idx ON events (daily_note_id, id);
CREATE INDEX events_org_time_idx ON events (org_id, created_at DESC);
CREATE INDEX events_face_enrollment_idx ON events(org_id,(detail->>'child_id'),id DESC)
    WHERE detail->>'feature'='face_enrollment';

-- ─────────────────────────────────────────────
-- 6. 상담 예약(자산 = 상담실)
-- ─────────────────────────────────────────────

CREATE TABLE rooms (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organizations(id),
    name       text NOT NULL,
    is_active  boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (org_id, name),
    UNIQUE (id, org_id)
);

-- 담임 일정(수업·회의 등 상담이 안 되는 시간). 시연은 가상 상담 시간표에서 채움
CREATE TABLE staff_busy_blocks (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id    uuid NOT NULL,
    user_id   uuid NOT NULL,
    period    tstzrange NOT NULL,
    kind      text NOT NULL CHECK (kind IN ('class', 'meeting', 'duty', 'off', 'other')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id)
);
CREATE INDEX staff_busy_blocks_idx ON staff_busy_blocks USING gist (user_id, period);

-- 일정 계산 코드가 낸 후보(회차마다 최대 3개). 거절·충돌로 다시 내면 같은 카드에 round를 올림(T04 4.1)
CREATE TABLE consultation_slots (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    card_id     uuid NOT NULL,
    org_id      uuid NOT NULL,
    teacher_id  uuid NOT NULL,
    room_id     uuid NOT NULL,
    period      tstzrange NOT NULL,
    round       smallint NOT NULL DEFAULT 1 CHECK (round >= 1),
    rank        smallint NOT NULL CHECK (rank BETWEEN 1 AND 3),
    status      text NOT NULL DEFAULT 'proposed'
                CHECK (status IN ('proposed', 'chosen_by_parent', 'confirmed', 'discarded')),
    chosen_at   timestamptz,               -- 학부모가 체크한 시각. 이때부터 24시간 그 시간을 잡아 둠(계약표 6장 ⑥)
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'chosen_by_parent' OR chosen_at IS NOT NULL),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (teacher_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (room_id, org_id) REFERENCES rooms(id, org_id),
    UNIQUE (card_id, round, rank),
    UNIQUE (id, org_id)
);

-- 확정된 예약. 같은 상담실·같은 담임이 겹치는 시간은 DB가 저장을 거부함
CREATE TABLE consultation_bookings (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL,
    request_id    uuid NOT NULL,
    slot_id       bigint,                  -- 학부모가 체크한 후보. teacher_id·room_id·period는 이 후보에서 복사
    teacher_id    uuid NOT NULL,           -- 아래 배제 제약이 이 표 안의 칸만 볼 수 있어서 후보 값을 복사해 둠(설계서 1.4)
    room_id       uuid NOT NULL,
    period        tstzrange NOT NULL,
    status        text NOT NULL DEFAULT 'confirmed'
                  CHECK (status IN ('confirmed', 'cancelled', 'done')),
    confirmed_by  uuid NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expected_end_at timestamptz,          -- 담임이 기록한 예상 종료. NULL이면 지연을 추측하지 않아요.
    mode          text NOT NULL DEFAULT 'in_person' CHECK (mode IN ('in_person','video')),
    video_room    text,
    recording_started_at timestamptz,     -- 담임이 녹음을 켠 시각(0050). 끄면 NULL, 상담이 끝난 뒤에는 읽을 때 NULL로 봄
    FOREIGN KEY (request_id, org_id) REFERENCES requests(id, org_id),
    FOREIGN KEY (slot_id, org_id) REFERENCES consultation_slots(id, org_id),
    FOREIGN KEY (teacher_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (room_id, org_id) REFERENCES rooms(id, org_id),
    FOREIGN KEY (confirmed_by, org_id) REFERENCES users(id, org_id),
    CONSTRAINT consultation_bookings_expected_end_check
        CHECK (isfinite(expected_end_at) AND expected_end_at > upper(period)),
    CONSTRAINT consultation_bookings_delay_bounds_check
        CHECK (expected_end_at <= upper(period) + interval '3 hours'
          AND (expected_end_at AT TIME ZONE 'Asia/Seoul')::date
              = (lower(period) AT TIME ZONE 'Asia/Seoul')::date),
    CONSTRAINT consultation_bookings_video_room_check CHECK (
        (mode='in_person' AND video_room IS NULL) OR (mode='video' AND length(video_room)>=32 AND video_room IS NOT NULL)),
    EXCLUDE USING gist (room_id WITH =, period WITH &&) WHERE (status = 'confirmed' AND mode = 'in_person'),  -- 화상은 상담실을 막지 않음(0050)
    EXCLUDE USING gist (teacher_id WITH =, period WITH &&) WHERE (status = 'confirmed')
);
CREATE UNIQUE INDEX consultation_bookings_one_per_request
    ON consultation_bookings (request_id) WHERE status = 'confirmed';

ALTER TABLE consultation_bookings ADD CONSTRAINT consultation_bookings_id_org_key UNIQUE (id, org_id);
CREATE TABLE consultation_notes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    booking_id uuid UNIQUE,
    created_by uuid NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','draft','confirmed','failed')),
    audio_path text,
    ai_original jsonb,
    content jsonb,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz,
    confirmed_by uuid,
    dispatch_id uuid UNIQUE,             -- 0038: 예약 없는 담임 대본의 원래 배정
    drafted_at timestamptz,              -- 0046: 초안부터 확인까지의 시간
    FOREIGN KEY (booking_id,org_id) REFERENCES consultation_bookings(id,org_id),
    FOREIGN KEY (created_by,org_id) REFERENCES users(id,org_id),
    FOREIGN KEY (confirmed_by,org_id) REFERENCES users(id,org_id),
    CONSTRAINT consultation_notes_state_check CHECK (
        (booking_id IS NOT NULL AND dispatch_id IS NULL AND (
        (status IN ('pending','processing') AND audio_path IS NOT NULL AND content IS NULL AND ai_original IS NULL)
        OR (status='failed' AND audio_path IS NOT NULL AND failure_reason IS NOT NULL AND content IS NULL)
        OR (status='draft' AND audio_path IS NOT NULL AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object')
        OR (status='confirmed' AND content IS NOT NULL AND ai_original IS NOT NULL AND jsonb_typeof(content)='object' AND jsonb_typeof(ai_original)='object'
            AND confirmed_at IS NOT NULL AND confirmed_by IS NOT NULL)))
        OR (booking_id IS NULL AND dispatch_id IS NOT NULL AND audio_path IS NULL AND status='draft'
            AND confirmed_at IS NULL AND confirmed_by IS NULL AND content IS NOT NULL
            AND jsonb_typeof(content)='object' AND ai_original IS NOT NULL
            AND ai_original->'content' IS NOT DISTINCT FROM content
            AND coalesce(btrim(ai_original->>'transcript'),'') <> '')
    )
);

-- ─────────────────────────────────────────────
-- 7. 기억·개인 규칙
-- ─────────────────────────────────────────────

CREATE TABLE memories (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id          uuid NOT NULL,
    owner_id        uuid NOT NULL,
    kind            text NOT NULL
                    CHECK (kind IN ('rejection_reason', 'preference', 'tone', 'care_note')),
    reason_code     text,                  -- 거절 이유면 approvals.reason_code와 같은 값
    content         text NOT NULL,
    structured      jsonb NOT NULL DEFAULT '{}',   -- 예: {"weekday": 3, "before": "14:00"}
    source_card_id  uuid,
    created_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz,           -- 사용자가 지우면 표시하고 다음 제안에서 뺌
    child_id        uuid,
    confirm_status  text NOT NULL DEFAULT 'confirmed' CHECK (confirm_status IN ('pending','confirmed','discarded')),
    confirmed_at    timestamptz,
    FOREIGN KEY (owner_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (source_card_id, org_id) REFERENCES cards(id, org_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id)
);
CREATE INDEX memories_owner_idx ON memories (owner_id, kind, reason_code)
    WHERE deleted_at IS NULL;

-- 같은 거절 이유가 3번 쌓이면 제안. 담임이 승인해야 active
CREATE TABLE memory_rules (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL,
    owner_id     uuid NOT NULL,
    reason_code  text NOT NULL,
    rule_text    text NOT NULL,
    rule_json    jsonb NOT NULL,
    status       text NOT NULL DEFAULT 'proposed'
                 CHECK (status IN ('proposed', 'active', 'off', 'declined')),
    created_at   timestamptz NOT NULL DEFAULT now(),   -- 제안된 시각
    decided_at   timestamptz,
    FOREIGN KEY (owner_id, org_id) REFERENCES users(id, org_id)
);
CREATE UNIQUE INDEX memory_rules_one_open
    ON memory_rules (owner_id, reason_code) WHERE status IN ('proposed', 'active');

-- 원에 남은 답(FR-20). 담임이 승인한 문의 답을 원 단위로 저장. 개인 기억(memories)과 따로 둠
-- 담임 카드 초안으로 쓰는 조건: 질문 뜻이 충분히 같고 근거 문서가 최신일 때만. 학부모에게 바로 보내지 않음
CREATE TABLE saved_answers (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id              uuid NOT NULL,
    classroom_id        uuid,              -- 없으면 원 전체에 쓰는 답
    question            text NOT NULL,
    question_embedding  vector(1024) NOT NULL,
    embedding_model     text NOT NULL,
    embedding_version   text,
    answer              text NOT NULL,
    source_card_id      uuid,              -- 0035: 원 기록 삭제 뒤에는 NULL
    approved_by         uuid NOT NULL,
    status              text NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'off', 'invalidated')),  -- off = 담임이 끔 → 다시 카드로 물음(FR-20)
    invalidated_at      timestamptz,
    invalidated_reason  text,
    created_at          timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (source_card_id, org_id) REFERENCES cards(id, org_id),
    FOREIGN KEY (approved_by, org_id) REFERENCES users(id, org_id),
    UNIQUE (id, org_id),
    CHECK (status <> 'invalidated' OR invalidated_at IS NOT NULL)
);
CREATE INDEX saved_answers_embedding_idx ON saved_answers
    USING hnsw (question_embedding vector_cosine_ops) WHERE status = 'active';

-- 답이 근거로 쓴 문서
CREATE TABLE saved_answer_sources (
    saved_answer_id  uuid NOT NULL,
    org_id           uuid NOT NULL,
    document_id      uuid NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (saved_answer_id, document_id),
    FOREIGN KEY (saved_answer_id, org_id) REFERENCES saved_answers(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id)
);
CREATE INDEX saved_answer_sources_doc_idx ON saved_answer_sources (document_id);

-- 근거 문서가 새 판으로 바뀌거나(superseded) 충돌 확인 대기가 되면 그 문서를 쓴 답을 자동으로 무효로 함
-- 꺼 둔(off) 답도 무효로 해서, 나중에 다시 켜도 옛 판 근거로 답하지 않게 함
CREATE FUNCTION invalidate_saved_answers() RETURNS trigger AS $$
BEGIN
    UPDATE saved_answers sa
       SET status = 'invalidated', invalidated_at = now(),
           invalidated_reason = 'document_' || NEW.status
     WHERE sa.status IN ('active', 'off')
       AND sa.id IN (SELECT saved_answer_id FROM saved_answer_sources WHERE document_id = NEW.id);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER documents_invalidate_saved_answers
    AFTER UPDATE OF status ON documents
    FOR EACH ROW
    WHEN (OLD.status = 'active' AND NEW.status <> 'active')
    EXECUTE FUNCTION invalidate_saved_answers();

-- ─────────────────────────────────────────────
-- 8. 알림장(글 초안)
-- ─────────────────────────────────────────────

-- 교사가 반 단위로 넣는 그날 활동·준비물
CREATE TABLE daily_note_inputs (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL,
    classroom_id  uuid NOT NULL,
    note_date     date NOT NULL,
    activities    text,
    supplies      text,
    -- 알림장 초안은 202로 접수하고 AI가 뒤에서 아이별 초안을 만듦. 화면은 이 값으로 진행·실패를 봄(T13 6.3)
    draft_status  text NOT NULL DEFAULT 'queued'
                  CHECK (draft_status IN ('queued', 'running', 'succeeded', 'failed')),
    author_id     uuid NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    child_memos   jsonb NOT NULL DEFAULT '[]'::jsonb
                  CONSTRAINT daily_note_inputs_child_memos_array
                  CHECK (jsonb_typeof(child_memos) = 'array'),
    activity_items jsonb NOT NULL DEFAULT '[]'::jsonb
                  CONSTRAINT daily_note_inputs_activity_items_array
                  CHECK (jsonb_typeof(activity_items) = 'array'),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (author_id, org_id) REFERENCES users(id, org_id),
    UNIQUE (classroom_id, note_date),
    UNIQUE (id, org_id, note_date)         -- 아이별 알림장이 (입력, 기관, 날짜) 짝으로 참조
);

-- 아이별 알림장. needs_check 항목이 남으면 보내지 못함
-- 아이 한 명 단위는 이 CHECK가 막고, '반에 하나라도 남으면 반 전체 잠금'(T04 합의 6)은 API가 한 트랜잭션에서 막음
CREATE TABLE daily_notes (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL,
    input_id       uuid NOT NULL,
    child_id       uuid NOT NULL,
    note_date      date NOT NULL,         -- 입력의 날짜와 같아야 함(아래 복합 FK). 아이·날짜 유니크에 씀
    status         text NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'needs_check', 'ready', 'sent')),
    content        jsonb NOT NULL DEFAULT '{}',  -- 하루·식사·투약/귀가 줄·준비물
    open_checks    jsonb NOT NULL DEFAULT '[]',  -- 검사 AI가 짚은 확인 필요 항목
    confirmed_by   uuid,                  -- 교사 확인(T04 6.1 note_ready = 교사가 확인함)
    confirmed_at   timestamptz,
    sent_at        timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    ai_original    jsonb NOT NULL DEFAULT '{}',  -- 마지막 AI 초안. 교사 수정 때 유지, 미수정 초안 재생성 때 갱신(v0.9)
    version        integer NOT NULL DEFAULT 1 CHECK (version >= 1),  -- 정정 성공마다 +1(0015)
    corrected_at   timestamptz,           -- 마지막 정정 시각(0015)
    supplies_checked_at timestamptz,      -- 보호자의 첫 준비물 확인 시각(0019)
    CONSTRAINT daily_notes_id_org_key UNIQUE (id, org_id),
    FOREIGN KEY (input_id, org_id, note_date) REFERENCES daily_note_inputs(id, org_id, note_date),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (confirmed_by, org_id) REFERENCES users(id, org_id),
    UNIQUE (child_id, note_date),
    CHECK (status <> 'sent' OR jsonb_array_length(open_checks) = 0),
    CHECK (status NOT IN ('ready', 'sent') OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL))
);

ALTER TABLE events ADD CONSTRAINT events_daily_note_org_fkey
    FOREIGN KEY (daily_note_id, org_id) REFERENCES daily_notes(id, org_id);

ALTER TABLE requests ADD CONSTRAINT requests_source_note_org_fkey
    FOREIGN KEY (source_note_id, org_id) REFERENCES daily_notes(id, org_id);
CREATE INDEX requests_source_note_idx ON requests (source_note_id,created_at,id);

-- ─────────────────────────────────────────────
-- 9. 서비스 안 알림
-- ─────────────────────────────────────────────

CREATE TABLE notifications (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id        uuid NOT NULL REFERENCES organizations(id),
    recipient_id  uuid NOT NULL,
    request_id    uuid,
    card_id       uuid,
    subject_type  text CHECK (subject_type IN ('daily_note', 'feed_post', 'feed_photo', 'child')),  -- 알림장·피드 글·사진·아이(반 사진 도착)
    subject_id    uuid,
    -- T04 9장 알림 시점 11가지 + 계약표 6장 기본값 2가지(⑥ 상담 시간 잡아 두기 풀림, ⑨ 보류 자동 재개)
    -- T48 상담 예정 종료 10분 전·명시된 지연의 대체 시간 제안 2가지 추가(v0.13)
    -- T46 투약·귀가 접수·교직원 확인 2가지 추가(v0.14, 팀 확인 전 초안)
    kind          text NOT NULL
                  CHECK (kind IN ('needs_info', 'new_card', 'urgent_complaint', 'uncertain_complaint',
                                  'director_report', 'on_hold', 'sent_or_booked', 'parent_confirmed',
                                  'completed', 'rejected', 'note_sent',
                                  'slot_hold_expired', 'hold_resumed',
                                  'consultation_ending', 'consultation_delayed', 'care_requested', 'care_confirmed',
                                  'parent_message', 'reassigned', 'consultation_booked', 'note_corrected', 'cancelled', 'care_rejected', 'memory_candidate', 'feed_comment', 'photo_face_candidate', 'class_meetup_fixed', 'class_meetup_cancelled', 'bus_arriving','join_requested','consultation_cancelled','class_photo_failed','consultation_starting','class_photo_published','join_approved','care_handled','care_undone','org_post')),
    title         text NOT NULL,
    body          text,
    dedupe_key    text NOT NULL UNIQUE,    -- 요청 이력 또는 상담 예약·종류·수신자 키(설계서 2.6). 같은 알림 두 번 안 감
    status        text NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'sent', 'failed', 'held')),
    attempts      smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    last_error    text,
    deliver_after timestamptz NOT NULL DEFAULT now(),   -- 근무 시간 밖 알림은 다음 근무 시작으로 미룸. 아이 안전 긴급만 바로(계약표 6장 ⑬)
    created_at    timestamptz NOT NULL DEFAULT now(),
    sent_at       timestamptz,
    read_at       timestamptz,
    next_attempt_at timestamptz NOT NULL DEFAULT now(), -- 노출 시각은 유지하고 다음 발송·재시도를 예약해요.
    pushed_at     timestamptz,                         -- 휴대폰 알림(FCM)을 맡은 시각(0065). 한 번만 보내요
    FOREIGN KEY (recipient_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (request_id, org_id) REFERENCES requests(id, org_id),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id),
    CHECK ((subject_type IS NULL) = (subject_id IS NULL))
);
CREATE INDEX notifications_unread_idx ON notifications (recipient_id, created_at DESC)
    WHERE read_at IS NULL;
CREATE INDEX notifications_queue_idx ON notifications (deliver_after)
    WHERE status = 'pending';

-- ─────────────────────────────────────────────
-- 10. 평가 실행 기록(원장 현황의 '평가 결과', 모델 선택 근거)
-- ─────────────────────────────────────────────

CREATE TABLE eval_runs (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    suite              text NOT NULL CHECK (suite IN ('bfcl', 'team30', 'service')),
    requested_model    text NOT NULL,
    returned_model     text,
    started_at         timestamptz NOT NULL,
    total              integer NOT NULL,
    passed             integer NOT NULL,
    errors             integer NOT NULL DEFAULT 0,
    report_url         text,
    note               text,
    created_at         timestamptz NOT NULL DEFAULT now(),   -- 기록한 시각(started_at은 평가를 시작한 시각)
    CHECK (passed + errors <= total)
);

-- ─────────────────────────────────────────────
-- 교직원 받은함 필터 6개(T04 2.2, 합의 5). 한 카드는 필터 하나에만 들어감
-- 긴급 민원은 따로 필터가 아니라 '확인 필요' 안에서 is_urgent로 맨 위에 올림
-- ─────────────────────────────────────────────

CREATE VIEW staff_inbox AS
SELECT
    c.id            AS card_id,
    c.org_id,
    c.assignee_id,
    c.kind,
    c.status        AS card_status,
    c.version,
    c.due_at,
    c.hold_until,
    c.closed_at,
    r.id            AS request_id,
    r.classroom_id,
    r.type          AS request_type,
    r.status        AS request_status,
    r.risk_level,
    r.parent_confirmed_at,
    (r.risk_level = 'urgent') IS TRUE AS is_urgent,
    CASE
        WHEN (c.status IN ('rejected', 'done') AND NOT (
                r.type = 'complaint' AND r.status = 'sent_or_booked'
                AND c.kind = 'reply_draft' AND c.status <> 'rejected') IS TRUE)
          OR r.status IN ('completed', 'rejected')
            THEN 'done'
        WHEN c.status = 'on_hold' OR r.status = 'on_hold'
            THEN 'on_hold'
        WHEN c.assignee_id IS NULL
            THEN 'unassigned'
        WHEN r.status = 'escalated' AND c.kind = 'reply_draft'
            THEN 'in_progress'
        WHEN r.risk_level = 'uncertain'
            THEN 'uncertain'
        WHEN r.status IN ('awaiting_review', 'escalated')
          OR (r.type = 'complaint' AND r.status = 'sent_or_booked' AND r.parent_confirmed_at IS NOT NULL)
          OR (c.request_id IS NULL AND c.status IN ('pending', 'in_review'))
            THEN 'needs_review'
        ELSE 'in_progress'
    END AS inbox_filter
FROM cards c
LEFT JOIN requests r ON r.id = c.request_id;

-- ─────────────────────────────────────────────
-- 원장 현황(FR-19)은 표를 따로 두지 않고 받은함 뷰에서 센다
-- 미배정은 받은함 '미배정'(inbox_filter = 'unassigned')과 같은 기준
-- ─────────────────────────────────────────────

CREATE VIEW director_overview AS
SELECT
    i.org_id,
    count(*) FILTER (WHERE i.inbox_filter = 'unassigned')                             AS unassigned,
    count(*) FILTER (WHERE i.card_status IN ('pending', 'in_review', 'on_hold'))       AS waiting,
    count(*) FILTER (WHERE i.card_status IN ('pending', 'in_review', 'on_hold')
                       AND i.due_at < now())                                          AS delayed,
    count(*) FILTER (WHERE i.card_status = 'done'
                       AND i.closed_at >= date_trunc('day', now()))                   AS done_today,
    -- 학부모 확인 없이 담임이 이유를 남기고 끝낸 민원(최근 30일, 계약표 6장 ⑦). 요청마다 한 번만 셈
    count(DISTINCT i.request_id) FILTER (WHERE i.request_type = 'complaint'
                       AND i.request_status = 'completed'
                       AND i.parent_confirmed_at IS NULL
                       AND i.card_status = 'done'
                       AND i.closed_at >= now() - interval '30 days')                 AS completed_unconfirmed
FROM staff_inbox i
GROUP BY i.org_id;

-- [제안] T54: 피드·앨범. 사진 바이트는 MEDIA_DIR 파일에만 보관해요.
CREATE TABLE feed_posts (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL REFERENCES organizations(id),
    classroom_id  uuid,
    lane          text NOT NULL CHECK (lane IN ('class', 'org')),
    author_id     uuid NOT NULL,
    body          text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000 AND btrim(body) <> ''),
    status        text NOT NULL DEFAULT 'published' CHECK (status IN ('published', 'hidden')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    deleted_at    timestamptz,
    share_neighborhood boolean NOT NULL DEFAULT false,
    CONSTRAINT feed_posts_neighborhood_check CHECK (NOT share_neighborhood OR lane='org'),
    CHECK ((lane='class' AND classroom_id IS NOT NULL) OR (lane='org' AND classroom_id IS NULL)),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (author_id, org_id) REFERENCES users(id, org_id),
    UNIQUE (id, org_id)
);
CREATE INDEX feed_posts_lane_time_idx ON feed_posts (org_id, lane, classroom_id, created_at DESC, id DESC)
    WHERE deleted_at IS NULL AND status='published';
CREATE INDEX feed_posts_neighborhood_time_idx ON feed_posts (created_at DESC, id DESC)
    WHERE share_neighborhood AND status='published' AND deleted_at IS NULL;
CREATE TABLE feed_photos (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL,
    post_id       uuid NOT NULL,
    storage_path  text NOT NULL UNIQUE,
    media_type    text NOT NULL CHECK (media_type IN ('image/jpeg', 'image/png', 'image/webp')),
    size_bytes    integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
    sha256        text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    created_at    timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (post_id, org_id) REFERENCES feed_posts(id, org_id),
    UNIQUE (id, org_id)
);
CREATE INDEX feed_photos_post_idx ON feed_photos (post_id, created_at, id);
CREATE TABLE feed_photo_children (
    org_id    uuid NOT NULL,
    photo_id  uuid NOT NULL,
    child_id  uuid NOT NULL,
    PRIMARY KEY (photo_id, child_id),
    FOREIGN KEY (photo_id, org_id) REFERENCES feed_photos(id, org_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id)
);
CREATE INDEX feed_photo_children_child_idx ON feed_photo_children (child_id, photo_id);

CREATE TABLE user_settings (
    user_id uuid PRIMARY KEY,
    org_id uuid NOT NULL,
    quiet_start time,
    quiet_end time,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id)
);

-- 0021: 원별 급식 참고 사진. 식단표 점심을 바탕으로 만든 가상 사진이며 파일은 MEDIA_DIR 안 meals/<org_id>/에 둬요.
CREATE TABLE meal_photos (
    org_id uuid NOT NULL REFERENCES organizations(id),
    meal_date date NOT NULL,
    main_dish text NOT NULL,
    storage_path text NOT NULL,
    media_type text NOT NULL CHECK (media_type IN ('image/jpeg', 'image/png', 'image/webp')),
    size_bytes integer NOT NULL CHECK (size_bytes > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, meal_date)
);

CREATE TABLE growth_videos (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        org_id uuid NOT NULL REFERENCES organizations(id),
        child_id uuid NOT NULL,
        requester_id uuid NOT NULL,
        status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed','expired')),
        photo_ids uuid[] NOT NULL CHECK (cardinality(photo_ids) BETWEEN 3 AND 12),
        storage_path text,
        size_bytes bigint CHECK (size_bytes > 0),
        created_at timestamptz NOT NULL DEFAULT now(),
        error text,
        FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
        FOREIGN KEY (requester_id,org_id) REFERENCES users(id,org_id)
    );
CREATE UNIQUE INDEX growth_videos_active_idx ON growth_videos(child_id) WHERE status IN ('queued','running');

-- 글쓴이 원과 다른 원의 반응도 글 ID로 연결해요. org_id는 반응한 사람의 원이에요.
CREATE TABLE feed_likes (
    org_id uuid NOT NULL REFERENCES organizations(id),
    post_id uuid NOT NULL REFERENCES feed_posts(id) ON DELETE CASCADE,
    user_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (post_id,user_id),
    FOREIGN KEY (user_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE
);
CREATE TABLE feed_comments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    post_id uuid NOT NULL REFERENCES feed_posts(id) ON DELETE CASCADE,
    author_id uuid NOT NULL,
    body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 1000 AND btrim(body) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    -- parent_id는 언제나 맨 위 댓글이에요. 답글에 답하면 reply_to_id에 그 답글을 적어요.
    parent_id uuid REFERENCES feed_comments(id) ON DELETE SET NULL,
    reply_to_id uuid REFERENCES feed_comments(id) ON DELETE SET NULL,
    FOREIGN KEY (author_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE
);
CREATE INDEX feed_comments_post_time_idx ON feed_comments(post_id,created_at,id) WHERE deleted_at IS NULL;
CREATE INDEX feed_comments_parent_idx ON feed_comments(parent_id) WHERE parent_id IS NOT NULL;
CREATE INDEX feed_comments_reply_to_idx ON feed_comments(reply_to_id) WHERE reply_to_id IS NOT NULL;
CREATE TABLE feed_comment_likes (
    org_id uuid NOT NULL REFERENCES organizations(id),
    comment_id uuid NOT NULL REFERENCES feed_comments(id) ON DELETE CASCADE,
    user_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (comment_id,user_id),
    FOREIGN KEY (user_id,org_id) REFERENCES users(id,org_id) ON DELETE CASCADE
);

-- 교사·피드 사진 정리와 원별 얼굴 모음

ALTER TABLE feed_photos ADD COLUMN blur_score double precision, ADD COLUMN similar_photo_ids uuid[] NOT NULL DEFAULT '{}';
CREATE TABLE class_photos (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    classroom_id uuid NOT NULL,
    uploaded_by uuid NOT NULL,
    taken_on date NOT NULL,
    storage_path text NOT NULL UNIQUE,
    media_type text NOT NULL CHECK (media_type IN ('image/jpeg','image/png','image/webp')),
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    blur_score double precision,
    status text NOT NULL DEFAULT 'processing' CHECK (status IN ('processing','blurry','ready','published','removed','failed')),
    published_by uuid,
    published_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_audience uuid[],  -- 0069 보낼 때 정한 받는 아이
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (uploaded_by,org_id) REFERENCES users(id,org_id),
    FOREIGN KEY (published_by,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id)
);
CREATE INDEX class_photos_day_idx ON class_photos(org_id,classroom_id,taken_on);
CREATE TABLE class_photo_faces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    photo_id uuid,
    feed_photo_id uuid,
    box jsonb NOT NULL CHECK (jsonb_array_length(box)=4),
    det double precision NOT NULL CHECK (det BETWEEN 0 AND 1),
    embedding bytea CHECK (octet_length(embedding)=2048),
    decision text NOT NULL CHECK (decision IN ('auto','ambiguous','unknown')),
    candidates jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(candidates)='array'),
    child_id uuid,
    decided_by uuid,
    decided_at timestamptz,
    FOREIGN KEY (photo_id,org_id) REFERENCES class_photos(id,org_id),
    FOREIGN KEY (feed_photo_id,org_id) REFERENCES feed_photos(id,org_id) ON DELETE CASCADE,
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (decided_by,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id),
    UNIQUE (photo_id,child_id),
    UNIQUE (feed_photo_id,child_id),
    CHECK (num_nonnulls(photo_id,feed_photo_id)=1)
);
CREATE TABLE face_gallery (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    child_id uuid NOT NULL,
    embedding bytea NOT NULL CHECK (octet_length(embedding)=2048),
    source text NOT NULL CHECK (source IN ('profile','side','confirmed','enrollment')),
    source_face_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (source_face_id,org_id) REFERENCES class_photo_faces(id,org_id) ON DELETE CASCADE,
    UNIQUE (source_face_id)
);
CREATE INDEX face_gallery_org_child_idx ON face_gallery(org_id,child_id);

-- child_face 동의를 지우거나 바꾸면 보호자 등록분만 지워요(0049).
CREATE FUNCTION forget_face_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.item='child_face' THEN
                DELETE FROM face_gallery f USING child_guardians g
                WHERE f.org_id=OLD.org_id AND g.org_id=f.org_id AND g.child_id=f.child_id
                    AND g.user_id=OLD.user_id AND f.source='enrollment';
            END IF;
            RETURN OLD;
        END $$;
CREATE TRIGGER face_enrollment_consent_revoked AFTER DELETE OR UPDATE ON user_consents
    FOR EACH ROW EXECUTE FUNCTION forget_face_enrollment();

-- 보호자가 반 모임을 열면 후보 시간과 참석 답변을 보관해요.
ALTER TABLE classrooms ADD COLUMN dismissal_times time[] NOT NULL DEFAULT '{}';
CREATE TABLE class_meetups (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    classroom_id uuid NOT NULL,
    organizer_id uuid NOT NULL,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 100 AND btrim(title) <> ''),
    place text NOT NULL CHECK (char_length(place) BETWEEN 1 AND 300 AND btrim(place) <> ''),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','fixed','cancelled')),
    fixed_slot_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'fixed' OR fixed_slot_id IS NOT NULL),
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (organizer_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id)
);
CREATE INDEX class_meetups_class_time_idx ON class_meetups(org_id,classroom_id,created_at DESC,id DESC);
CREATE TABLE class_meetup_slots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    meetup_id uuid NOT NULL,
    start_at timestamptz NOT NULL,
    end_at timestamptz NOT NULL,
    CHECK (end_at-start_at BETWEEN interval '30 minutes' AND interval '180 minutes'),
    FOREIGN KEY (meetup_id,org_id) REFERENCES class_meetups(id,org_id),
    UNIQUE (id,meetup_id,org_id)
);
ALTER TABLE class_meetups ADD CONSTRAINT class_meetups_fixed_slot_fkey
    FOREIGN KEY (fixed_slot_id,id,org_id) REFERENCES class_meetup_slots(id,meetup_id,org_id);
CREATE TABLE class_meetup_rsvps (
    org_id uuid NOT NULL,
    meetup_id uuid NOT NULL,
    guardian_id uuid NOT NULL,
    attendance text NOT NULL CHECK (attendance IN ('yes','no')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (meetup_id,guardian_id),
    FOREIGN KEY (meetup_id,org_id) REFERENCES class_meetups(id,org_id),
    FOREIGN KEY (guardian_id,org_id) REFERENCES users(id,org_id)
);

-- 보호자가 놓친 글을 열면 마지막 읽음과 짧은 요약을 보관해요.

CREATE TABLE class_missed_reads (
    org_id uuid NOT NULL,
    classroom_id uuid NOT NULL,
    guardian_id uuid NOT NULL,
    read_at timestamptz,
    cache_key text NOT NULL DEFAULT '',
    summary jsonb CHECK (jsonb_typeof(summary) = 'array' AND jsonb_array_length(summary) > 0),
    PRIMARY KEY (classroom_id,guardian_id),
    FOREIGN KEY (classroom_id,org_id) REFERENCES classrooms(id,org_id),
    FOREIGN KEY (guardian_id,org_id) REFERENCES users(id,org_id)
);

-- 통학버스 노선·운행과 종료 때 지우는 위치예요.

CREATE TABLE bus_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id),
    name text NOT NULL,
    UNIQUE (id,org_id)
);
CREATE TABLE bus_stops (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    route_id uuid NOT NULL,
    stop_order integer NOT NULL CHECK (stop_order > 0),
    name text NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
    UNIQUE (route_id,stop_order),
    UNIQUE (id,org_id)
);
CREATE TABLE bus_stop_children (
    org_id uuid NOT NULL,
    child_id uuid NOT NULL,
    stop_id uuid NOT NULL,
    direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
    PRIMARY KEY (child_id,direction),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id),
    FOREIGN KEY (stop_id,org_id) REFERENCES bus_stops(id,org_id)
);
-- 노선 시간표(0068). 켜진 시간표는 정한 요일·시각에 1분 주기 일꾼이 모의 운행을 저절로 띄워요. weekdays는 ISO 요일(월=1).
CREATE TABLE bus_schedules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    route_id uuid NOT NULL,
    direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
    weekdays smallint[] NOT NULL CHECK (cardinality(weekdays) > 0 AND weekdays <@ '{1,2,3,4,5,6,7}'),
    depart_at time NOT NULL,
    teacher_id uuid NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
    FOREIGN KEY (teacher_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (route_id,direction,depart_at),
    UNIQUE (id,org_id)
);
CREATE TABLE bus_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    route_id uuid NOT NULL,
    direction text NOT NULL CHECK (direction IN ('inbound','outbound')),
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running','ended')),
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    teacher_id uuid NOT NULL,
    stop_arrivals jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(stop_arrivals)='object'),
    schedule_id uuid,                      -- 시간표로 저절로 출발한 운행(0068). 선생님이 직접 시작하면 NULL
    service_date date,                     -- 그 시간표의 운행 날(한국 날짜). 시간표 하나는 하루 한 번만 떠요
    progress double precision CHECK (progress >= 0),  -- 정류장 번호(0부터)로 센 줄 위 자리. 뒤로 가지 않아요
    CHECK ((status='running' AND ended_at IS NULL) OR (status='ended' AND ended_at IS NOT NULL AND ended_at>=started_at)),
    FOREIGN KEY (route_id,org_id) REFERENCES bus_routes(id,org_id),
    FOREIGN KEY (teacher_id,org_id) REFERENCES users(id,org_id),
    UNIQUE (id,org_id),
    CONSTRAINT bus_runs_schedule_fk FOREIGN KEY (schedule_id,org_id) REFERENCES bus_schedules(id,org_id),
    CONSTRAINT bus_runs_schedule_date CHECK ((schedule_id IS NULL) = (service_date IS NULL)),
    CONSTRAINT bus_runs_once_a_day UNIQUE (schedule_id,service_date)
);
CREATE UNIQUE INDEX bus_runs_one_running_idx ON bus_runs(route_id) WHERE status='running';
CREATE TABLE bus_positions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id uuid NOT NULL,
    run_id uuid NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (run_id,org_id) REFERENCES bus_runs(id,org_id)
);
CREATE INDEX bus_positions_run_time_idx ON bus_positions(run_id,id DESC);
CREATE TABLE bus_run_alerts (
    org_id uuid NOT NULL,
    run_id uuid NOT NULL,
    child_id uuid NOT NULL,
    PRIMARY KEY (run_id,child_id),
    FOREIGN KEY (run_id,org_id) REFERENCES bus_runs(id,org_id),
    FOREIGN KEY (child_id,org_id) REFERENCES children(id,org_id)
);

-- 0036_agent_work
CREATE TABLE agent_dispatch (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    incident_id uuid NOT NULL,
    input_version bigint NOT NULL CHECK (input_version > 0),
    seq integer CHECK (seq >= 0),
    work_type text,
    role text,
    source_kind text NOT NULL CHECK (btrim(source_kind) <> ''),
    source_id text NOT NULL CHECK (btrim(source_id) <> ''),
    followup_request_id uuid,
    classroom_id uuid,             -- 자료 한 판을 읽는 일(menu_read 0074, doc_compare 0075, event_read 0076)만 비워요
    child_id uuid,
    teacher_id uuid,
    evidence_start integer,
    evidence_end integer,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','held','failed','escalated')),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    lease_until timestamptz,
    trace_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (classroom_id, org_id) REFERENCES classrooms(id, org_id),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (teacher_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (followup_request_id, org_id) REFERENCES requests(id, org_id),
    UNIQUE (id, org_id),
    UNIQUE (id, org_id, classroom_id),
    UNIQUE (id, org_id, incident_id, input_version, seq, classroom_id, role),
    UNIQUE NULLS NOT DISTINCT (org_id, incident_id, input_version, seq, work_type),
    CHECK ((seq IS NULL) = (work_type IS NULL) AND (seq IS NULL) = (role IS NULL)),
    CHECK ((evidence_start IS NULL AND evidence_end IS NULL) OR
           (seq IS NOT NULL AND evidence_start IS NOT NULL AND evidence_end IS NOT NULL
            AND evidence_start >= 0 AND evidence_end > evidence_start)),
    CONSTRAINT agent_dispatch_route CHECK (
        (role='photo' AND work_type='photo') OR
        (role='note' AND work_type IN ('daily_note','medication','pickup')) OR
        (role='schedule' AND work_type IN ('consultation','consult_prep','consult_summary','event_check','menu_read','event_read','doc_compare')) OR
        (role='reply' AND work_type IN ('inquiry','complaint','correction'))
    ),
    CONSTRAINT dispatch_room_or_document CHECK (classroom_id IS NOT NULL OR
        (source_kind IN ('menu_read','event_read','doc_compare') AND work_type IS NOT DISTINCT FROM source_kind))
);
CREATE INDEX agent_dispatch_source_idx ON agent_dispatch (source_kind, source_id);
CREATE INDEX agent_dispatch_open_idx ON agent_dispatch (org_id, lease_until) WHERE status='open';

CREATE TABLE agent_holds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    code text NOT NULL CHECK (code IN ('H1','H2','H3','H4','H5','H6','H7','H8')),
    reason text NOT NULL,
    evidence jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(evidence)='array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    released_by uuid,
    released_at timestamptz,
    FOREIGN KEY (dispatch_id, org_id) REFERENCES agent_dispatch(id, org_id),
    FOREIGN KEY (released_by, org_id) REFERENCES users(id, org_id),
    CHECK ((released_by IS NULL) = (released_at IS NULL))
);
CREATE UNIQUE INDEX agent_holds_open_idx ON agent_holds (org_id, dispatch_id, code) WHERE released_at IS NULL;

-- 0037_agent_reviews
ALTER TABLE consultation_notes ADD CONSTRAINT consultation_notes_id_org_key UNIQUE (id, org_id);
CREATE TABLE agent_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    incident_id uuid NOT NULL,
    input_version bigint NOT NULL,
    seq integer NOT NULL,
    classroom_id uuid NOT NULL,
    child_id uuid,
    role text NOT NULL,
    assignee_id uuid,
    kind text NOT NULL CHECK (kind IN ('needs_info','daily_note','consult_slots','director_report',
                                      'consult_summary','reply_draft')),
    purpose text NOT NULL CHECK (btrim(purpose) <> ''),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('unassigned','pending','in_review','on_hold','approved','rejected','done')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    payload jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(payload)='object'),
    card_id uuid,
    daily_note_id uuid,
    consultation_note_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (dispatch_id, org_id, incident_id, input_version, seq, classroom_id, role)
        REFERENCES agent_dispatch(id, org_id, incident_id, input_version, seq, classroom_id, role),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (assignee_id, org_id) REFERENCES users(id, org_id),
    FOREIGN KEY (card_id, org_id) REFERENCES cards(id, org_id) ON DELETE SET NULL (card_id),
    FOREIGN KEY (daily_note_id, org_id) REFERENCES daily_notes(id, org_id) ON DELETE SET NULL (daily_note_id),
    FOREIGN KEY (consultation_note_id, org_id) REFERENCES consultation_notes(id, org_id)
        ON DELETE SET NULL (consultation_note_id),
    UNIQUE NULLS NOT DISTINCT (org_id, incident_id, input_version, seq, classroom_id, child_id, kind, purpose)
);
CREATE INDEX agent_reviews_dispatch_idx ON agent_reviews (org_id, dispatch_id);
CREATE INDEX agent_reviews_open_idx ON agent_reviews (org_id, classroom_id, assignee_id, created_at)
    WHERE status IN ('unassigned','pending','in_review','on_hold');

CREATE TABLE event_checks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    dispatch_id uuid NOT NULL,
    classroom_id uuid,                  -- 0075: 비면 자료끼리 다르게 적힌 곳
    event_key text NOT NULL CHECK (btrim(event_key) <> ''),
    facts jsonb NOT NULL CHECK (jsonb_typeof(facts)='array'),
    conflicts jsonb NOT NULL CHECK (jsonb_typeof(conflicts)='array'),
    has_conflict boolean GENERATED ALWAYS AS (conflicts <> '[]'::jsonb) STORED,
    source_version bigint NOT NULL CHECK (source_version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by uuid,                   -- 0046: 해결한 사람
    choice text CHECK (choice IN ('new','old','both')),  -- 0075: 맞다고 고른 쪽
    FOREIGN KEY (resolved_by,org_id) REFERENCES users(id,org_id) ON DELETE SET NULL (resolved_by),
    CHECK (resolved_by IS NULL OR resolved_at IS NOT NULL),
    FOREIGN KEY (dispatch_id, org_id, classroom_id) REFERENCES agent_dispatch(id, org_id, classroom_id),
    CONSTRAINT event_checks_job FOREIGN KEY (dispatch_id, org_id) REFERENCES agent_dispatch(id, org_id),
    CONSTRAINT event_checks_choice CHECK (
        CASE WHEN classroom_id IS NULL THEN (choice IS NULL)=(resolved_at IS NULL) ELSE choice IS NULL END)
);
CREATE UNIQUE INDEX event_checks_open_idx ON event_checks (org_id, classroom_id, event_key)
    WHERE has_conflict AND resolved_at IS NULL;
CREATE UNIQUE INDEX event_checks_documents ON event_checks (org_id, event_key)
    WHERE classroom_id IS NULL AND resolved_at IS NULL;

-- 0038_consultation_transcripts: 원래 배정을 지우면 비공개 대본 초안도 지운다.
ALTER TABLE consultation_notes ADD FOREIGN KEY (dispatch_id,org_id)
    REFERENCES agent_dispatch(id,org_id) ON DELETE CASCADE;

-- 0044_daily_note_revisions: 발송본은 보존하고 비공개 정정 후보만 보관한다.
CREATE TABLE daily_note_revisions (
    review_id uuid PRIMARY KEY REFERENCES agent_reviews(id) ON DELETE CASCADE,
    org_id uuid NOT NULL,
    note_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    activities text NOT NULL CHECK (btrim(activities) <> ''),
    FOREIGN KEY (note_id,org_id) REFERENCES daily_notes(id,org_id) ON DELETE CASCADE
);

-- 0039_service_logs: 원문 없는 AI 호출·접근 기록과 이미 보낸 알림장 판.

CREATE TABLE ai_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid REFERENCES organizations(id),
    child_id uuid,
    feature text NOT NULL,
    role text NOT NULL,
    model text NOT NULL,
    prompt_version text,
    price_version text NOT NULL DEFAULT 'unconfigured',
    retry_stats jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(retry_stats)='object'),
    prompt_tokens integer NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens integer NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    latency_ms integer NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    retries integer NOT NULL DEFAULT 0 CHECK (retries >= 0),
    outcome text NOT NULL CHECK (outcome IN ('ok','failed','fallback')),
    error_type text,
    check_issue_codes jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(check_issue_codes)='object'),
    memory_ids jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(memory_ids)='array'),
    rule_ids jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(rule_ids)='array'),
    input_chars integer NOT NULL DEFAULT 0 CHECK (input_chars >= 0),
    output_chars integer NOT NULL DEFAULT 0 CHECK (output_chars >= 0),
    output_sha text,
    target_type text,
    target_id text,
    trace_id text,
    detail jsonb CHECK (jsonb_typeof(detail)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, org_id),
    CHECK (child_id IS NULL OR org_id IS NOT NULL),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id)
);
CREATE INDEX ai_runs_created_idx ON ai_runs (created_at);
CREATE INDEX ai_runs_child_idx ON ai_runs (org_id, child_id);
CREATE INDEX ai_runs_target_idx ON ai_runs (org_id, target_type, target_id, created_at);

CREATE TABLE access_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    org_id uuid REFERENCES organizations(id),
    user_id uuid,
    role text,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text,
    result text NOT NULL DEFAULT 'ok',
    trace_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (user_id IS NULL OR org_id IS NOT NULL),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id) ON DELETE SET NULL (user_id)
);
CREATE INDEX access_logs_created_idx ON access_logs (created_at);
CREATE INDEX access_logs_resource_idx ON access_logs (org_id, resource_type, created_at);

CREATE TABLE daily_note_sent_versions (
    org_id uuid NOT NULL,
    note_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    content jsonb NOT NULL CHECK (jsonb_typeof(content)='object'),
    sent_at timestamptz NOT NULL,
    corrected_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (note_id, version),
    FOREIGN KEY (note_id, org_id) REFERENCES daily_notes(id, org_id) ON DELETE CASCADE
);
CREATE INDEX daily_note_sent_versions_org_idx ON daily_note_sent_versions (org_id);

CREATE TABLE ai_eval_scores (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ai_run_id uuid,
    org_id uuid NOT NULL REFERENCES organizations(id),
    child_id uuid,
    feature text NOT NULL,
    target_type text NOT NULL,
    target_id text NOT NULL,
    judge_model text NOT NULL,
    rubric_version text NOT NULL,
    score numeric NOT NULL,
    criteria jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(criteria)='object'),
    human_sample boolean NOT NULL DEFAULT false,
    human_label text,
    human_note_chars integer CHECK (human_note_chars >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (child_id, org_id) REFERENCES children(id, org_id),
    FOREIGN KEY (ai_run_id, org_id) REFERENCES ai_runs(id, org_id) ON DELETE SET NULL (ai_run_id)
);
CREATE INDEX ai_eval_scores_run_idx ON ai_eval_scores (ai_run_id);
CREATE INDEX ai_eval_scores_created_idx ON ai_eval_scores (created_at);
CREATE INDEX ai_eval_scores_feature_idx ON ai_eval_scores (org_id, feature, created_at);

-- 안내문 조각 안의 문장마다 대상(반·나이)을 AI 제안과 사람 확인으로 나눠 담아요(0063).
CREATE TABLE document_chunk_audiences (
        id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        chunk_id        bigint NOT NULL,
        org_id          uuid NOT NULL,
        line_text       text NOT NULL CHECK (length(line_text) BETWEEN 1 AND 500),
        proposed        jsonb,
        proposed_reason text,
        proposed_at     timestamptz,
        confirmed       jsonb,
        confirmed_by    uuid REFERENCES users(id),
        confirmed_at    timestamptz,
        FOREIGN KEY (chunk_id, org_id) REFERENCES document_chunks(id, org_id) ON DELETE CASCADE,
        UNIQUE (chunk_id, line_text),
        CHECK ((confirmed IS NULL) = (confirmed_by IS NULL) AND (confirmed IS NULL) = (confirmed_at IS NULL)),
        CHECK (proposed IS NULL OR jsonb_typeof(proposed) = 'object'),
        CHECK (confirmed IS NULL OR jsonb_typeof(confirmed) = 'object'),
        CHECK (proposed IS NOT NULL OR confirmed IS NOT NULL)
    );

-- 보호자 연결을 먼저 지워도 해당 아이의 등록분만 지워요(0049).
CREATE FUNCTION forget_unlinked_face_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM face_gallery WHERE org_id=OLD.org_id AND child_id=OLD.child_id
                AND source='enrollment';
            RETURN OLD;
        END $$;
CREATE TRIGGER face_enrollment_guardian_unlinked AFTER DELETE ON child_guardians
    FOR EACH ROW EXECUTE FUNCTION forget_unlinked_face_enrollment();

-- 0064: 재발급 토큰을 한 번 쓰면 다음 토큰으로 바꾸는(회전) 기록. 토큰 글자는 남기지 않고 번호(id)와 시각만 둬요.
CREATE TABLE refresh_tokens (
    id text PRIMARY KEY,
    family_id uuid NOT NULL,
    user_id uuid REFERENCES users(id) ON DELETE CASCADE,
    account_id uuid REFERENCES accounts(id) ON DELETE CASCADE,
    org_id uuid REFERENCES organizations(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    replaced_by text,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (user_id IS NOT NULL OR account_id IS NOT NULL)
);
CREATE INDEX refresh_tokens_family_idx ON refresh_tokens(family_id);
CREATE INDEX refresh_tokens_expires_idx ON refresh_tokens(expires_at);
CREATE INDEX refresh_tokens_user_idx ON refresh_tokens(user_id);
CREATE INDEX refresh_tokens_account_idx ON refresh_tokens(account_id);

-- 휴대폰 알림을 받을 기기(0065). 토큰은 기기 하나에 하나라 같은 토큰을 다른 사람이 등록하면 그 사람 것으로 옮겨요.
CREATE TABLE push_devices (
    token text PRIMARY KEY CHECK (char_length(token) BETWEEN 1 AND 4096),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id uuid NOT NULL,
    platform text NOT NULL CHECK (platform IN ('android')),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, org_id) REFERENCES users(id, org_id) ON DELETE CASCADE
);
CREATE INDEX push_devices_user_idx ON push_devices(user_id, org_id);

-- 원 일정 장부(0070, 0076). AI가 자료에서 옮긴 확인 전 줄(pending·unread)과 사람이 확인한 줄이 같이 있어요. 학부모는 확인한 줄만 봐요.
CREATE TABLE org_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    document_id uuid NOT NULL,
    title text NOT NULL CHECK (btrim(title) <> '' AND char_length(title) <= 100),
    date date NOT NULL,
    end_date date CHECK (end_date IS NULL OR end_date >= date),
    closed boolean NOT NULL DEFAULT false,
    confirmed_by uuid,
    confirmed_at timestamptz DEFAULT now(),
    status text NOT NULL DEFAULT 'confirmed' CHECK (status IN ('pending','confirmed','unread','replaced')),
    kind text NOT NULL DEFAULT 'event' CHECK (kind IN ('event','period')),
    occasion uuid NOT NULL DEFAULT gen_random_uuid(),  -- 행사 한 번의 번호. 자료마다 이름이 달라도 같은 행사면 같아요
    evidence jsonb NOT NULL DEFAULT '{}',              -- 원문 자리(조각·줄)와 글자, 매주 하는 일의 묶음 번호, 확인이 필요한 까닭
    CONSTRAINT org_events_confirmed CHECK (
        (status<>'confirmed' OR confirmed_by IS NOT NULL) AND (confirmed_by IS NULL)=(confirmed_at IS NULL)),
    FOREIGN KEY (document_id, org_id) REFERENCES documents(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (confirmed_by, org_id) REFERENCES users(id, org_id)
);
CREATE INDEX org_events_day_idx ON org_events(org_id, date);
CREATE UNIQUE INDEX org_events_confirmed_once ON org_events(org_id,document_id,date,title) WHERE status='confirmed';
CREATE INDEX org_events_occasion ON org_events(org_id,occasion);
CREATE INDEX org_events_document ON org_events(document_id);

-- 교직원 자료에서 읽은 날짜·끼니별 식단과 번호 풀이(0074). 화면·알림장·알레르기 확인은 이 표만 읽어요.
CREATE TABLE menu_book (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid NOT NULL,
    document_id uuid NOT NULL,
    day date,
    meal text NOT NULL,
    dishes jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(dishes)='array'),
    legend jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(legend)='object'),
    evidence jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL CHECK (status IN ('pending','confirmed','unread','conflict','empty','replaced')),
    confirmed_by uuid,
    confirmed_at timestamptz,
    CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL)),
    CHECK (status <> 'confirmed' OR confirmed_by IS NOT NULL),
    CHECK ((day IS NULL) = (meal = '')),
    FOREIGN KEY (document_id,org_id) REFERENCES documents(id,org_id) ON DELETE CASCADE,
    FOREIGN KEY (confirmed_by,org_id) REFERENCES users(id,org_id),
    UNIQUE NULLS NOT DISTINCT (org_id,document_id,day,meal)
);
CREATE INDEX menu_book_day ON menu_book(org_id,day);

-- 알레르기 품목이나 풀이에 적힌 이름을 19가지 식품에 이어 둔 것(0074). 뜻은 어느 원에서나 같아서 원을 적지 않아요.
CREATE TABLE menu_item_links (
    item text PRIMARY KEY,
    names jsonb NOT NULL CHECK (jsonb_typeof(names)='array'),
    beyond boolean NOT NULL
);

-- 음식 이름으로는 그 품목이 들었을 만한데 표시가 없는지 읽어 둔 답(0074). 같은 글은 다시 읽지 않아요.
CREATE TABLE menu_name_reads (
    item text NOT NULL,
    dish text NOT NULL,
    marks text NOT NULL,
    doubt boolean NOT NULL,
    PRIMARY KEY (item,dish,marks)
);

-- 번호로 알 수 없는 음식을 식단 올린 사람에게 물은 추천과 답(0074).
CREATE TABLE menu_answers (
    org_id uuid NOT NULL,
    document_id uuid NOT NULL,
    item text NOT NULL,
    suggested jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(suggested)='array'),
    foods jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(foods)='object'),
    answered_by uuid,
    answered_at timestamptz,
    CHECK ((answered_by IS NULL) = (answered_at IS NULL)),
    PRIMARY KEY (org_id,document_id,item),
    FOREIGN KEY (document_id,org_id) REFERENCES documents(id,org_id) ON DELETE CASCADE,
    FOREIGN KEY (answered_by,org_id) REFERENCES users(id,org_id)
);
