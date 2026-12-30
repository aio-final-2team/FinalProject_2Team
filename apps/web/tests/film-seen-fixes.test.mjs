import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture, shells } from './render.mjs';

const noop = () => {};

test('[TEST] 1. EvidenceChips hides duplicated location equal to title and keeps distinct location', async () => {
  const mod = await fixture(
    `import React from 'react';
     import { renderToStaticMarkup } from 'react-dom/server';
     import { EvidenceChips } from '@/v2/live/media';
     export const renderChips = (items) => renderToStaticMarkup(React.createElement(EvidenceChips, { items }));`,
    {
      ...shells,
      '@/components/useSheetBack': 'export const useSheetBack = () => {};',
      '@/v2/live/useSheetDrag': 'export const useSheetDrag = () => ({ grab: null, close: async () => {} });',
      '@/v2/live/OnState': 'export const OnState = () => null;',
      '@/api/client': 'export const api = async () => ({});',
      '@/api/feed': 'export const usePhotoUrl = () => ({ data: undefined });',
      '@/api/meals': 'export const useMeals = () => ({ data: undefined });',
      '@/app/session': 'export const useSession = () => ({ user: null });',
      '@/domain/notes': 'export const quoteText = (x) => x;',
    },
  );
  const same = mod.renderChips([
    { source_kind: 'director_instruction', document_title: '원장님 지시', location: '원장님 지시', quote: '점검해 주세요' },
  ]);
  assert.doesNotMatch(same, /원장님 지시 · 원장님 지시/);
  assert.match(same, /원장님 지시/);

  const diff = mod.renderChips([
    { source_kind: 'director_instruction', document_title: '원장님 지시', location: '운영위 안내', quote: '참고해 주세요' },
  ]);
  assert.match(diff, /원장님 지시 · 운영위 안내/);
});

test('[TEST] 2. RequestsV2 BookedBanner shows in-person icon/copy for in-person and video icon/copy for video', async () => {
  const mod = await fixture(
    `import React from 'react';
     import { renderToStaticMarkup } from 'react-dom/server';
     import { MemoryRouter } from 'react-router';
     import { RequestDetailV2 } from '@/v2/parent/RequestsV2';
     export const renderDetail = (data) => {
       globalThis.__reqDetail = data;
       return renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(RequestDetailV2)));
     };`,
    {
      ...shells,
      '@/api/requests': `export const TYPE_LABEL = {};
        export const reqTitle = (x) => x;
        export const useRequest = () => ({ data: globalThis.__reqDetail });`,
      '@/api/notifications': `export const useNotifications = () => ({ data: undefined });
        export const useReadNotification = () => ({ mutate: () => {} });`,
      '@/features/parent/RequestDetailPage': `export const RequestThread = ({ top }) => <div data-testid="top">{top}</div>;`,
      '@/v2/parent/ParentV2Layout': `export const Ic = {
          video: <svg data-ic="video" />,
          tConsult: <svg data-ic="calendar" />,
          chev: <svg data-ic="chev" />,
        };
        export const Top = () => null;
        export const useBackTo = (fallback) => fallback;`,
      '@/v2/parent/data': `export const useBookedConsults = () => [];
        export const useTodayRequests = () => ({ reqs: [], items: [] });
        export const when = () => '';`,
      '@/v2/parent/Todo': `export const ConsultLine = () => null;
        export const KidName = () => null;
        export const ReqLine = () => null;
        export const statusKind = () => '';
        export const typeIcon = () => null;`,
      '@/v2/parent/BState': 'export const BState = () => null;',
      '@/v2/parent/RequestReading': 'export const isReading = () => false; export const RequestReading = () => null;',
      '@/v2/parent/OrgCall': 'export const OrgCallCard = () => null;',
      '@/v2/parent/motion': 'export const useWide = () => false;',
      '@/v2/parent/TabRow': 'export const TabRow = () => null;',
      '@/domain/notes': 'export const noMd = (x) => x;',
      '@/domain/wording': 'export const term = (x) => x;',
    },
  );

  const inPersonHtml = mod.renderDetail({
    request: { id: 'r1', type: 'consultation', status: 'sent_or_booked' },
    consultation: { booking: { id: 'b1', mode: 'in_person', room: '상담실', period: { start: '2027-01-05T05:00:00Z', end: '2027-01-05T05:30:00Z' } } },
  });
  assert.match(inPersonHtml, /확정된 상담/);
  assert.match(inPersonHtml, /data-ic="calendar"/);
  assert.doesNotMatch(inPersonHtml, /data-ic="video"/);
  assert.doesNotMatch(inPersonHtml, /화상/);
  assert.match(inPersonHtml, /대면 상담 · 상담실에서 만나요/);

  const videoHtml = mod.renderDetail({
    request: { id: 'r1', type: 'consultation', status: 'sent_or_booked' },
    consultation: { booking: { id: 'b1', mode: 'video', room: '상담실', period: { start: '2027-01-05T05:00:00Z', end: '2027-01-05T05:30:00Z' } } },
  });
  assert.match(videoHtml, /확정된 상담/);
  assert.match(videoHtml, /data-ic="video"/);
  assert.match(videoHtml, /화상 상담 · 여기서 들어가요/);
});

