import assert from 'node:assert/strict';
import test from 'node:test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {MemoryRouter} from 'react-router';
import {consultScreen} from './talk-consult-fixture.mjs';
const {ConsultV2,ConsultsV2,ApiError}=await consultScreen();
const booking={id:'old',period:{start:'2026-10-01T01:00:00Z',end:'2026-10-01T01:30:00Z'}};
const detail={request:{id:'r',status:'completed',title:'지난 상담'},consultation:{booking}};
test('[TEST] U55 기록 열람 403은 권한 안내를 하고 500은 재시도를 보여요',()=>{
  const show=status=>{globalThis.talk={index:0,states:[],detail,status,ApiError};return renderToStaticMarkup(createElement(MemoryRouter,null,createElement(ConsultV2)));};
  assert.match(show(403),/예약한 선생님만.*상담 기록/);
  assert.doesNotMatch(show(403),/다시 불러오기/);
  assert.match(show(500),/다시 불러오기/);
});
