CREATE SCHEMA design_b;

-- 복원된 사건 DB 한 곳에서만 설치한다. 원본의 시퀀스·외래 키·벡터 인덱스는 공유하지 않는다.
CREATE TABLE design_b.photos (LIKE public.class_photos, PRIMARY KEY (id));
CREATE TABLE design_b.photo_faces (LIKE public.class_photo_faces, PRIMARY KEY (id));
CREATE TABLE design_b.face_gallery (LIKE public.face_gallery, PRIMARY KEY (id));
CREATE TABLE design_b.growth_videos (LIKE public.growth_videos, PRIMARY KEY (id));
INSERT INTO design_b.photos SELECT * FROM public.class_photos;
INSERT INTO design_b.photo_faces SELECT * FROM public.class_photo_faces;
INSERT INTO design_b.face_gallery SELECT * FROM public.face_gallery;
INSERT INTO design_b.growth_videos SELECT * FROM public.growth_videos;

CREATE TABLE design_b.daily_records (LIKE public.daily_records, PRIMARY KEY (id));
CREATE TABLE design_b.daily_notes (LIKE public.daily_notes, PRIMARY KEY (id));
CREATE TABLE design_b.daily_note_inputs (LIKE public.daily_note_inputs, PRIMARY KEY (id));
INSERT INTO design_b.daily_records SELECT * FROM public.daily_records;
INSERT INTO design_b.daily_notes SELECT * FROM public.daily_notes;
INSERT INTO design_b.daily_note_inputs SELECT * FROM public.daily_note_inputs;

CREATE TABLE design_b.care_items (LIKE public.requests, PRIMARY KEY (id), CHECK (type IN ('medication','pickup')));
CREATE TABLE design_b.threads (LIKE public.requests, PRIMARY KEY (id), CHECK (type IN ('consultation','inquiry','complaint')));
CREATE TABLE design_b.care_messages (LIKE public.request_messages, PRIMARY KEY (id));
CREATE TABLE design_b.thread_messages (LIKE public.request_messages, PRIMARY KEY (id));
INSERT INTO design_b.care_items SELECT * FROM public.requests WHERE type IN ('medication','pickup');
INSERT INTO design_b.threads SELECT * FROM public.requests WHERE type IN ('consultation','inquiry','complaint');
INSERT INTO design_b.care_messages SELECT m.* FROM public.request_messages m
    JOIN design_b.care_items r ON (r.id,r.org_id)=(m.request_id,m.org_id);
INSERT INTO design_b.thread_messages SELECT m.* FROM public.request_messages m
    JOIN design_b.threads r ON (r.id,r.org_id)=(m.request_id,m.org_id);

-- 알림장에 넣는 돌봄 처리 결과만 설치할 때 이력에서 가져온다.
CREATE TABLE design_b.care_events (LIKE public.events, PRIMARY KEY (id));
INSERT INTO design_b.care_events SELECT e.* FROM public.events e
    JOIN design_b.care_items r ON (r.id,r.org_id)=(e.request_id,e.org_id) WHERE e.card_id IS NULL;

CREATE TABLE design_b.saved_answers (LIKE public.saved_answers, PRIMARY KEY (id));
CREATE TABLE design_b.saved_answer_sources (LIKE public.saved_answer_sources, PRIMARY KEY (saved_answer_id,document_id));
CREATE TABLE design_b.rooms (LIKE public.rooms, PRIMARY KEY (id));
CREATE TABLE design_b.staff_busy (LIKE public.staff_busy_blocks, PRIMARY KEY (id));
CREATE TABLE design_b.consult_slots (LIKE public.consultation_slots, PRIMARY KEY (id));
CREATE TABLE design_b.consult_bookings (LIKE public.consultation_bookings, PRIMARY KEY (id));
CREATE TABLE design_b.consult_notes (LIKE public.consultation_notes, PRIMARY KEY (id));
CREATE TABLE design_b.meetups (LIKE public.class_meetups, PRIMARY KEY (id));
CREATE TABLE design_b.meetup_slots (LIKE public.class_meetup_slots, PRIMARY KEY (id));
CREATE TABLE design_b.meetup_rsvps (LIKE public.class_meetup_rsvps, PRIMARY KEY (meetup_id,guardian_id));
INSERT INTO design_b.saved_answers SELECT * FROM public.saved_answers;
INSERT INTO design_b.saved_answer_sources SELECT * FROM public.saved_answer_sources;
INSERT INTO design_b.rooms SELECT * FROM public.rooms;
INSERT INTO design_b.staff_busy SELECT * FROM public.staff_busy_blocks;
INSERT INTO design_b.consult_slots SELECT * FROM public.consultation_slots;
INSERT INTO design_b.consult_bookings SELECT * FROM public.consultation_bookings;
INSERT INTO design_b.consult_notes SELECT * FROM public.consultation_notes;
INSERT INTO design_b.meetups SELECT * FROM public.class_meetups;
INSERT INTO design_b.meetup_slots SELECT * FROM public.class_meetup_slots;
INSERT INTO design_b.meetup_rsvps SELECT * FROM public.class_meetup_rsvps;