test('[TEST] 3. StaffLayout excludes today care reviews from home badge and keeps other reviews; mutations invalidate badge queries', () => {
  const layout = readFileSync('src/layouts/StaffLayout.tsx', 'utf8');
  assert.match(layout, /useCareRequests/);
  assert.match(layout, /careToCheck/);

  const notesFlow = readFileSync('src/v2/live/NotesFlowV2.tsx', 'utf8');
  assert.match(notesFlow, /"v2-inbox",\s*"note-batches",\s*"needs_review"/);
  assert.match(notesFlow, /"v2-sum-notes"/);

  const notesApi = readFileSync('src/api/notes.ts', 'utf8');
  assert.match(notesApi, /"v2-inbox",\s*"note-batches",\s*"needs_review"/);
  assert.match(notesApi, /"v2-sum-notes"/);

  const careApi = readFileSync('src/api/care.ts', 'utf8');
  assert.match(careApi, /"staff",\s*"reviews"/);
});

test('[TEST] 4. NotesFlowV2 manual activity view shows matching heading and season-neutral placeholder', () => {
  const src = readFileSync('src/v2/live/NotesFlowV2.tsx', 'utf8');
  assert.match(src, /manualOpen\s*\?\s*"활동 직접 쓰기"\s*:\s*"활동 고르기"/);
  assert.doesNotMatch(src, /낙엽을 주워/);
});

test('[TEST] 5. Director OverviewPage uses 보호자 and 하원 instead of 학부모 and 귀가', async () => {
  const mod = await fixture(
    `import React from 'react';
     import { renderToStaticMarkup } from 'react-dom/server';
     import { MemoryRouter } from 'react-router';
     import { OverviewPage } from '@/features/director/OverviewPage';
     export const renderOverview = () => renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(OverviewPage)));`,
    {
      ...shells,
      '@/features/teacher/UploadSheet': 'export const UploadSheet = () => null;',
      '@/api/care': `export const useCareRequests = () => ({ data: [{ id: 'c1', status: 'received', care_date: '2027-01-04' }] });
        export const careByDay = (items) => ({ now: items, past: [], next: [] });`,
      '@/api/cards': `export const useCards = () => ({ data: { items: [] } });
        export const useAllCards = () => [];`,
      '@/api/staff': 'export const useTeachers = () => ({ data: [] });',
      '@/api/orgPhone': 'export const useOrgPhone = () => ({ data: "02-1234-5678" });',
      '@/api/overview': `export const useOverview = () => ({ data: { unassigned: 0, waiting: 1, delayed: 0, done_today: 2, completed_unconfirmed: 1, reassignments: [], eval: [] } });`,
      '@/components/QueryState': 'export const QueryState = ({ children }) => <>{children}</>;',
      '@/components/ScreenTop': 'export const ScreenTop = ({ title }) => <h1>{title}</h1>;',
      '@/domain/datetime': 'export const fmtDateTime = (x) => x;',
      '@/domain/notes': 'export const dateLabel = (x) => x; export const todayKST = () => "2027-01-04";',
    },
  );
  const html = mod.renderOverview();
  assert.match(html, /보호자가 아직 확인하지 않은 완료 1건/);
  assert.match(html, /오늘 하원·투약 대기 1건/);
  assert.doesNotMatch(html, /학부모/);
  assert.doesNotMatch(html, /귀가/);
});

