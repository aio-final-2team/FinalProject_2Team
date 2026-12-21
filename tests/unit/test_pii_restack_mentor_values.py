"""[TEST] 새 채점기 입력은 원본 AAD로 복원하고 공개 이력에는 검증된 코드만 둬요."""
import pytest

from app.core.online_judge import restored
from app.core.pii_fields import encode_value, split_event_detail


@pytest.mark.parametrize('feature', ['daily_note', 'reply', 'consultation_note'])
def test_judge_receives_original_inputs(feature):
    private = '[TEST] 가온 비공개 내용'
    def enc(value, field):
        return encode_value(value, field)
    if feature == 'daily_note':
        output = {'text': private}
        sealed = enc(output, 'daily_notes.ai_original')
        inputs = dict(activities=enc(private, 'daily_note_inputs.activities'),
                      supplies=enc('', 'daily_note_inputs.supplies'), records=[enc(private, 'daily_records.body')],
                      care=[dict(type='pickup', body=enc(private, 'requests.body'),
                                 status='open', detail=enc({'pickup_person': private}, 'requests.care_detail'))])
    elif feature == 'reply':
        output = private
        sealed = dict(review=[enc({}, 'agent_reviews.payload'), enc({'text': private}, 'agent_reviews.payload')],
                      draft=enc({'text': '교사 편집'}, 'cards.draft'), edited=True)
        inputs = dict(request=enc(private, 'requests.body'), evidence=[dict(
            quote=enc(private, 'card_evidence.quote'), content=enc(private, 'document_chunks.content'))])
    else:
        output = {'summary': private}
        sealed = enc(dict(content=output, transcript=private), 'consultation_notes.ai_original')
        inputs = sealed
    row = restored(dict(feature=feature, inputs=inputs, output=sealed))
    assert row['output'] == output
    assert private in str(row['inputs']) and 'enc:v1:' not in str(row)


def test_only_declared_event_codes_and_connection_ids_stay_public():
    detail = dict(record_only=True, feature='reply', input_version=2, edit={'distance': 1},
                  tool='[TEST] 비공개 자유 글', target_id='[TEST] 비공개 대상')
    public, private = split_event_detail(detail)
    assert public == dict(record_only=True, feature='reply', input_version=2)
    assert private == {k: detail[k] for k in ('edit', 'tool', 'target_id')}