CREATE TABLE design_b.documents (LIKE public.documents, PRIMARY KEY (id));
CREATE TABLE design_b.document_chunks (LIKE public.document_chunks, PRIMARY KEY (id));
CREATE TABLE design_b.document_classrooms (LIKE public.document_classrooms, PRIMARY KEY (document_id,classroom_id));
CREATE TABLE design_b.memories (LIKE public.memories, PRIMARY KEY (id));
CREATE TABLE design_b.memory_rules (LIKE public.memory_rules, PRIMARY KEY (id));
CREATE TABLE design_b.menu_book (LIKE public.menu_book, PRIMARY KEY (id));
INSERT INTO design_b.documents SELECT * FROM public.documents;
INSERT INTO design_b.menu_book SELECT * FROM public.menu_book;
INSERT INTO design_b.document_chunks SELECT * FROM public.document_chunks;
INSERT INTO design_b.document_classrooms SELECT * FROM public.document_classrooms;
INSERT INTO design_b.memories SELECT * FROM public.memories;
INSERT INTO design_b.memory_rules SELECT * FROM public.memory_rules;

CREATE TABLE design_b.cards (LIKE public.cards INCLUDING DEFAULTS, PRIMARY KEY (id));
CREATE TABLE design_b.card_evidence (LIKE public.card_evidence, PRIMARY KEY (card_id,chunk_id));
CREATE TABLE design_b.approvals (LIKE public.approvals, PRIMARY KEY (id));
INSERT INTO design_b.cards SELECT * FROM public.cards;
INSERT INTO design_b.card_evidence SELECT * FROM public.card_evidence;
INSERT INTO design_b.approvals SELECT * FROM public.approvals;

-- 원본 카드는 event_id가 없다. 새 카드만 사건·회차·대상·종류·용도별로 한 장씩 남긴다.
ALTER TABLE design_b.cards
    ADD COLUMN event_id text, ADD COLUMN classroom_id uuid, ADD COLUMN child_id uuid, ADD COLUMN guardian_id uuid,
    ADD COLUMN purpose text GENERATED ALWAYS AS
        (CASE WHEN jsonb_typeof(draft->'purpose')='string' THEN draft->>'purpose' END) STORED,
    ALTER COLUMN status SET DEFAULT 'pending',
    ADD CHECK (event_id IS NULL OR (status='pending' AND classroom_id IS NOT NULL));
CREATE UNIQUE INDEX one_event_card ON design_b.cards
    (event_id, version, classroom_id, child_id, kind, purpose) NULLS NOT DISTINCT WHERE event_id IS NOT NULL;