test('[TEST] 6. ConsultSlots keeps chosen time bubble and wishes after booking, completion, or rejection, and resets for reschedule', async () => {
  const mod = await fixture(
    `import React from 'react';
     import { renderToStaticMarkup } from 'react-dom/server';
     import { ConsultSlots } from '@/features/parent/ConsultSlots';
     export const renderSlots = (props) => renderToStaticMarkup(React.createElement(ConsultSlots, props));`,
    {
      ...shells,
      '@/api/requests': 'export const useChooseSlots = () => ({ mutate: () => {}, isPending: false });',
      '@/features/parent/chat': 'export const BuddyLine = ({ children }) => <div data-buddy>{children}</div>; export const Decide = ({ children }) => <div data-decide>{children}</div>;',
    },
  );
  const chosenTwo = [
    { id: 1, status: 'confirmed', room: '상담실', period: { start: '2027-01-05T05:00:00Z', end: '2027-01-05T05:30:00Z' } },
    { id: 2, status: 'discarded', room: '상담실', period: { start: '2027-01-05T05:30:00Z', end: '2027-01-05T06:00:00Z' } },
  ];
  const booked = { id: 'b1', room: '상담실', mode: 'in_person', period: chosenTwo[0].period };
  const wishes = [{ text: '화요일 오후요', at: '2027-01-04T00:08:00Z' }];

  const bookedHtml = mod.renderSlots({
    requestId: 'r1',
    status: 'sent_or_booked',
    consultation: { slots: [chosenTwo[0]], chosen_slots: chosenTwo, booking: booked, wishes },
    onSay: noop,
  });
  assert.match(bookedHtml, /1월 5일\(화\) 14:00, 1월 5일\(화\) 14:30 중에 상담하고 싶어요/);
  assert.match(bookedHtml, /화요일 오후요/);
  assert.doesNotMatch(bookedHtml, /data-decide/);

  const completedHtml = mod.renderSlots({
    requestId: 'r1',
    status: 'completed',
    consultation: { slots: [chosenTwo[0]], chosen_slots: chosenTwo, booking: booked, wishes },
    onSay: noop,
  });
  assert.match(completedHtml, /1월 5일\(화\) 14:00, 1월 5일\(화\) 14:30 중에 상담하고 싶어요/);

  const rejectedHtml = mod.renderSlots({
    requestId: 'r1',
    status: 'rejected',
    consultation: { slots: [], chosen_slots: chosenTwo, booking: null, wishes },
    onSay: noop,
  });
  assert.match(rejectedHtml, /1월 5일\(화\) 14:00, 1월 5일\(화\) 14:30 중에 상담하고 싶어요/);

  const rescheduleHtml = mod.renderSlots({
    requestId: 'r1',
    status: 'needs_info',
    consultation: {
      slots: [
        { id: 3, status: 'proposed', room: '상담실', period: { start: '2099-01-06T05:00:00Z', end: '2099-01-06T05:30:00Z' } },
      ],
      chosen_slots: [],
      booking: null,
      wishes: [],
    },
    onSay: noop,
  });
  assert.doesNotMatch(rescheduleHtml, /중에 상담하고 싶어요/);
  assert.match(rescheduleHtml, /data-decide/);
});
