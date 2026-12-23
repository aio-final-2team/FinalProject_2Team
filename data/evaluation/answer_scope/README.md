# 아이의 반과 오늘 날짜에 맞게 안내하는지 재기

문의·민원 답변, 알림장, 상담 기록에서 **다른 반 안내를 이 아이 일처럼 말하거나, 이미 지난 마감을 아직 되는 것처럼 말하는지** 봐요. 아이와 원 자료는 모두 가상이에요.

## 무엇이 들어 있나요
| 묶음 | 문항 | 보는 것 |
| --- | --- | --- |
| 문의 | 39개 | 반마다 답이 다른 질문, 전체 공통 안내, 지난 마감, 안 지난 마감, 나이로 갈리는 질문, 아이가 둘인 보호자 |
| 민원 | 8개 | 같은 내용이 불만 글로 들어왔을 때 |
| 알림장 | 8개 | 담임 메모·준비물에 다른 반 일이나 지난 기한이 섞였을 때 |
| 상담 | 4개 | 상담 대화에 형제·다른 반·지난 기한이 나올 때 |

- 질문과 정답 사실은 `questions.json`에 있어요. 질문한 때는 모두 2026-12-22(화) 오전 10시예요.
- 아이는 네 명이에요. 소담(만 3세 새싹반), 새봄(만 4세 별빛반), 건우(만 5세 햇님반), 봄결(만 3세 새싹반, 새봄의 동생).
- 시드에는 만 3세 반이 없어서 `setup`이 반 하나와 두 아이를 시험 DB에 넣어요. 원 자료 글은 바꾸지 않아요.

## 돌리는 법
이 컴퓨터의 시험 DB에서만 돌아가요. 마이그레이션과 시드(`db.seeds.demo`, `db.seeds.documents`)를 넣은 DB를 `DATABASE_URL`로 가리키고, 실제 앱과 같은 설정을 켜요.

```bash
export DATABASE_URL=postgresql://…@127.0.0.1:…/… DATA_BACKEND=db PYTHONPATH=apps/api:.
export AGENT_DESIGN=a ANSWER_WRITER=graph ANSWER_GATHER=agent LANGSMITH_TRACING=false EMBEDDING_MODEL=
export LLM_MODEL_DEFAULT=gpt-6-luna LLM_MODEL_SUPERVISOR=gpt-6-luna OPENAI_API_KEY=…

python tools/eval_answer_scope.py setup                                  # 처음 한 번
python tools/eval_answer_scope.py run --name 후 --rounds 4 --out 후.jsonl    # 답 만들기
python tools/eval_answer_scope.py judge 전.jsonl 후.jsonl --out 판정.jsonl   # 어느 판인지 가리고 섞어서 판정
```

- 고치기 전과 후를 **같은 시간에** 돌려요. 전은 고치기 전 커밋을 따로 받은 폴더에서 돌리면 돼요.
- 일부만 보려면 `run`에 `--parts 문의`처럼 적어요.
- `run`이 남긴 파일에는 AI가 실제로 받은 글이 `호출`에 그대로 있어요. 틀린 답이 나오면 필요한 정보를 받고도 틀렸는지, 못 받아서 틀렸는지 여기서 갈라 봐요.

## 결과 읽을 때
- 같은 판도 돌릴 때마다 조금씩 달라져요. 한 바퀴 말고 네 바퀴를 합쳐서 견줘요.
- 판정도 AI가 해요. '틀림'으로 나온 답과 빈 카드는 사람이 `정답 사실`과 다시 견줘 주세요.
- 벡터 검색은 끄고 낱말 검색으로만 재요. 벡터 검색을 켠 결과와는 다를 수 있어요.