CREATE TABLE design_b.holds (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event_id text NOT NULL, version int NOT NULL,
    actor text NOT NULL, job text, reason text NOT NULL, evidence jsonb NOT NULL DEFAULT '[]'
);
CREATE TABLE design_b.dispatches (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event_id text NOT NULL, version int NOT NULL,
    actor text NOT NULL, job text NOT NULL, source text, reason text, status text NOT NULL DEFAULT 'pending'
);
-- 보고는 여러 번 받을 수 있지만 실제 배정은 한 번만 한다.
CREATE UNIQUE INDEX one_assignment ON design_b.dispatches (event_id,version,job) WHERE status<>'reported';
CREATE TABLE design_b.photo_cases (
    event_id text, version int, classroom_id uuid NOT NULL, status text NOT NULL DEFAULT 'pending',
    review jsonb NOT NULL DEFAULT '[]', PRIMARY KEY (event_id,version)
);
CREATE TABLE design_b.note_cases (
    event_id text, version int, job text, classroom_id uuid NOT NULL, note_date date NOT NULL,
    status text NOT NULL DEFAULT 'pending', dossier jsonb NOT NULL DEFAULT '{}', PRIMARY KEY (event_id,version,job)
);
CREATE TABLE design_b.cases (
    event_id text, version int, classroom_id uuid NOT NULL, child_id uuid, guardian_id uuid,
    status text NOT NULL DEFAULT 'pending', hold_reason text, PRIMARY KEY (event_id,version)
);
CREATE TABLE design_b.case_items (
    event_id text, version int, job text, status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','done','held','skipped','failed')),
    card_id uuid REFERENCES design_b.cards(id), evidence_ids jsonb NOT NULL DEFAULT '[]', reason text,
    PRIMARY KEY (event_id,version,job), FOREIGN KEY (event_id,version) REFERENCES design_b.cases
);
CREATE TABLE design_b.event_ops (
    event_id text, version int, facts jsonb NOT NULL, conflicts jsonb NOT NULL,
    pending_correction uuid REFERENCES design_b.cards(id), correction_card uuid REFERENCES design_b.cards(id),
    PRIMARY KEY (event_id,version), FOREIGN KEY (event_id,version) REFERENCES design_b.cases
);

-- AI 동의 두 항목은 같은 보호자가 동의한 경우만 인정한다.
CREATE VIEW design_b.child_consents AS
SELECT org_id, child_id, bool_or(face) AS face, bool_or(ai) AS ai
FROM (
    SELECT g.org_id, g.child_id, g.user_id, bool_or(u.item='child_face') AS face,
           count(DISTINCT u.item) FILTER (WHERE u.item IN ('ai_processing','child_info'))=2 AS ai
    FROM public.child_guardians g JOIN public.user_consents u ON (u.org_id,u.user_id)=(g.org_id,g.user_id)
    WHERE u.terms_version=:consent_version
    GROUP BY g.org_id,g.child_id,g.user_id
) agreements GROUP BY org_id,child_id;

CREATE VIEW design_b.photo_review_queue AS
SELECT p.org_id, p.classroom_id, p.taken_on, p.id, p.status,
    count(f.id) FILTER (WHERE f.decision='ambiguous') AS ambiguous_face_count,
    bool_or(f.child_id IS NOT NULL AND a.face IS NOT TRUE) AS consent_missing,
    bool_and(f.id IS NULL OR a.ai IS TRUE) AS ai_allowed,
    p.status IN ('ready','published') AND count(f.id)>0
        AND bool_and(f.decision='auto' AND a.face IS TRUE AND c.id IS NOT NULL) AS publishable,
    coalesce(jsonb_agg(jsonb_build_object(
        'decision', f.decision, 'child_id', CASE WHEN a.face THEN c.id END,
        'candidates', coalesce((
            SELECT jsonb_agg(candidate ORDER BY pos)
            FROM jsonb_array_elements(f.candidates) WITH ORDINALITY AS items(candidate,pos)
            JOIN design_b.child_consents ac ON ac.org_id=p.org_id AND ac.child_id::text=candidate->>'child_id' AND ac.face
            JOIN public.children cc ON (cc.org_id,cc.id,cc.classroom_id)=(p.org_id,ac.child_id,p.classroom_id)
        ), '[]'::jsonb)) ORDER BY f.id) FILTER (WHERE f.id IS NOT NULL), '[]'::jsonb) AS faces
FROM design_b.photos p
LEFT JOIN design_b.photo_faces f ON (f.org_id,f.photo_id)=(p.org_id,p.id)
LEFT JOIN design_b.child_consents a ON (a.org_id,a.child_id)=(f.org_id,f.child_id)
LEFT JOIN public.children c ON (c.org_id,c.id,c.classroom_id)=(f.org_id,f.child_id,p.classroom_id)
WHERE p.status<>'removed' GROUP BY p.id;
