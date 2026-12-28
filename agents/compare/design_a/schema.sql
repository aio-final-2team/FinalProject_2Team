-- 사건 전용 복원 DB에서 한 번만 실행해요. LIKE는 public의 외래 키와 ID 시퀀스를 공유하지 않아요.
CREATE SCHEMA design_a;

CREATE TABLE design_a.photos (LIKE public.class_photos INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.photo_faces (LIKE public.class_photo_faces INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.face_gallery (LIKE public.face_gallery INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.growth_videos (LIKE public.growth_videos INCLUDING DEFAULTS, PRIMARY KEY (id));
INSERT INTO design_a.photos SELECT * FROM public.class_photos;
INSERT INTO design_a.photo_faces SELECT * FROM public.class_photo_faces;
INSERT INTO design_a.face_gallery SELECT * FROM public.face_gallery;
INSERT INTO design_a.growth_videos SELECT * FROM public.growth_videos;
CREATE TABLE design_a.photo_jobs (
    event_id text, version int, org_id uuid NOT NULL, classroom_id uuid NOT NULL,
    consent_missing int NOT NULL, blurry int NOT NULL, ambiguous int NOT NULL, publishable int NOT NULL,
    status text NOT NULL, PRIMARY KEY (event_id, version)
);

CREATE TABLE design_a.daily_records (LIKE public.daily_records INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.daily_notes (LIKE public.daily_notes INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.daily_note_inputs (LIKE public.daily_note_inputs INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.care_requests (LIKE public.requests INCLUDING DEFAULTS, PRIMARY KEY (id),
    CHECK (type IN ('medication','pickup')), care_history jsonb NOT NULL);
CREATE TABLE design_a.care_messages (LIKE public.request_messages, PRIMARY KEY (id),
    FOREIGN KEY (request_id) REFERENCES design_a.care_requests);
INSERT INTO design_a.daily_records SELECT * FROM public.daily_records;
INSERT INTO design_a.daily_notes SELECT * FROM public.daily_notes;
INSERT INTO design_a.daily_note_inputs SELECT * FROM public.daily_note_inputs;
-- 알림장 작성에 필요한 돌봄 확인·완료 이력도 설치 때 요청별로 고정해요.
INSERT INTO design_a.care_requests
SELECT r.*, COALESCE((SELECT jsonb_agg(jsonb_build_object('action',e.action,'created_at',e.created_at,
                            'detail',e.detail) ORDER BY e.id)
    FROM public.events e WHERE (e.org_id,e.request_id)=(r.org_id,r.id) AND e.card_id IS NULL),'[]')
FROM public.requests r WHERE r.type IN ('medication','pickup');
INSERT INTO design_a.care_messages SELECT m.* FROM public.request_messages m
    JOIN design_a.care_requests r ON (r.id,r.org_id)=(m.request_id,m.org_id);
CREATE TABLE design_a.note_runs (
    event_id text, version int, org_id uuid NOT NULL, classroom_id uuid NOT NULL, note_date date NOT NULL,
    calendar_checked boolean NOT NULL DEFAULT false, empty_inputs boolean NOT NULL,
    conflicts jsonb NOT NULL DEFAULT '[]', PRIMARY KEY (event_id, version)
);

CREATE TABLE design_a.consult_requests (LIKE public.requests INCLUDING DEFAULTS, PRIMARY KEY (id),
    CHECK (type='consultation'));
CREATE TABLE design_a.consult_messages (LIKE public.request_messages, PRIMARY KEY (id),
    FOREIGN KEY (request_id) REFERENCES design_a.consult_requests);
CREATE TABLE design_a.rooms (LIKE public.rooms INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.staff_busy (LIKE public.staff_busy_blocks INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.consult_slots (LIKE public.consultation_slots INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.consult_bookings (LIKE public.consultation_bookings INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.consult_notes (LIKE public.consultation_notes INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.meetups (LIKE public.class_meetups INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.meetup_slots (LIKE public.class_meetup_slots INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.meetup_rsvps (LIKE public.class_meetup_rsvps INCLUDING DEFAULTS, PRIMARY KEY (meetup_id,guardian_id));
INSERT INTO design_a.consult_requests SELECT * FROM public.requests WHERE type='consultation';
INSERT INTO design_a.consult_messages SELECT m.* FROM public.request_messages m
    JOIN design_a.consult_requests r ON (r.id,r.org_id)=(m.request_id,m.org_id);
INSERT INTO design_a.rooms SELECT * FROM public.rooms;
INSERT INTO design_a.staff_busy SELECT * FROM public.staff_busy_blocks;
INSERT INTO design_a.consult_slots SELECT * FROM public.consultation_slots;
INSERT INTO design_a.consult_bookings SELECT * FROM public.consultation_bookings;
INSERT INTO design_a.consult_notes SELECT * FROM public.consultation_notes;
INSERT INTO design_a.meetups SELECT * FROM public.class_meetups;
INSERT INTO design_a.meetup_slots SELECT * FROM public.class_meetup_slots;
INSERT INTO design_a.meetup_rsvps SELECT * FROM public.class_meetup_rsvps;
CREATE TABLE design_a.event_checks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event_id text NOT NULL, version int NOT NULL,
    org_id uuid NOT NULL, classroom_id uuid NOT NULL, child_id uuid, guardian_id uuid,
    facts jsonb NOT NULL, conflicts jsonb NOT NULL, held boolean NOT NULL
);

CREATE TABLE design_a.inquiries (LIKE public.requests INCLUDING DEFAULTS, PRIMARY KEY (id),
    CHECK (type IN ('inquiry','complaint')));
CREATE TABLE design_a.inquiry_messages (LIKE public.request_messages, PRIMARY KEY (id),
    FOREIGN KEY (request_id) REFERENCES design_a.inquiries);
CREATE TABLE design_a.saved_answers (LIKE public.saved_answers INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.saved_answer_sources (LIKE public.saved_answer_sources INCLUDING DEFAULTS,
    PRIMARY KEY (saved_answer_id,document_id));
INSERT INTO design_a.inquiries SELECT * FROM public.requests WHERE type IN ('inquiry','complaint');
INSERT INTO design_a.inquiry_messages SELECT m.* FROM public.request_messages m
    JOIN design_a.inquiries r ON (r.id,r.org_id)=(m.request_id,m.org_id);
INSERT INTO design_a.saved_answers SELECT * FROM public.saved_answers;
INSERT INTO design_a.saved_answer_sources SELECT * FROM public.saved_answer_sources;
CREATE TABLE design_a.reply_tasks (
    event_id text, version int, job text, org_id uuid NOT NULL, classroom_id uuid NOT NULL, child_id uuid,
    evidence_count int NOT NULL, no_evidence boolean NOT NULL, conflict boolean NOT NULL, status text NOT NULL,
    PRIMARY KEY (event_id, version, job)
);

CREATE TABLE design_a.documents (LIKE public.documents INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.document_chunks (LIKE public.document_chunks INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.document_classrooms (LIKE public.document_classrooms INCLUDING DEFAULTS,
    PRIMARY KEY (document_id,classroom_id));
CREATE TABLE design_a.memories (LIKE public.memories INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.memory_rules (LIKE public.memory_rules INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.menu_book (LIKE public.menu_book INCLUDING DEFAULTS, PRIMARY KEY (id));
INSERT INTO design_a.documents SELECT * FROM public.documents;
INSERT INTO design_a.menu_book SELECT * FROM public.menu_book;
INSERT INTO design_a.document_chunks SELECT * FROM public.document_chunks;
INSERT INTO design_a.document_classrooms SELECT * FROM public.document_classrooms;
INSERT INTO design_a.memories SELECT * FROM public.memories;
INSERT INTO design_a.memory_rules SELECT * FROM public.memory_rules;

CREATE TABLE design_a.cards (LIKE public.cards INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_a.card_evidence (LIKE public.card_evidence INCLUDING DEFAULTS, PRIMARY KEY (card_id,chunk_id));
CREATE TABLE design_a.approvals (LIKE public.approvals INCLUDING DEFAULTS, PRIMARY KEY (id));
INSERT INTO design_a.cards SELECT * FROM public.cards;
INSERT INTO design_a.card_evidence SELECT * FROM public.card_evidence;
INSERT INTO design_a.approvals SELECT * FROM public.approvals;
ALTER TABLE design_a.cards ADD COLUMN event_id text, ADD COLUMN classroom_id uuid, ADD COLUMN child_id uuid,
    ADD COLUMN guardian_id uuid, ALTER COLUMN status SET DEFAULT 'pending',
    ADD CHECK (event_id IS NULL OR status='pending');
-- 묶음에서는 문자열인 용도만 구분하고, 아이나 용도가 없는 카드도 중복을 막아요.
CREATE UNIQUE INDEX cards_event_group ON design_a.cards (
    event_id, version, classroom_id, child_id, kind,
    (CASE WHEN jsonb_typeof(draft->'purpose')='string' THEN draft->>'purpose' END)
) NULLS NOT DISTINCT WHERE event_id IS NOT NULL;

CREATE TABLE design_a.holds (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event_id text NOT NULL, version int NOT NULL,
    actor text NOT NULL, job text NOT NULL, reason text NOT NULL, evidence jsonb NOT NULL DEFAULT '[]'
);
CREATE TABLE design_a.dispatch (
    event_id text, version int, job text, actor text NOT NULL, status text NOT NULL DEFAULT 'open',
    report jsonb, PRIMARY KEY (event_id, version, job)
);
